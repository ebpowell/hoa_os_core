import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from HOA_OS_Application.archive.trim_fobs import RemoveOrphanedFobs, main


class TestRemoveOrphanedFobs(unittest.TestCase):
    def setUp(self):
        self.db_mgr = MagicMock()
        self.uhppote = MagicMock()
        self.trimmer = RemoveOrphanedFobs(self.db_mgr, uhppote=self.uhppote)

    def test_get_all_fobs_from_controller_uses_indexed_uhppoted_reads(self):
        self.uhppote.get_cards.return_value = SimpleNamespace(controller=101, cards=3)
        self.uhppote.get_card_by_index.side_effect = [
            SimpleNamespace(controller=101, card_number=1001),
            SimpleNamespace(controller=101, card_number=0),
            SimpleNamespace(controller=101, card_number=0xFFFFFFFF),
        ]

        self.assertEqual(self.trimmer.get_all_fobs_from_controller(101), [1001])
        self.uhppote.get_cards.assert_called_once_with(101)
        self.assertEqual(self.uhppote.get_card_by_index.call_count, 3)

    def test_remove_orphans_deletes_only_cards_absent_from_controller_view(self):
        self.trimmer.get_all_fobs_from_controller = MagicMock(return_value=[1001, 1002])
        self.trimmer.get_expected_fobs = MagicMock(return_value={1001})
        self.uhppote.delete_card.return_value = SimpleNamespace(controller=101, deleted=True)

        self.assertTrue(self.trimmer.remove_orphans(101))

        self.uhppote.delete_card.assert_called_once_with(101, 1002)
        self.db_mgr.log_audit_action.assert_called_once()

    def test_remove_orphans_does_not_delete_when_controller_inventory_is_unavailable(self):
        self.trimmer.get_all_fobs_from_controller = MagicMock(
            side_effect=RuntimeError("controller timeout")
        )

        self.assertFalse(self.trimmer.remove_orphans(101))
        self.uhppote.delete_card.assert_not_called()

    def test_remove_orphans_obeys_change_limit(self):
        self.trimmer.get_all_fobs_from_controller = MagicMock(return_value=[1001, 1002, 1003])
        self.trimmer.get_expected_fobs = MagicMock(return_value=set())
        self.uhppote.delete_card.return_value = SimpleNamespace(controller=101, deleted=True)

        self.assertTrue(self.trimmer.remove_orphans(101, limit_changes=1))

        self.uhppote.delete_card.assert_called_once_with(101, 1001)

    def test_get_expected_fobs_filters_by_controller_id(self):
        conn = self.db_mgr._get_connection.return_value.__enter__.return_value
        cur = conn.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value = [(1001,), (1002,)]

        self.assertEqual(self.trimmer.get_expected_fobs(101), {1001, 1002})
        cur.execute.assert_called_once_with(
            unittest.mock.ANY,
            (101,),
        )

    @patch('HOA_OS_Application.archive.trim_fobs.time.sleep', side_effect=KeyboardInterrupt)
    def test_controller_loop_passes_numeric_id_to_reconciliation(self, mock_sleep):
        self.trimmer.remove_orphans = MagicMock()

        with self.assertRaises(KeyboardInterrupt):
            self.trimmer.run_controller_sync_loop(101, recurrence_interval=30, limit_changes=4)

        self.trimmer.remove_orphans.assert_called_once_with(101, limit_changes=4)

    @patch.object(RemoveOrphanedFobs, 'run_controller_sync_loop')
    def test_start_scheduler_threads_propagates_controller_and_limit(self, mock_loop):
        threads = self.trimmer.start_scheduler_threads(
            [101, 202], recurrence_interval=300, limit_changes=5
        )
        for thread in threads:
            thread.join()

        self.assertEqual(len(threads), 2)
        self.assertTrue(all(thread.daemon for thread in threads))
        mock_loop.assert_any_call(101, 300, 5)
        mock_loop.assert_any_call(202, 300, 5)

    @patch('HOA_OS_Application.archive.trim_fobs.FobDatabaseManager')
    @patch('HOA_OS_Application.archive.trim_fobs.load_config')
    def test_main_run_once_processes_database_controllers(
        self, mock_load_config, mock_db_mgr_class
    ):
        mock_load_config.return_value = {
            'settings': {'postgres_connect_string': 'postgresql://db'}
        }
        synchronizer = mock_db_mgr_class.return_value
        with patch('HOA_OS_Application.archive.trim_fobs.RemoveOrphanedFobs') as mock_trimmer_class:
            trimmer = mock_trimmer_class.return_value
            trimmer.get_controller_ids.return_value = [101, 202]

            self.assertEqual(main(argv=[]), 0)

            mock_trimmer_class.assert_called_once()
            trimmer.remove_orphans.assert_any_call(101, limit_changes=None)
            trimmer.remove_orphans.assert_any_call(202, limit_changes=None)


if __name__ == '__main__':
    unittest.main()
