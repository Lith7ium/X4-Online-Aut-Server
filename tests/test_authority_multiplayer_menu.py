import concurrent.futures
from contextlib import closing
from pathlib import Path
import socket
import tempfile
import threading
import time
import unittest
from unittest.mock import AsyncMock, patch

from authority.direct_join_security import confirm_trusted_pin, derive_shared_key, load_trusted_pin
from authority.multiplayer_menu import MenuCancelled, MultiplayerMenu


class MenuDriver:
    def __init__(self, menu, sock):
        self.menu = menu
        self.sock = sock
        self.sequence = 0

    def send(self, *fields, repeat=False):
        if not repeat:
            self.sequence += 1
        prefix = f'X4MENU1|{self.menu.nonce}|{self.sequence}|'
        packet = (prefix + '|'.join(fields)).encode('ascii')
        self.sock.sendto(packet, ('127.0.0.1', self.menu.port))
        reply = self.sock.recv(769)
        self.assert_frame(reply, prefix)
        return reply.decode('ascii')[len(prefix):].split('|')

    @staticmethod
    def assert_frame(reply, prefix):
        if len(reply) > 768 or not reply.startswith((prefix + 'state|').encode()):
            raise AssertionError('unexpected menu reply')

    def wait(self, status):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            view = self.send('state', '0')
            if view[1] == status:
                return view
            time.sleep(0.01)
        raise AssertionError(f'menu did not enter {status}')


class InGameMenuTests(unittest.TestCase):
    def test_confirm_choose_ship_and_reconnect_with_changed_pin(self):
        with tempfile.TemporaryDirectory() as directory, closing(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) as sock:
            state = Path(directory)
            sock.bind(('127.0.0.1', 0))
            sock.settimeout(1)
            with MultiplayerMenu(state, lambda peer, port: peer == sock.getsockname()) as menu:
                gui = MenuDriver(menu, sock)
                gui.wait('idle')
                gui.send('add','HOST.test','47000','','')
                self.assertIn('host.test,47000', gui.send('state', '0')[3])
                for attempt, status in enumerate(('confirm_pin','changed_pin')):
                    fingerprint = str(attempt + 1) * 64
                    with patch('authority.multiplayer_menu.probe_certificate', new=AsyncMock(return_value=fingerprint)), \
                            concurrent.futures.ThreadPoolExecutor(1) as workers:
                        result = workers.submit(menu.connection, lambda: None)
                        password = 'menu-only-password'
                        gui.send('connect', 'host.test', '47000', password.encode().hex())
                        self.assertEqual(gui.wait(status)[2], fingerprint)
                        gui.send('trust', fingerprint)
                        generation, settings = result.result(timeout=3)
                        self.assertEqual(settings['shared_key'], derive_shared_key(password, fingerprint))
                        self.assertIsNone(settings['file_token'])
                        self.assertEqual(gui.send('state', '0')[1], 'connecting')
                        menu.progress(generation, 'waiting_for_world')
                        self.assertEqual(gui.wait('waiting_for_world')[1], 'waiting_for_world')
                        chosen = workers.submit(menu.select_ship, generation,
                                                [{'ship_index': 1077, 'code': 'BBS-493'}], lambda: None)
                        self.assertEqual(gui.wait('select_ship')[4], '1077,BBS-493')
                        ack = gui.send('select_ship', '1077')
                        self.assertEqual(ack, gui.send('select_ship', '1077', repeat=True))
                        self.assertEqual(chosen.result(timeout=3), 1077)
                        if attempt == 0:
                            menu.finish(generation, 'company_unconfirmed')
                            status = gui.wait('company_unconfirmed')
                            self.assertIn('host.test,47000', status[3])
                            self.assertEqual(status[4], '')
                            continue
                        for phase in ('receiving_save', 'checking_loading_save'):
                            menu.progress(generation, phase)
                            self.assertEqual(gui.wait(phase)[1], phase)
                        menu.finish(generation, 'joined')
                        gui.wait('joined')
                        gui.send('cancel')
                        with self.assertRaises(MenuCancelled):
                            menu.progress(generation, 'receiving_save')
                        self.assertEqual(gui.send('state', '0')[1], 'idle')
                for file in state.iterdir():
                    self.assertNotIn(password.encode(), file.read_bytes())
                    self.assertNotIn(settings['shared_key'], file.read_bytes())

    def test_invalid_address_can_be_corrected_in_the_same_menu(self):
        with tempfile.TemporaryDirectory() as state, closing(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) as sock:
            sock.bind(('127.0.0.1', 0))
            sock.settimeout(1)
            with MultiplayerMenu(state, lambda peer, port: peer == sock.getsockname()) as menu:
                gui = MenuDriver(menu, sock)
                gui.wait('idle')
                self.assertEqual(gui.send('connect', '999.9.9.9', '47000', '')[1], 'invalid_address')
                self.assertEqual(gui.send('add', 'host.test', '65536', '', '')[1], 'invalid_address')
                self.assertFalse(menu.servers)
                reply = gui.send('add', 'host.test', '47000', '', '')
                self.assertEqual(reply[1], 'idle')
                self.assertEqual(reply[3], 'host.test,47000')

    def test_delete_removes_only_the_selected_endpoint_and_preserves_trust(self):
        with tempfile.TemporaryDirectory() as state, closing(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) as sock:
            sock.bind(('127.0.0.1', 0))
            sock.settimeout(1)
            fingerprint = 'a' * 64
            remaining = 'host.test,47001;other.test,47000'
            with MultiplayerMenu(state, lambda peer, port: peer == sock.getsockname()) as menu:
                gui = MenuDriver(menu, sock)
                gui.wait('idle')
                gui.send('add', 'host.test', '47000', '', '')
                gui.send('add', 'host.test', '47001', '', '')
                added = gui.send('add', 'other.test', '47000', '', '')
                self.assertEqual(added[3], 'host.test,47000;' + remaining)
                confirm_trusted_pin(menu.pins, 'host.test', 47000, fingerprint, expected_previous=None)
                reply = gui.send('delete', 'HOST.test', '47000')
                self.assertEqual(reply[1], 'idle')
                self.assertEqual(reply[3], remaining)
            with MultiplayerMenu(state, lambda peer, port: peer == sock.getsockname()) as reopened:
                self.assertEqual(MenuDriver(reopened, sock).wait('idle')[3], remaining)
                self.assertEqual(load_trusted_pin(reopened.pins, 'host.test', 47000), fingerprint)

    def test_delete_rejects_malformed_requests_and_preserves_an_active_join(self):
        with tempfile.TemporaryDirectory() as state, closing(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) as sock:
            sock.bind(('127.0.0.1', 0))
            sock.settimeout(1)
            with MultiplayerMenu(state, lambda peer, port: peer == sock.getsockname()) as menu:
                gui = MenuDriver(menu, sock)
                gui.wait('idle')
                gui.send('add', 'host.test', '47000', '', '')
                for args in [('host.test',), ('host.test', '47000', 'extra'), ('host.test', '047000')]:
                    with self.subTest(args=args):
                        self.assertEqual(gui.send('delete', *args)[3], 'host.test,47000')
                self.assertEqual(gui.send('connect', 'host.test', '47000', '')[1], 'connecting')
                reply = gui.send('delete', 'host.test', '47000')
                self.assertEqual(reply[1], 'connecting')
                self.assertEqual(reply[3], 'host.test,47000')

    def test_long_addresses_are_paginated_and_cancel_interrupts_trust(self):
        with tempfile.TemporaryDirectory() as directory, closing(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) as sock:
            sock.bind(('127.0.0.1', 0))
            sock.settimeout(1)
            with MultiplayerMenu(directory, lambda peer, port: peer == sock.getsockname()) as menu:
                gui = MenuDriver(menu, sock)
                gui.wait('idle')
                for number in range(10):
                    name = '.'.join(['a' * 50] * 4 + [f'test{number}'])
                    gui.send('add', name, '47000', '', '')
                first = gui.send('state','0')
                last = gui.send('state',str(int(first[6]) - 1))
                self.assertGreater(int(first[6]), 1)
                self.assertNotEqual(first[3], last[3])
                with patch('authority.multiplayer_menu.probe_certificate',new=AsyncMock(return_value='f' * 64)):
                    callback_stop = threading.Event()
                    def keepalive():
                        if callback_stop.is_set():
                            raise RuntimeError('game closed')
                    with concurrent.futures.ThreadPoolExecutor(1) as worker:
                        result = worker.submit(menu.connection, keepalive)
                        gui.send('connect', 'host.test', '47000', '')
                        gui.wait('confirm_pin')
                        gui.send('cancel')
                        callback_stop.set()
                        with self.assertRaisesRegex(RuntimeError,'game closed'):
                            result.result(timeout=3)
                self.assertFalse((Path(directory) / 'trusted-hosts.sqlite3').exists())
