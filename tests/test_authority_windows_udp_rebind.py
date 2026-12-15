"""Windows UDP ownership across a rapid close and rebind of the same local port (offline, no X4).

This test process stands in for X4: WindowsMotionPeer reads the real Windows UDP owner table. A child Python process
stands in for any other process that takes the same port. Each admission gets a new CompanyFleetSource, so a new
listening socket and a new lease, as the private menu does per admission.
"""
import os
import socket
import subprocess
import sys
import time
import unittest

from authority.company_fleet_source import CompanyFleetSource
import authority.windows_motion_peer as peer_module

EPOCH = 'cd' * 16
CHILD = r'''
import socket, sys
port, target, frame, mode = int(sys.argv[1]), int(sys.argv[2]), bytes.fromhex(sys.argv[3]), sys.argv[4]
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.bind(('127.0.0.1', port))
s.sendto(frame, ('127.0.0.1', target))
print('sent', flush=True)
if mode == 'hold':
    sys.stdin.readline()
s.close()
'''


class ThisProcess(peer_module.WindowsX4Process):
    def __init__(self):
        self.pid = os.getpid()

    def owns_running_pid(self, pid):
        return pid == os.getpid()


def frame(lease, serial):
    order_id = lease[:24] + f'{serial:08x}'
    return f'F|{lease}|ORDER|{order_id}|7354|WRN-302|cluster_01_sector001_macro|1|0|2|append'.encode('ascii')


@unittest.skipUnless(sys.platform == 'win32', 'native Windows UDP owner table')
class SamePortRebind(unittest.TestCase):
    def setUp(self):
        self.closers = []

    def tearDown(self):
        for close in reversed(self.closers):
            close()

    def admission(self):
        source = CompanyFleetSource(version=2)
        settings = source.configure(EPOCH)
        check = peer_module.WindowsMotionPeer(ThisProcess(), source.socket)
        source.bind_validator(check)
        self.closers.append(source.close)
        return source, settings, check

    def game_socket(self, port=0):
        item = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.closers.append(item.close)
        item.bind(('127.0.0.1', port))
        return item

    def offered(self, source, seconds=1):
        deadline = time.monotonic() + seconds
        while True:
            order = source.exchange(None)
            if order is not None or time.monotonic() >= deadline:
                return order
            time.sleep(.01)

    def child(self, port, target, data, mode):
        process = subprocess.Popen([sys.executable, '-I', '-c', CHILD, str(port), str(target), data.hex(), mode],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.addCleanup(process.kill)
        self.addCleanup(process.wait)
        self.assertEqual(process.stdout.readline().strip(), 'sent')
        return process

    def test_stale_lease_from_a_rebound_socket_is_refused_although_the_owner_check_passes(self):
        old, old_settings, _ = self.admission()
        first = self.game_socket()
        port = first.getsockname()[1]
        first.sendto(frame(old_settings['lease'], 1), ('127.0.0.1', old_settings['port']))
        self.assertIsNotNone(self.offered(old))   # the real owner table accepted the first admission

        new, settings, check = self.admission()
        # Sent before the old socket closes, read only after the same port is bound again.
        first.sendto(frame(old_settings['lease'], 2), ('127.0.0.1', settings['port']))
        first.close()
        old.close()
        rebound = self.game_socket(port)
        self.assertTrue(check(('127.0.0.1', port)))   # the owner table cannot tell the two sockets apart
        self.assertIsNone(self.offered(new))          # the lease does

        rebound.sendto(frame(settings['lease'], 1), ('127.0.0.1', settings['port']))
        self.assertEqual(self.offered(new)['order_id'], settings['lease'][:24] + '00000001')

    def test_another_process_on_the_same_port_is_refused(self):
        new, settings, check = self.admission()
        mine = self.game_socket()
        port = mine.getsockname()[1]
        mine.close()
        child = self.child(port, settings['port'], frame(settings['lease'], 1), 'hold')
        self.assertFalse(check(('127.0.0.1', port)))
        self.assertIsNone(self.offered(new))
        child.stdin.write('\n')
        child.stdin.flush()
        self.assertEqual(child.wait(5), 0)

        # The refusal neither pinned that sender nor used up the serial.
        rebound = self.game_socket(port)
        rebound.sendto(frame(settings['lease'], 1), ('127.0.0.1', settings['port']))
        self.assertEqual(self.offered(new)['order_id'], settings['lease'][:24] + '00000001')

    def test_a_queued_datagram_is_judged_by_the_port_owner_when_it_is_read(self):
        # Limit, not a wanted behaviour: the sender here knows the current lease.
        new, settings, _ = self.admission()
        mine = self.game_socket()
        port = mine.getsockname()[1]
        mine.close()
        child = self.child(port, settings['port'], frame(settings['lease'], 1), 'exit')
        self.assertEqual(child.wait(5), 0)
        self.game_socket(port)                 # this process takes the port before the datagram is read
        self.assertIsNotNone(self.offered(new))


if __name__ == '__main__':
    unittest.main()
