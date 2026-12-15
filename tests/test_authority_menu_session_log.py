import unittest
from unittest.mock import Mock

from authority.menu_session_log import MenuSessionLog


class MenuSessionLogTests(unittest.TestCase):
    def test_marker_must_start_in_this_join_and_may_span_verified_reads(self):
        baseline = b'MENU_READY previous session\nMENU_'
        snapshots = Mock(return_value=baseline)
        attempt = MenuSessionLog(snapshots, b'MENU_READY')
        snapshots.return_value += b'READY new attempt began\nME'
        self.assertFalse(attempt.returned_to_menu())
        text = attempt.read()
        self.assertIs(attempt.read(), text)
        snapshots.return_value += b'NU_READY new return\n'
        self.assertTrue(attempt.returned_to_menu())
        self.assertEqual(attempt.read(), snapshots.return_value[len(baseline):])
        self.assertEqual(snapshots.call_count, 6)

    def test_a_return_marker_does_not_skip_later_file_checks(self):
        snapshots = Mock(side_effect=[b'prefix', b'prefixMARKER', b'prefixMARKEX'])
        attempt = MenuSessionLog(snapshots, b'MARKER')
        self.assertTrue(attempt.returned_to_menu())
        with self.assertRaisesRegex(RuntimeError, 'log changed'):
            attempt.returned_to_menu()
