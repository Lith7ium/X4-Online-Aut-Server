"""Exercise the Windows menu join with real Company UDP and a simulated Windows owner table."""
from contextlib import nullcontext
import hashlib
import socket
from types import SimpleNamespace
from unittest.mock import Mock, patch

import authority_menu_same_process as overlay
import authority_windows_menu_client as client
from authority import windows_motion_peer as peers
from authority.windows_fixture_workspace import WindowsFixtureWorkspace
from test_authority_windows_fixture_workspace import WindowsWorkspaceFixture


class WindowsCompanyJoinTests(WindowsWorkspaceFixture):
    def setUp(self):
        super().setUp()
        self.workspace = WindowsFixtureWorkspace(self.game, self.view_container, self.run_directory,
                                                 fresh_company_profile=True, menu_profile=True)
        self.workspace.prepare()
        self.addCleanup(self.workspace.close)
        self.menu = Mock(nonce='c' * 32, port=31990)
        self.process = Mock(spec=client.WindowsX4Process, pid=731)
        self.process.is_running.return_value = True
        self.process.owns_running_pid.side_effect = lambda pid: pid == self.process.pid

        self.options = client.MenuCompanyOptions(sales=True, fleet_orders=True, undock_test=True)
        image = self.root / 'placeholder.dll'
        image.write_bytes(b'fixture only')
        self.extension = client.install_menu(self.workspace, image, hashlib.sha256(image.read_bytes()).hexdigest(),
                                             self.menu, cockpit_radar_playback=True, company_options=self.options)
        self.descriptor = self.extension / client.SESSION_DESCRIPTOR
        self.game_socket = self.enterContext(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
        self.game_socket.bind(('127.0.0.1', 0))
        self.game_socket.settimeout(1)
        self.sender_pid = self.process.pid
        self.enterContext(patch.object(peers, '_windows_runtime', return_value=True))
        self.enterContext(patch.object(peers, '_load_udp_table_function', return_value=object()))
        self.enterContext(patch.object(peers, '_get_extended_udp_table', side_effect=self.owner_table))
        self.enterContext(patch('authority.company_purchase_statements._state_path', return_value=self.root / 'journal'))

        self.epoch = 'a' * 32
        pinned = dict(epoch=self.epoch, issued_count=3, binding_bits='111', operational_bits='111', nonce='b' * 32)
        self.enterContext(patch.object(overlay, 'verify_join_snapshot', return_value=dict(pinned, mapping_sha256='6' * 64)))
        self.enterContext(patch.object(overlay, 'validate_full_snapshot', return_value=pinned))
        self.enterContext(patch.object(overlay, 'encode_bound_offer'))
        self.enterContext(patch.object(overlay, 'BoundReceiptStream'))
        self.enterContext(patch.object(client, 'menu_motion_available', return_value=True))
        self.enterContext(patch.object(client, 'attach_menu_motion', return_value=Mock(failure=None)))

    def owner_table(self, family, api):
        if family == peers._AF_INET:
            return [('0.0.0.0', self.game_socket.getsockname()[1], self.sender_pid)]
        return []

    def join(self, generation, index, exercise, *, negotiation_error=None):
        from lupa.luajit21 import LuaRuntime

        ship = dict(ship_index=index, code='EST-929' if index == 2 else 'OVO-739')
        self.menu.select_ship.return_value = index
        owner = Mock(_company_trade_view_version=1, _company_purchase_statement_version=1, _company_sales=True)
        offer = SimpleNamespace(world_epoch='d' * 32, checkpoint_id='checkpoint-' + 'e' * 32, size=1, sha256='f' * 64,
                                connection_handle=1, baseline_id=1, load_generation=generation, attempt_id='7' * 32)
        owner.request_offer.return_value = SimpleNamespace(offer=offer, marker='b' * 32)
        owner.list_company_ships.return_value = [ship]
        owner.choose_company_ship.return_value = ship
        owner.enable_company_purchases.return_value = self.epoch
        owner.enable_company_purchases.side_effect = negotiation_error
        owner.copy_to_new_slot.side_effect = lambda source, target: target.write_bytes(b'x')
        session = Mock(company_seat_status='controlled', company_seat_at_admission='controlled')
        session.start.return_value = True

        def poll(timeout, **kwargs):
            descriptor = LuaRuntime().execute(self.descriptor.read_text())
            self.assertEqual(descriptor.purchase.index, index)
            self.assertEqual(descriptor.motion.index, index)
            self.assertTrue(self.workspace.guard())
            exercise(descriptor, session_type.call_args.kwargs, ship['code'])
            raise client.MenuCancelled()

        session.poll.side_effect = poll
        settings = dict(server_host='example.invalid', server_port=1234, server_fingerprint='8' * 64,
                        shared_key=b'k' * 32, file_token=None, file_slot=None)
        with patch.object(client, 'client_connection', return_value=nullcontext(owner)), \
                patch.object(client, 'ObservedClientSession', return_value=session) as session_type:
            result = client._join(self.workspace, self.process, self.menu, generation, settings, self.extension,
                                  60, 2, None, cockpit_radar_playback=True, company_options=self.options)
        owner.enable_company_purchases.assert_called_once_with(trade_view=True, sales=True, fleet_orders=True,
                                                               fleet_order_version=2, undock=True)
        if negotiation_error is None:
            self.assertIsNotNone(result)
            self.assertEqual(result['reserved_company_ship_index'], index)
            self.menu.finish.assert_called_with(generation, 'idle')
            session.close.assert_called_once()
        else:
            self.assertIsNone(result)
            self.menu.finish.assert_called_with(generation, 'company_unconfirmed')
            owner.download.assert_not_called()
            session_type.assert_not_called()
        self.assertFalse(self.descriptor.exists())
        self.assertFalse((self.workspace.save_dir / 'save_009.xml.gz').exists())
        self.assertTrue(self.workspace.guard())

    def test_unconfirmed_controls_leave_the_menu_ready_to_retry_before_download(self):
        for generation, error in enumerate((ConnectionError(), ValueError()), 1):
            self.join(generation, 2, None, negotiation_error=error)
        retried = Mock()
        self.join(3, 3, retried)
        retried.assert_called_once()

    def receive(self, prefix, channel):
        packet, peer = self.game_socket.recvfrom(1024)
        self.assertEqual(peer, ('127.0.0.1', channel.port))
        fields = packet.decode('ascii').split('|')
        self.assertEqual(fields[:2], [prefix, channel.lease])
        return fields[2:]

    def confirm_sale(self, shop, ship_code, callbacks, request):
        offer = dict(side='sell', ware='water', price_cents=3473, amount=60,
                     min_amount=2, cargo_units=2, free_units=0, tradeable=True)
        callbacks['company_trade_view_exchange'](dict(request, outcome='observed',
            company_balance_cents=930100, total_offers=1, offers=[offer]))
        header = self.receive('T', shop)
        self.assertEqual(header[:7], ['MARKET_PAGE', request['view_id'], '0', 'observed', '930100', '1', '1'])
        self.assertEqual(self.receive('T', shop)[4:8], ['sell', 'water', '3473', '60'])
        sale_id = header[7]
        packet = (f"T|{shop.lease}|SALE|{sale_id}|{request['view_id']}|sector|CTD-093|water|2|3473|{ship_code}")
        self.game_socket.sendto(packet.encode('ascii'), ('127.0.0.1', shop.port))
        exchange = callbacks['company_sale_exchange']
        sale = exchange(None)
        self.assertEqual(sale, dict(sale_id=sale_id, sector='sector', station_code='CTD-093',
                                    ware='water', quantity=2, price_cents=3473))
        exchange(dict(sale, outcome='confirmed', credited_cents=6900, company_balance_cents=937000,
                      cargo_units=0, ship_code=ship_code))
        self.assertEqual(self.receive('T', shop),
                         ['SALE_RECEIPT', sale_id, ship_code, 'confirmed', '6900', '937000', '0'])

    def test_orders_and_market_use_the_reserved_seat_and_process_until_return(self):
        previous = {}
        sockets = []

        def exchange(descriptor, callbacks, ship_code):
            for name in ('purchase', 'sale', 'undock', 'trade_view', 'fleet'):
                self.assertTrue(callable(callbacks[f'company_{name}_exchange']))
            trade = callbacks['company_trade_view_exchange']
            fleet = callbacks['company_fleet_exchange']
            orders, shop = descriptor.fleet, descriptor.purchase
            sockets.extend([fleet.__self__.socket, trade.__self__.socket])
            self.assertTrue(shop.sales and shop.trade_view and shop.undock_request)
            self.assertEqual(orders.version, 2)
            view = shop.lease[:24] + '00000001'
            order = orders.lease[:24] + '00000001'
            packets = {
                'trade': (f'T|{shop.lease}|MARKET|{view}|sector|CTD-093|0').encode(),
                'fleet': (f'F|{orders.lease}|ORDER|{order}|1|BBS-493|sector|30000|0|55000|append').encode(),
            }

            def send(messages):
                self.game_socket.sendto(messages['trade'], ('127.0.0.1', shop.port))
                self.game_socket.sendto(messages['fleet'], ('127.0.0.1', orders.port))

            if previous:
                send(previous)
                self.assertIsNone(trade(None))
                self.assertIsNone(fleet(None))
            self.sender_pid = 732
            send(packets)
            self.assertIsNone(trade(None))
            self.assertIsNone(fleet(None))
            self.sender_pid = self.process.pid
            send(packets)
            market = trade(None)
            self.assertEqual(market['view_id'], view)
            command = fleet(None)
            self.assertEqual((command['order_id'], command['queue_mode']), (order, 'append'))
            self.game_socket.sendto(packets['fleet'], ('127.0.0.1', orders.port))
            self.assertIsNone(fleet(None))
            self.assertIsNone(fleet(dict(command, outcome='accepted')))
            self.assertEqual(self.receive('F', orders), ['RESULT', order, 'accepted'])
            self.confirm_sale(shop, ship_code, callbacks, market)
            previous.update(packets)

        for generation, index in enumerate((2, 3), 1):
            self.join(generation, index, exchange)
            self.assertTrue(all(sock.fileno() == -1 for sock in sockets))
