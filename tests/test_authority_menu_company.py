"""Private menu seats must not share local trade or Fleet commands."""
from contextlib import ExitStack
from pathlib import Path
import shutil
import socket
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import authority_menu_same_process as menu
from authority.menu_company import MenuCompanyOptions


class MenuCompanyTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.extension = self.root / menu.EXTENSION_ID
        shutil.copytree(menu.ROOT / 'src/authority/extensions' / menu.EXTENSION_ID, self.extension)
        self.owner = SimpleNamespace(enable_company_purchases=Mock(return_value='a' * 32),
                                     _company_trade_view_version=1, _company_purchase_statement_version=1,
                                     _company_sales=True)
        self.options = MenuCompanyOptions.from_flags(purchases=True, trade_view=True, sales=True, fleet_orders=True)
        journal = patch('authority.company_purchase_statements._state_path', return_value=self.root / 'journal')
        journal.start()
        self.addCleanup(journal.stop)

    def test_explicit_opt_in_and_stock_view_requirements(self):
        self.assertIsNone(MenuCompanyOptions.from_flags())
        for flags in ({'purchases': True}, {'sales': True}, {'fleet_orders': True}, {'trade_view': True},
                      {'purchases': True, 'undock_test': True}, {'undock_test': True}, {'sales': 1}):
            with self.subTest(flags=flags), self.assertRaises(ValueError):
                MenuCompanyOptions.from_flags(**flags)
        options = MenuCompanyOptions.from_flags(purchases=True, trade_view=True)
        menu.prepare_overlay(self.extension, company_options=options)
        manifest = (self.extension / 'ui.xml').read_text()
        self.assertIn('ui/company_trade_view_ui.lua', manifest)
        self.assertNotIn('company_fleet', manifest)
        self.assertNotIn('company_undock_hold', manifest)
        self.assertFalse((self.extension / 'md/company_client_undock.xml').exists())
        self.assertFalse((self.extension / 'md/company_fleet_lookup.xml').exists())

    def test_departure_is_negotiated_per_admission_and_uses_the_current_purchase_socket(self):
        options = MenuCompanyOptions.from_flags(purchases=True, trade_view=True, undock_test=True, sales=True)
        menu.prepare_overlay(self.extension, company_options=options)
        self.assertIn('ui/company_undock_hold.lua', (self.extension / 'ui.xml').read_text())
        self.assertTrue((self.extension / 'md/company_client_undock.xml').is_file())
        previous = None
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as game:
            game.bind(('127.0.0.1', 0))
            for index in (2, 3):
                with ExitStack() as stack:
                    actions = options.negotiate(self.owner, 'b' * 64, stack)
                    self.owner.enable_company_purchases.assert_called_with(trade_view=True, sales=True, undock=True)
                    config = actions.configure(self.extension, 'a' * 32, index)['purchase']
                    callbacks = actions.bind(self.owner, lambda sock: lambda peer: (
                        sock is actions.purchases.socket and peer == game.getsockname()))
                    exchange = callbacks['company_undock_exchange']
                    destination = ('127.0.0.1', config['port'])
                    if previous is not None:
                        self.assertNotEqual(config['undock_nonce'], previous['undock_nonce'])
                        self.assertNotEqual(config['undock_request'], previous['undock_request'])
                        game.sendto(packet, destination)
                        self.assertIsNone(exchange(None))
                    request = config['undock_request']
                    packet = (f"T|{config['lease']}|UNDOCK|{request}|cluster_06_sector002_macro|UPV-940"
                              "|507326418098681806|bay_macro|area_macro").encode('ascii')
                    game.sendto(packet, destination)
                    self.assertEqual(exchange(None)['request_id'], request)
                    previous = config
                self.assertEqual(actions.purchases.socket.fileno(), -1)

    def test_staged_registry_must_match_the_negotiated_epoch(self):
        menu.prepare_overlay(self.extension, company_options=self.options)
        with ExitStack() as stack:
            actions = self.options.negotiate(self.owner, 'b' * 64, stack)
            with self.assertRaisesRegex(ValueError, 'purchase seat context'):
                actions.configure(self.extension, 'c' * 32, 2)
            (self.extension / 'md/company_fleet_lookup.xml').unlink()
            with self.assertRaisesRegex(ValueError, 'prepared overlay'):
                actions.configure(self.extension, 'a' * 32, 2)
        self.assertEqual(actions.purchases.socket.fileno(), -1)
        self.assertEqual(actions.fleet.socket.fileno(), -1)

    def test_generation_scopes_the_seat_callbacks_and_local_datagrams(self):
        from lupa.luajit21 import LuaRuntime

        menu.prepare_overlay(self.extension, company_options=self.options)
        pinned = dict(epoch='a' * 32, issued_count=3, binding_bits='111', operational_bits='011', nonce='c' * 32)
        offer = SimpleNamespace(world_epoch='d' * 32, checkpoint_id='checkpoint-1', size=1, sha256='e' * 64,
                                connection_handle=1, baseline_id=1, load_generation=1, attempt_id='f' * 32)
        old_packet = None
        with (patch.object(menu, 'Checkpoint'), patch.object(menu, 'encode_bound_offer'),
              patch.object(menu, 'verify_join_snapshot', return_value=dict(pinned, mapping_sha256='6' * 64)),
              patch.object(menu, 'validate_full_snapshot', return_value=pinned), patch.object(menu, 'SessionWatch'),
              socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as game):
            game.bind(('127.0.0.1', 0))
            for index in (2, 3):
                with ExitStack() as stack:
                    actions = self.options.negotiate(self.owner, 'b' * 64, stack)
                    self.owner.enable_company_purchases.assert_called_with(
                        trade_view=True, sales=True, fleet_orders=True, fleet_order_version=2)
                    menu.stage_session(self.extension, bound=SimpleNamespace(offer=offer, marker='b' * 32),
                        target=self.root / '45841/save/save_009.xml.gz', index=index, participant_port=1024,
                        participant_lease='4' * 32, menu_nonce='5' * 32, pump=lambda: None,
                        read_log=lambda: b'', company_actions=actions)
                    descriptor = LuaRuntime().execute((self.extension / menu.SESSION_DESCRIPTOR).read_text())
                    self.assertEqual(descriptor.purchase.index, index)
                    self.assertTrue(descriptor.purchase.trade_view and descriptor.purchase.sales)
                    self.assertEqual(descriptor.fleet.version, 2)
                    self.assertEqual(descriptor.fleet.epoch, pinned['epoch'])
                    self.assertNotEqual(descriptor.purchase.port, descriptor.fleet.port)
                    authorized = False

                    def validator_for(sock):
                        return lambda peer: authorized and peer == game.getsockname() and sock.fileno() >= 0

                    callbacks = actions.bind(self.owner, validator_for)
                    self.assertEqual(set(callbacks), {
                        'company_purchase_exchange', 'company_purchase_statement', 'company_purchase_statement_result',
                        'company_sale_exchange', 'company_trade_view_exchange', 'company_fleet_exchange'})
                    fleet = callbacks['company_fleet_exchange']
                    endpoint = ('127.0.0.1', descriptor.fleet.port)
                    lease = descriptor.fleet.lease
                    packet = (f'F|{lease}|ORDER|{lease[:24]}00000001|1|BBS-493|cluster_06_sector002_macro'
                              '|30000|0|55000|append').encode('ascii')
                    game.sendto(packet, endpoint)
                    self.assertIsNone(fleet(None))
                    authorized = True
                    if old_packet is not None:
                        game.sendto(old_packet, endpoint)
                        self.assertIsNone(fleet(None))
                    game.sendto(packet, endpoint)
                    self.assertEqual(fleet(None)['queue_mode'], 'append')
                    self.assertIsNone(fleet(None))
                    old_packet = packet
                    menu.clear_session(self.extension)
                self.assertEqual(actions.fleet.socket.fileno(), -1)
                self.assertEqual(actions.purchases.socket.fileno(), -1)
