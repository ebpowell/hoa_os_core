import asyncio
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from HOA_OS_Application.edge.watcher import Watcher
from HOA_OS_Application.shared.utils import load_config
from HOA_OS_Application.edge.base import create_uhppote_client


class TestRoleConfigLoading(unittest.TestCase):
    def test_mode_selects_edge_or_webapp_config(self):
        with tempfile.TemporaryDirectory() as config_dir:
            Path(config_dir, 'edge.yaml').write_text('role: edge\n', encoding='utf-8')
            Path(config_dir, 'webapp.yaml').write_text('role: webapp\n', encoding='utf-8')

            with patch.dict(os.environ, {
                'APP_CONFIG_DIR': config_dir,
                'HOA_OS_MODE': 'edge',
            }, clear=True):
                self.assertEqual(load_config(), {'role': 'edge'})

            with patch.dict(os.environ, {
                'APP_CONFIG_DIR': config_dir,
                'HOA_OS_MODE': 'cloud',
            }, clear=True):
                self.assertEqual(load_config(), {'role': 'webapp'})

    def test_explicit_config_file_overrides_mode(self):
        with tempfile.TemporaryDirectory() as config_dir:
            Path(config_dir, 'edge.yaml').write_text('role: edge\n', encoding='utf-8')
            Path(config_dir, 'webapp.yaml').write_text('role: webapp\n', encoding='utf-8')

            with patch.dict(os.environ, {
                'APP_CONFIG_DIR': config_dir,
                'APP_CONFIG_FILE': 'webapp.yaml',
                'HOA_OS_MODE': 'edge',
            }, clear=True):
                self.assertEqual(load_config(), {'role': 'webapp'})

    def test_database_url_overrides_role_config_connection_string(self):
        with tempfile.TemporaryDirectory() as config_dir:
            Path(config_dir, 'edge.yaml').write_text(
                'settings:\n  postgres_connect_string: postgresql://yaml/db\n',
                encoding='utf-8',
            )

            with patch.dict(os.environ, {
                'APP_CONFIG_DIR': config_dir,
                'HOA_OS_MODE': 'edge',
                'DATABASE_URL': 'postgresql://remote/db',
            }, clear=True):
                config = load_config()

        self.assertEqual(
            config['settings']['postgres_connect_string'],
            'postgresql://remote/db',
        )


class TestWatcherSync(unittest.TestCase):
    @patch('HOA_OS_Application.edge.base.uhppote.Uhppote')
    def test_uhppote_client_uses_yaml_network_settings(self, mock_client):
        with patch.dict('os.environ', {}, clear=True):
            create_uhppote_client({
                'uhppoted': {
                    'bind': '192.168.1.20',
                    'broadcast': '192.168.1.255:60000',
                }
            })

        mock_client.assert_called_once_with(
            bind='192.168.1.20',
            broadcast='192.168.1.255:60000',
        )

    @patch('HOA_OS_Application.edge.base.uhppote.Uhppote')
    def test_uhppote_environment_overrides_yaml_network_settings(self, mock_client):
        with patch.dict('os.environ', {
            'UHPPOTE_BIND': '192.168.1.21',
            'UHPPOTE_BROADCAST': '192.168.1.255:60001',
        }, clear=True):
            create_uhppote_client({
                'uhppoted': {
                    'bind': '0.0.0.0',
                    'broadcast': '255.255.255.255:60000',
                }
            })

        mock_client.assert_called_once_with(
            bind='192.168.1.21',
            broadcast='192.168.1.255:60001',
        )

    @patch('HOA_OS_Application.edge.watcher.UhppoteRestProvider')
    @patch('HOA_OS_Application.edge.watcher.connect')
    @patch('HOA_OS_Application.edge.watcher.load_config')
    def test_sync_controllers_uses_controller_id_not_serial_number(
        self, mock_load_config, mock_connect, mock_provider
    ):
        mock_load_config.return_value = {
            'settings': {'postgres_connect_string': 'postgresql://db'}
        }
        mock_connect.return_value = MagicMock()
        mock_provider.return_value = MagicMock()

        watcher = Watcher()
        mock_connect.assert_called_once_with('postgresql://db')
        watcher.controllers = [101]
        watcher.get_changes_since_last_sync = AsyncMock()

        asyncio.run(watcher.sync_controllers())

        watcher.get_changes_since_last_sync.assert_awaited_once_with(controller_id=101)

    @patch('HOA_OS_Application.edge.watcher.UhppoteRestProvider')
    @patch('HOA_OS_Application.edge.watcher.connect')
    @patch('HOA_OS_Application.edge.watcher.load_config')
    def test_get_changes_since_last_sync_filters_by_controller_id(
        self, mock_load_config, mock_connect, mock_provider
    ):
        mock_load_config.return_value = {
            'settings': {'postgres_connect_string': 'postgresql://db'}
        }
        mock_connect.return_value = MagicMock()
        mock_provider.return_value = MagicMock()

        watcher = Watcher()
        watcher.controllers = [101]
        watcher.u.sync_card_from_json = AsyncMock(return_value=SimpleNamespace(stored=True))
        watcher.u.verify_card_state = AsyncMock(return_value=True)
        watcher.update_synch_record = MagicMock()

        cursor = MagicMock()
        cursor.fetchall.return_value = [('card',)]
        cursor.fetchone.return_value = ([{'card_number': 1001, 'doors': {'door1': 1}}],)
        watcher.db_con.cursor.return_value = cursor

        async def run():
            await watcher.get_changes_since_last_sync(controller_id=101)

        asyncio.run(run())

        cursor.execute.assert_any_call(
            unittest.mock.ANY,
            ('uhppoted.v_card_consolidated', 'controller_id', 101)
        )
        watcher.update_synch_record.assert_called_once_with(101, 'card')

    @patch('HOA_OS_Application.edge.watcher.UhppoteRestProvider')
    @patch('HOA_OS_Application.edge.watcher.connect')
    @patch('HOA_OS_Application.edge.watcher.load_config')
    def test_get_changes_since_last_sync_requires_live_verification(
        self, mock_load_config, mock_connect, mock_provider
    ):
        mock_load_config.return_value = {
            'settings': {'postgres_connect_string': 'postgresql://db'}
        }
        mock_connect.return_value = MagicMock()
        mock_provider.return_value = MagicMock()

        watcher = Watcher()
        watcher.controllers = [101]
        watcher.u.sync_card_from_json = AsyncMock(return_value=SimpleNamespace(stored=True))
        watcher.u.verify_card_state = AsyncMock(return_value=False)
        watcher.update_synch_record = MagicMock()

        cursor = MagicMock()
        cursor.fetchall.return_value = [('card',)]
        cursor.fetchone.return_value = ([{'card_number': 1001, 'doors': {'door1': 1}}],)
        watcher.db_con.cursor.return_value = cursor

        with self.assertRaises(RuntimeError):
            asyncio.run(watcher.get_changes_since_last_sync(controller_id=101))

        watcher.update_synch_record.assert_not_called()

    @patch('HOA_OS_Application.edge.watcher.UhppoteRestProvider')
    @patch('HOA_OS_Application.edge.watcher.connect')
    @patch('HOA_OS_Application.edge.watcher.load_config')
    def test_get_changes_since_last_sync_clears_synch_record_when_no_payloads(
        self, mock_load_config, mock_connect, mock_provider
    ):
        mock_load_config.return_value = {
            'settings': {'postgres_connect_string': 'postgresql://db'}
        }
        mock_connect.return_value = MagicMock()
        mock_provider.return_value = MagicMock()

        watcher = Watcher()
        watcher.controllers = [101]
        watcher.update_synch_record = MagicMock()

        cursor = MagicMock()
        cursor.fetchall.return_value = [('door_firstcard',)]
        cursor.fetchone.return_value = (None,)
        watcher.db_con.cursor.return_value = cursor

        asyncio.run(watcher.get_changes_since_last_sync(controller_id=101))

        watcher.update_synch_record.assert_called_once_with(101, 'door_firstcard')

    @patch('HOA_OS_Application.edge.watcher.UhppoteRestProvider')
    @patch('HOA_OS_Application.edge.watcher.connect')
    @patch('HOA_OS_Application.edge.watcher.load_config')
    def test_get_pending_tier1_changes_orders_profiles_before_cards(
        self, mock_load_config, mock_connect, mock_provider
    ):
        mock_load_config.return_value = {
            'settings': {'postgres_connect_string': 'postgresql://db'}
        }
        mock_connect.return_value = MagicMock()
        mock_provider.return_value = MagicMock()

        watcher = Watcher()
        cursor = MagicMock()
        cursor.fetchall.return_value = [
            ('card',),
            ('door_firstcard',),
            ('event_time_profile',),
            ('static_time_profile',),
        ]
        watcher.db_con.cursor.return_value = cursor

        result = watcher.get_pending_tier1_changes(controller_id=101)

        self.assertEqual(
            result,
            ['static_time_profile', 'event_time_profile', 'door_firstcard', 'card'],
        )

    @patch('HOA_OS_Application.edge.watcher.UhppoteRestProvider')
    @patch('HOA_OS_Application.edge.watcher.connect')
    @patch('HOA_OS_Application.edge.watcher.load_config')
    def test_watcher_enables_autocommit_on_init_and_reconnect(
        self, mock_load_config, mock_connect, mock_provider
    ):
        mock_load_config.return_value = {
            'settings': {'postgres_connect_string': 'postgresql://db'}
        }
        initial_conn = MagicMock()
        initial_conn.closed = False
        reconnected_conn = MagicMock()
        reconnected_conn.closed = False
        mock_connect.side_effect = [initial_conn, reconnected_conn]
        mock_provider.return_value = MagicMock()

        watcher = Watcher()
        self.assertTrue(initial_conn.autocommit)

        initial_conn.closed = True
        watcher.ensure_connection()
        self.assertIs(watcher.db_con, reconnected_conn)
        self.assertTrue(reconnected_conn.autocommit)


class TestWatcherTwoTierSync(unittest.TestCase):
    @patch('HOA_OS_Application.edge.watcher.UhppoteRestProvider')
    @patch('HOA_OS_Application.edge.watcher.connect')
    @patch('HOA_OS_Application.edge.watcher.load_config')
    def test_tier2_syncs_event_door_and_card_and_logs_when_upcoming_events_exist(
        self, mock_load_config, mock_connect, mock_provider
    ):
        mock_load_config.return_value = {
            'settings': {'postgres_connect_string': 'postgresql://db'}
        }
        mock_connect.return_value = MagicMock()
        mock_provider.return_value = MagicMock()

        watcher = Watcher()
        watcher.get_pending_tier1_changes = MagicMock(return_value=[])
        watcher.is_tier2_synced_today = MagicMock(return_value=False)
        watcher.has_upcoming_events_today = MagicMock(return_value=True)
        watcher.sync_table_change = AsyncMock(return_value=True)
        watcher.log_tier2_event_sync = MagicMock()

        asyncio.run(watcher.get_changes_since_last_sync(controller_id=202))

        self.assertEqual(watcher.sync_table_change.await_count, 3)
        watcher.sync_table_change.assert_has_awaits([
            unittest.mock.call(202, "event_time_profile"),
            unittest.mock.call(202, "door_firstcard"),
            unittest.mock.call(202, "card"),
        ])
        watcher.log_tier2_event_sync.assert_called_once_with(202)

    @patch('HOA_OS_Application.edge.watcher.UhppoteRestProvider')
    @patch('HOA_OS_Application.edge.watcher.connect')
    @patch('HOA_OS_Application.edge.watcher.load_config')
    def test_tier2_skips_when_already_synced_today(
        self, mock_load_config, mock_connect, mock_provider
    ):
        mock_load_config.return_value = {
            'settings': {'postgres_connect_string': 'postgresql://db'}
        }
        mock_connect.return_value = MagicMock()
        mock_provider.return_value = MagicMock()

        watcher = Watcher()
        watcher.get_pending_tier1_changes = MagicMock(return_value=[])
        watcher.is_tier2_synced_today = MagicMock(return_value=True)
        watcher.has_upcoming_events_today = MagicMock()
        watcher.sync_table_change = AsyncMock()
        watcher.log_tier2_event_sync = MagicMock()

        asyncio.run(watcher.get_changes_since_last_sync(controller_id=202))

        watcher.has_upcoming_events_today.assert_not_called()
        watcher.sync_table_change.assert_not_called()
        watcher.log_tier2_event_sync.assert_not_called()

    @patch('HOA_OS_Application.edge.watcher.UhppoteRestProvider')
    @patch('HOA_OS_Application.edge.watcher.connect')
    @patch('HOA_OS_Application.edge.watcher.load_config')
    def test_tier2_skips_when_no_upcoming_events_today(
        self, mock_load_config, mock_connect, mock_provider
    ):
        mock_load_config.return_value = {
            'settings': {'postgres_connect_string': 'postgresql://db'}
        }
        mock_connect.return_value = MagicMock()
        mock_provider.return_value = MagicMock()

        watcher = Watcher()
        watcher.get_pending_tier1_changes = MagicMock(return_value=[])
        watcher.is_tier2_synced_today = MagicMock(return_value=False)
        watcher.has_upcoming_events_today = MagicMock(return_value=False)
        watcher.sync_table_change = AsyncMock()
        watcher.log_tier2_event_sync = MagicMock()

        asyncio.run(watcher.get_changes_since_last_sync(controller_id=202))

        watcher.sync_table_change.assert_not_called()
        watcher.log_tier2_event_sync.assert_not_called()

    @patch('HOA_OS_Application.edge.watcher.UhppoteRestProvider')
    @patch('HOA_OS_Application.edge.watcher.connect')
    @patch('HOA_OS_Application.edge.watcher.load_config')
    def test_tier2_exception_prevents_logging_sync(
        self, mock_load_config, mock_connect, mock_provider
    ):
        mock_load_config.return_value = {
            'settings': {'postgres_connect_string': 'postgresql://db'}
        }
        mock_connect.return_value = MagicMock()
        mock_provider.return_value = MagicMock()

        watcher = Watcher()
        watcher.get_pending_tier1_changes = MagicMock(return_value=[])
        watcher.is_tier2_synced_today = MagicMock(return_value=False)
        watcher.has_upcoming_events_today = MagicMock(return_value=True)
        watcher.sync_table_change = AsyncMock(side_effect=[True, RuntimeError("Controller unreachable")])
        watcher.log_tier2_event_sync = MagicMock()

        with self.assertRaises(RuntimeError):
            asyncio.run(watcher.get_changes_since_last_sync(controller_id=202))

        watcher.log_tier2_event_sync.assert_not_called()

    @patch('HOA_OS_Application.edge.watcher.UhppoteRestProvider')
    @patch('HOA_OS_Application.edge.watcher.connect')
    @patch('HOA_OS_Application.edge.watcher.load_config')
    def test_tier2_db_methods_query_and_insert(
        self, mock_load_config, mock_connect, mock_provider
    ):
        mock_load_config.return_value = {
            'settings': {'postgres_connect_string': 'postgresql://db'}
        }
        mock_db_con = MagicMock()
        mock_connect.return_value = mock_db_con
        mock_provider.return_value = MagicMock()

        watcher = Watcher()

        # Test is_tier2_synced_today True / False
        cursor = MagicMock()
        mock_db_con.cursor.return_value = cursor
        cursor.fetchone.return_value = (1,)
        self.assertTrue(watcher.is_tier2_synced_today(202))

        cursor.fetchone.return_value = None
        self.assertFalse(watcher.is_tier2_synced_today(202))

        # Test has_upcoming_events_today True / False
        cursor.fetchone.return_value = (1,)
        self.assertTrue(watcher.has_upcoming_events_today(202))

        cursor.fetchone.return_value = None
        self.assertFalse(watcher.has_upcoming_events_today(202))

        # Test log_tier2_event_sync executes INSERT with pushed_timestamp and commits
        watcher.log_tier2_event_sync(202)
        cursor.execute.assert_called_with(
            unittest.mock.ANY,
            ("event_time_profile", 202)
        )
        insert_sql = str(cursor.execute.call_args[0][0])
        self.assertIn("pushed_timestamp", insert_sql)
        mock_db_con.commit.assert_called()

        # Test update_synch_record updates synched and pushed_timestamp
        watcher.update_synch_record(202, "card")
        cursor.execute.assert_called_with(
            unittest.mock.ANY,
            (202, "card")
        )
        update_sql = str(cursor.execute.call_args[0][0])
        self.assertIn("pushed_timestamp = CURRENT_TIMESTAMP", update_sql)

    def test_verify_door_firstcard_state_with_get_door_control_response(self):
        from HOA_OS_Application.edge.DoorControllerAdapter import UhppoteRestProvider
        from uhppoted.structs import GetDoorControlResponse

        provider = UhppoteRestProvider.__new__(UhppoteRestProvider)
        provider.uhppote_client = MagicMock()

        # Real response from get_door_control contains controller, door, mode, delay
        provider.uhppote_client.get_door_control.return_value = GetDoorControlResponse(
            controller=423170127,
            door=1,
            mode=3,
            delay=3,
        )

        verified = asyncio.run(provider.verify_door_firstcard_state(
            controller=423170127,
            json_data={"door_id": 1}
        ))
        self.assertTrue(verified)

        # Unreachable controller returns None
        provider.uhppote_client.get_door_control.return_value = None
        verified_fail = asyncio.run(provider.verify_door_firstcard_state(
            controller=423170127,
            json_data={"door_id": 1}
        ))
        self.assertFalse(verified_fail)

    def test_prune_unlisted_cards_deletes_removed_fobs_only(self):
        from HOA_OS_Application.edge.DoorControllerAdapter import UhppoteRestProvider

        provider = UhppoteRestProvider.__new__(UhppoteRestProvider)
        provider.uhppote_client = MagicMock()
        provider.uhppote_client.get_cards.return_value = MagicMock(cards=3)
        provider.uhppote_client.get_card_by_index.side_effect = [
            MagicMock(card_number=1001),
            MagicMock(card_number=9999),  # removed from DB
            MagicMock(card_number=1002),
        ]
        provider.uhppote_client.delete_card.return_value = MagicMock(deleted=True)

        deleted = asyncio.run(provider.prune_unlisted_cards(423170127, {1001, 1002}))
        self.assertEqual(deleted, [9999])
        provider.uhppote_client.delete_card.assert_called_once_with(423170127, 9999)

        # Safety guard: empty allowed set must never wipe controller
        provider.uhppote_client.delete_card.reset_mock()
        deleted_empty = asyncio.run(provider.prune_unlisted_cards(423170127, set()))
        self.assertEqual(deleted_empty, [])
        provider.uhppote_client.delete_card.assert_not_called()


if __name__ == '__main__':
    unittest.main()
