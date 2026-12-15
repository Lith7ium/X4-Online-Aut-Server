"""Purchase, Fleet and motion leases across a rejoin in one process (offline, Windows, no X4).

Admission A works, admission B is configured and then aborted before any traffic, and session C is fresh. C uses the
same ship index, the same listening port as A and B, and the game side sends from the same local port as before.
Packets that carry A's or B's lease must be refused; C's own first packet must still be accepted. Ownership is checked
by the real WindowsMotionPeer, with this test process standing in for X4.
"""
import contextlib
import os
import socket
import sys
import time
import unittest
from unittest.mock import patch

from authority.company_fleet_source import CompanyFleetSource
from authority.company_motion_source import CompanyMotionSource
from authority.company_npc_measurement import native_capture_now
from authority.company_purchase_source import CompanyPurchaseSource
import authority.windows_motion_peer as peer_module

EPOCH = 'ef' * 16
SHIP = 7354
SECTOR = 'cluster_01_sector001_macro'


class ThisProcess(peer_module.WindowsX4Process):
    def __init__(self):
        self.pid = os.getpid()

    def owns_running_pid(self, pid):
        return pid == os.getpid()


@contextlib.contextmanager
def listening_port(port):
    """Give the next source's listening socket a chosen port instead of an OS-chosen one."""
    original = socket.socket.bind

    def bind(self, address):
        return original(self, ('127.0.0.1', port) if port and address == ('127.0.0.1', 0) else address)

    with patch.object(socket.socket, 'bind', bind):
        yield


def until(read, seconds=1):
    deadline = time.monotonic() + seconds
    while True:
        value = read()
        if value is not None or time.monotonic() >= deadline:
            return value
        time.sleep(.01)


class Fleet:
    name = 'fleet'

    def open(self):
        source = CompanyFleetSource(version=2)
        return source, source.configure(EPOCH)

    def configure_again(self, source):
        source.configure(EPOCH)

    def bind(self, source, check):
        source.bind_validator(check)

    def frame(self, settings, serial):
        lease = settings['lease']
        return (f'F|{lease}|ORDER|{lease[:24]}{serial:08x}|{SHIP}|WRN-302|{SECTOR}|1|0|2|append').encode('ascii')

    def read(self, source, check):
        return until(lambda: source.exchange(None))


class Purchase:
    name = 'purchase'

    def open(self):
        source = CompanyPurchaseSource()
        return source, source.configure(EPOCH, SHIP)

    def configure_again(self, source):
        source.configure(EPOCH, SHIP)

    def bind(self, source, check):
        source.bind_validator(check)

    def frame(self, settings, sequence):
        return f'T|{settings["lease"]}|{sequence}|{SECTOR}|UPV-940|water|2|1000|-'.encode('ascii')

    def read(self, source, check):
        return until(lambda: source.exchange(None))


class Motion:
    name = 'motion'

    def open(self):
        source = CompanyMotionSource()
        return source, source.configure(EPOCH, SHIP)

    def configure_again(self, source):
        source.configure(EPOCH, SHIP)

    def bind(self, source, check):
        pass   # the motion source takes its validator on every poll

    def frame(self, settings, sequence):
        now = native_capture_now()
        return (f'C|{settings["lease"]}|{settings["generation"]}|SAMPLE3|{EPOCH}|{SHIP}|{sequence}|{SECTOR}|'
                f'{now}|{now}|1|0|2|0|0|0|').encode('ascii')

    def read(self, source, check):
        return until(lambda: source.poll(check))


@unittest.skipUnless(sys.platform == 'win32', 'native Windows UDP owner table')
class RejoinLeases(unittest.TestCase):
    def setUp(self):
        self.closers = []

    def tearDown(self):
        for close in reversed(self.closers):
            close()

    def source(self, kind, port=0):
        with listening_port(port):
            source, settings = kind.open()
        self.closers.append(source.close)
        check = peer_module.WindowsMotionPeer(ThisProcess(), source.socket)
        return source, settings, check

    def game_socket(self, port=0):
        item = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.closers.append(item.close)
        item.bind(('127.0.0.1', port))
        return item

    def rejoin(self, kind):
        a, a_settings, a_check = self.source(kind)
        kind.bind(a, a_check)
        listen = a_settings['port']
        game = self.game_socket()
        game_port = game.getsockname()[1]
        game.sendto(kind.frame(a_settings, 1), ('127.0.0.1', listen))
        self.assertIsNotNone(kind.read(a, a_check), 'admission A must work')
        a.close()

        b, b_settings, _ = self.source(kind, listen)   # aborted: configured, then closed before any traffic
        b.close()

        c, c_settings, c_check = self.source(kind, listen)
        kind.bind(c, c_check)
        self.assertEqual((b_settings['port'], c_settings['port']), (listen, listen))
        self.assertEqual(len({a_settings['lease'], b_settings['lease'], c_settings['lease']}), 3)

        game.close()
        rebound = self.game_socket(game_port)
        self.assertTrue(c_check(('127.0.0.1', game_port)))   # the owner check passes for every packet below
        for stale in (a_settings, b_settings):
            rebound.sendto(kind.frame(stale, 1), ('127.0.0.1', listen))
        self.assertIsNone(kind.read(c, c_check), 'a stale lease reached the fresh session')

        rebound.sendto(kind.frame(c_settings, 1), ('127.0.0.1', listen))
        self.assertIsNotNone(kind.read(c, c_check), "the fresh session refused its own first packet")
        return a_settings, b_settings, c_settings

    def test_fleet_refuses_stale_leases_after_rejoin(self):
        self.rejoin(Fleet())

    def test_purchase_refuses_stale_leases_after_rejoin(self):
        self.rejoin(Purchase())

    def test_motion_refuses_stale_leases_and_generations_after_rejoin(self):
        a, b, c = self.rejoin(Motion())
        self.assertEqual(len({a['generation'], b['generation'], c['generation']}), 3)
        self.assertEqual(len({a['nonce'], b['nonce'], c['nonce']}), 3)

    def test_a_source_cannot_be_configured_twice(self):
        for kind in (Fleet(), Purchase(), Motion()):
            with self.subTest(kind.name):
                source, _, _ = self.source(kind)
                with self.assertRaises(ValueError):
                    kind.configure_again(source)


if __name__ == '__main__':
    unittest.main()
