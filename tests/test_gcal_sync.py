import unittest
from unittest.mock import MagicMock, patch
import datetime

from GCal_Integration.gcal_sync import GoogleCalendarSync

class TestGoogleCalendarSync(unittest.TestCase):
    def setUp(self):
        self.mock_db = MagicMock()
        self.syncer = GoogleCalendarSync(
            service_account_file="nonexistent_service_account.json",
            calendar_id="test_calendar_id@gmail.com",
            timezone="America/New_York",
            db_manager=self.mock_db
        )

    def test_config_file_loading(self):
        with patch('GCal_Integration.gcal_sync.load_config') as mock_load_cfg:
            mock_load_cfg.return_value = {
                'gcal': {
                    'service_account_file': 'custom_service_account.json',
                    'calendar_id': 'custom_cal_id@gmail.com',
                    'timezone': 'America/Chicago'
                }
            }
            syncer = GoogleCalendarSync()
            self.assertEqual(syncer.calendar_id, 'custom_cal_id@gmail.com')
            self.assertEqual(syncer.timezone, 'America/Chicago')

    def test_is_eligible_for_sync(self):
        # Private Event missing payment/deposit/agreement -> ineligible
        incomplete_private = {
            'reservation_id': 1,
            'event_type': 'Private Event',
            'property_id': 1001,
            'payment_made': True,
            'deposit_on_file': False,
            'agreement_received': True
        }
        self.assertFalse(self.syncer.is_eligible_for_sync(incomplete_private))

        # Private Event with all 3 flags True -> eligible
        complete_private = {
            'reservation_id': 2,
            'event_type': 'Private Event',
            'property_id': 1001,
            'payment_made': True,
            'deposit_on_file': True,
            'agreement_received': True
        }
        self.assertTrue(self.syncer.is_eligible_for_sync(complete_private))

        # Community / HOA Event without property or flags -> eligible
        community_event = {
            'reservation_id': 3,
            'event_type': 'Community Event',
            'property_id': None,
            'payment_made': False,
            'deposit_on_file': False,
            'agreement_received': False
        }
        self.assertTrue(self.syncer.is_eligible_for_sync(community_event))

    def test_format_event_payload_private_event(self):
        res = {
            'reservation_id': 42,
            'property_id': 10001,
            'address': '101 Main St',
            'owner_name': 'John Doe',
            'event_type': 'Private Event',
            'reservation_date': datetime.date(2026, 8, 20),
            'from_time': datetime.time(8, 0),
            'to_time': datetime.time(12, 0),
            'fee': 15.0,
            'early_setup': False,
            'reschedule_required': False,
            'payment_made': True,
            'deposit_on_file': True,
            'agreement_received': True
        }

        payload = self.syncer.format_event_payload(res)

        self.assertEqual(payload['summary'], 'Clubhouse Reservation - 101 Main St')
        self.assertEqual(payload['start']['dateTime'], '2026-08-20T08:00:00')
        self.assertEqual(payload['end']['dateTime'], '2026-08-20T12:00:00')
        self.assertEqual(payload['start']['timeZone'], 'America/New_York')
        self.assertEqual(payload['extendedProperties']['private']['reservation_id'], '42')
        self.assertIn('John Doe', payload['description'])

    def test_sync_single_reservation_combines_owner_blocks(self):
        first_block = {
            'reservation_id': 41,
            'property_id': 10001,
            'address': '101 Main St',
            'owner_name': 'John Doe',
            'event_type': 'Private Event',
            'reservation_date': datetime.date(2026, 8, 20),
            'from_time': datetime.time(8, 0),
            'to_time': datetime.time(12, 0),
            'fee': 15.0,
            'payment_made': True,
            'deposit_on_file': True,
            'agreement_received': True
        }
        second_block = {
            **first_block,
            'reservation_id': 42,
            'from_time': datetime.time(13, 0),
            'to_time': datetime.time(17, 0),
            'fee': 15.0
        }
        self.mock_db.list_reservations.return_value = [first_block, second_block]

        result = self.syncer.sync_single_reservation(first_block, dry_run=True)

        self.assertEqual(result['action'], 'dry_run')
        self.assertEqual(result['reservation_ids'], ['41', '42'])
        self.assertEqual(result['payload']['start']['dateTime'], '2026-08-20T08:00:00')
        self.assertEqual(result['payload']['end']['dateTime'], '2026-08-20T17:00:00')
        self.assertEqual(
            result['payload']['extendedProperties']['private']['reservation_ids'],
            '41,42'
        )

    def test_format_event_payload_community_event_no_property(self):
        res = {
            'reservation_id': 77,
            'property_id': None,
            'event_type': 'Community Event',
            'event_name': 'Summer Pool Party',
            'event_description': 'Annual neighborhood summer gathering',
            'reservation_date': '2026-07-04',
            'from_time': '12:00:00',
            'to_time': '18:00:00'
        }

        payload = self.syncer.format_event_payload(res)

        self.assertEqual(payload['summary'], 'Community Event: Summer Pool Party')
        self.assertEqual(payload['start']['dateTime'], '2026-07-04T12:00:00')
        self.assertEqual(payload['end']['dateTime'], '2026-07-04T18:00:00')
        self.assertIn('Summer Pool Party', payload['description'])
        self.assertIn('Community Clubhouse', payload['description'])
        self.assertEqual(payload['extendedProperties']['private']['reservation_id'], '77')

    def test_sync_single_reservation_ineligible_skipped(self):
        res = {
            'reservation_id': 5,
            'property_id': 10001,
            'address': '101 Main St',
            'owner_name': 'Charlie',
            'event_type': 'Private Event',
            'reservation_date': '2026-08-25',
            'from_time': '10:00:00',
            'to_time': '14:00:00',
            'payment_made': False,
            'deposit_on_file': True,
            'agreement_received': True
        }
        res_out = self.syncer.sync_single_reservation(res, dry_run=True)
        self.assertEqual(res_out['action'], 'skipped_ineligible')
        self.assertEqual(res_out['reservation_id'], '5')

    def test_sync_single_reservation_eligible_dry_run(self):
        res = {
            'reservation_id': 5,
            'property_id': 10001,
            'address': '101 Main St',
            'owner_name': 'Charlie',
            'event_type': 'Private Event',
            'reservation_date': '2026-08-25',
            'from_time': '10:00:00',
            'to_time': '14:00:00',
            'payment_made': True,
            'deposit_on_file': True,
            'agreement_received': True
        }
        res_out = self.syncer.sync_single_reservation(res, dry_run=True)
        self.assertEqual(res_out['action'], 'dry_run')
        self.assertEqual(res_out['reservation_id'], '5')

    def test_sync_reservations_creates_one_event_for_multiple_blocks(self):
        first_block = {
            'reservation_id': 41,
            'property_id': 10001,
            'address': '101 Main St',
            'owner_name': 'John Doe',
            'event_type': 'Private Event',
            'reservation_date': datetime.date(2026, 8, 20),
            'from_time': datetime.time(8, 0),
            'to_time': datetime.time(12, 0),
            'fee': 15.0,
            'payment_made': True,
            'deposit_on_file': True,
            'agreement_received': True
        }
        second_block = {
            **first_block,
            'reservation_id': 42,
            'from_time': datetime.time(13, 0),
            'to_time': datetime.time(17, 0)
        }
        self.mock_db.list_reservations.return_value = [first_block, second_block]
        self.syncer.calendar_service = MagicMock()
        self.syncer.calendar_service.events.return_value.list.return_value.execute.return_value = {
            'items': []
        }
        self.syncer.calendar_service.events.return_value.insert.return_value.execute.return_value = {
            'id': 'event-1',
            'htmlLink': 'https://calendar.example/event-1'
        }

        created, updated, results = self.syncer.sync_reservations()

        self.assertEqual((created, updated), (1, 0))
        self.assertEqual(len(results), 1)
        self.syncer.calendar_service.events.return_value.insert.assert_called_once()
        payload = self.syncer.calendar_service.events.return_value.insert.call_args.kwargs['body']
        self.assertEqual(payload['start']['dateTime'], '2026-08-20T08:00:00')
        self.assertEqual(payload['end']['dateTime'], '2026-08-20T17:00:00')
        self.assertEqual(payload['extendedProperties']['private']['reservation_ids'], '41,42')

    def test_delete_single_reservation_dry_run(self):
        res_out = self.syncer.delete_single_reservation(5, dry_run=True)
        self.assertEqual(res_out['action'], 'dry_run_deleted')
        self.assertEqual(res_out['reservation_id'], '5')

    def test_process_trigger_event(self):
        self.syncer.sync_mode = 'both'
        new_row = {
            'reservation_id': 10,
            'property_id': 10001,
            'address': '101 Main St',
            'owner_name': 'Dave',
            'event_type': 'Private Event',
            'reservation_date': '2026-08-30',
            'from_time': '09:00:00',
            'to_time': '11:00:00',
            'payment_made': True,
            'deposit_on_file': True,
            'agreement_received': True
        }
        old_row = {'reservation_id': 10}

        # Test INSERT
        insert_res = self.syncer.process_trigger_event("INSERT", new_row=new_row, dry_run=True)
        self.assertEqual(insert_res['action'], 'dry_run')
        self.assertEqual(insert_res['reservation_id'], '10')

        # Test UPDATE
        update_res = self.syncer.process_trigger_event("UPDATE", new_row=new_row, old_row=old_row, dry_run=True)
        self.assertEqual(update_res['action'], 'dry_run')

        # Test DELETE
        delete_res = self.syncer.process_trigger_event("DELETE", old_row=old_row, dry_run=True)
        self.assertEqual(delete_res['action'], 'dry_run_deleted')
        self.assertEqual(delete_res['reservation_id'], '10')

    def test_sync_combines_multi_block_hoa_events(self):
        block1 = {
            'reservation_id': 96,
            'property_id': 122,
            'address': '100 Clubhouse Dr',
            'owner_name': '',
            'event_type': 'HOA Event',
            'event_name': 'Cookie Exchange and Crafts',
            'door_id': 3,
            'door_desc': 'WW Clubhouse',
            'reservation_date': datetime.date(2026, 12, 19),
            'from_time': datetime.time(13, 0),
            'to_time': datetime.time(17, 0),
            'payment_made': False,
            'deposit_on_file': False,
            'agreement_received': False,
        }
        block2 = {
            **block1,
            'reservation_id': 97,
            'from_time': datetime.time(18, 0),
            'to_time': datetime.time(23, 0),
        }
        self.mock_db.list_reservations.return_value = [block1, block2]

        result = self.syncer.sync_single_reservation(block1, dry_run=True)

        self.assertEqual(result['action'], 'dry_run')
        self.assertEqual(result['reservation_ids'], ['96', '97'])
        self.assertEqual(result['payload']['summary'], 'HOA Event: Cookie Exchange and Crafts')
        self.assertEqual(result['payload']['location'], 'WW Clubhouse')
        self.assertEqual(result['payload']['start']['dateTime'], '2026-12-19T13:00:00')
        self.assertEqual(result['payload']['end']['dateTime'], '2026-12-19T23:00:00')

    def test_format_event_payload_community_org_and_early_setup(self):
        comm_org = {
            'reservation_id': 54,
            'property_id': 110,
            'address': '412 Gwinhurst Road',
            'event_type': 'Community Organization',
            'event_name': 'Scouts Troop 12',
            'reservation_date': datetime.date(2026, 12, 11),
            'from_time': datetime.time(13, 0),
            'to_time': datetime.time(17, 0),
        }
        comm_payload = self.syncer.format_event_payload(comm_org)
        self.assertEqual(comm_payload['summary'], 'Community Organization: Scouts Troop 12')

        early_setup = {
            'reservation_id': 117,
            'property_id': 182,
            'address': '429 Gwinhurstt BoD',
            'owner_name': 'Test',
            'event_type': 'Private Event',
            'event_name': 'Early Setup for Reservation on 2026-12-06',
            'early_setup': True,
            'reservation_date': datetime.date(2026, 12, 5),
            'from_time': datetime.time(18, 0),
            'to_time': datetime.time(23, 0),
        }
        setup_payload = self.syncer.format_event_payload(early_setup)
        self.assertEqual(setup_payload['summary'], 'Clubhouse Early Setup - 429 Gwinhurstt BoD')

    def test_fetch_existing_gcal_events_paginates_and_skips_cancelled(self):
        self.syncer.calendar_service = MagicMock()
        list_exec = self.syncer.calendar_service.events.return_value.list.return_value.execute
        list_exec.side_effect = [
            {
                'items': [
                    {'id': 'ev-1', 'status': 'confirmed', 'extendedProperties': {'private': {'reservation_id': '10'}}},
                    {'id': 'ev-cancel', 'status': 'cancelled', 'extendedProperties': {'private': {'reservation_id': '11'}}},
                ],
                'nextPageToken': 'page-2',
            },
            {
                'items': [
                    {'id': 'ev-2', 'status': 'confirmed', 'extendedProperties': {'private': {'reservation_ids': '20, 21'}}},
                ],
            },
        ]

        existing = self.syncer._fetch_existing_gcal_events()

        self.assertIn('10', existing)
        self.assertNotIn('11', existing)
        self.assertIn('20', existing)
        self.assertIn('21', existing)
        self.assertEqual(self.syncer.calendar_service.events.return_value.list.call_count, 2)

    def test_sync_reservations_prunes_orphaned_future_events_only(self):
        future_date = (datetime.date.today() + datetime.timedelta(days=5)).strftime('%Y-%m-%d')
        past_date = (datetime.date.today() - datetime.timedelta(days=5)).strftime('%Y-%m-%d')
        self.mock_db.list_reservations.return_value = []
        self.syncer.calendar_service = MagicMock()
        self.syncer.calendar_service.events.return_value.list.return_value.execute.return_value = {
            'items': [
                {
                    'id': 'orphan-future',
                    'status': 'confirmed',
                    'start': {'dateTime': f'{future_date}T10:00:00'},
                    'extendedProperties': {'private': {'reservation_id': '999'}},
                },
                {
                    'id': 'orphan-past',
                    'status': 'confirmed',
                    'start': {'dateTime': f'{past_date}T10:00:00'},
                    'extendedProperties': {'private': {'reservation_id': '888'}},
                },
                {
                    'id': 'manual-event',
                    'status': 'confirmed',
                    'start': {'dateTime': f'{future_date}T14:00:00'},
                },
            ]
        }

        created, updated, results = self.syncer.sync_reservations()

        self.assertEqual((created, updated), (0, 0))
        self.syncer.calendar_service.events.return_value.delete.assert_called_once_with(
            calendarId=self.syncer.calendar_id,
            eventId='orphan-future',
        )
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]['action'], 'deleted')

if __name__ == '__main__':
    unittest.main()
