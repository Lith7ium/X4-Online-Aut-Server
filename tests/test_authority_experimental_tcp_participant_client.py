"""Loopback TCP and fake local controllers; no X4, Windows, or WAN."""
import json
from pathlib import Path
import socket
import sys
import threading
import time
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'src'), str(ROOT/'tests')]
from authority.company_motion_reconnect import ReconnectingCompanyMotionClient
from authority.company_motion_service import CompanyMotionService
from authority.company_motion_source import CompanyMotionSource
from authority.company_motion_timing import MotionTransportTrace
from authority.experimental_tcp_participant_client import ExperimentalTCPParticipantClient
from authority.menu_motion import poll_menu_flight
import test_authority_experimental_tcp_participants as host_fixture


class Controller:
    def __init__(self): self.calls = []; self.response = True
    def pause(self, handles): self.calls.append(('pause', handles)); return self.response
    def resume(self, handles): self.calls.append(('resume', handles)); return self.response


def command(number=1, operation='pause', epoch='a'*32, handle=1):
    return {'version':1, 'kind':'participant_command', 'epoch':epoch,
            'connection_handle':handle, 'request_id':number, 'operation':operation}


def frame(value): return json.dumps(value, separators=(',', ':')).encode()+b'\n'


class ClientTest(unittest.TestCase):
    def setUp(self):
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.bind(('127.0.0.1',0)); self.listener.listen(1); self.addCleanup(self.listener.close)
        conn = socket.create_connection(self.listener.getsockname(), timeout=1)
        self.server, _ = self.listener.accept(); self.server.settimeout(1); self.addCleanup(self.server.close)
        self.controller = Controller()
        self.client = ExperimentalTCPParticipantClient(conn, self.controller, enabled=True, epoch='a'*32, handle=1, timeout=.2)
        self.addCleanup(lambda: self.client.close() if not (self.client._closed or self.client._failed) else None)

    def exchange(self, value):
        data = frame(value); self.server.sendall(data[:7]); self.client.poll(.1)
        self.server.sendall(data[7:]); self.client.poll(.1); self.client.poll(.1)
        return json.loads(self.server.recv(8192))

    def test_movement_readiness_wakes_without_consuming_or_skipping_control(self):
        movement, publisher = socket.socketpair()
        with movement, publisher:
            publisher.sendall(b'motion')
            start = time.monotonic()
            self.assertFalse(self.client.poll(1, wake_reader=movement))
            self.assertLess(time.monotonic() - start, .8)
            self.assertEqual(self.controller.calls, [])

            self.server.sendall(frame(command()))
            self.assertFalse(self.client.poll(1, wake_reader=movement))
            self.assertEqual(self.controller.calls, [('pause', (1,))])
            self.assertTrue(self.client.poll(1, wake_reader=movement))
            self.assertEqual(json.loads(self.server.recv(8192))['status'], 'confirmed')
            self.assertEqual(movement.recv(6), b'motion')

    def test_menu_control_keeps_priority_with_both_wake_readers_ready(self):
        movement, publisher = socket.socketpair()
        with movement, publisher, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as health:
            health.bind(('127.0.0.1', 0))
            health.sendto(b'receipt', health.getsockname())
            publisher.sendall(b'motion')
            self.server.sendall(frame(command()))
            observed = []
            motion = SimpleNamespace(
                wake_reader=movement, native_health_wake_reader=health,
                poll=lambda: observed.append((self.controller.calls.copy(), movement.recv(6),
                                              health.recvfrom(64)[0])))
            poll_menu_flight(self.client, motion, wake_on_motion=True)
            self.assertEqual(observed, [([('pause', (1,))], b'motion', b'receipt')])
            self.assertTrue(self.client.poll(.1))
            self.assertEqual(json.loads(self.server.recv(8192))['status'], 'confirmed')

    def test_native_motion_reader_follows_owned_running_link_and_control(self):
        service = CompanyMotionService()
        self.addCleanup(service.close)
        source = CompanyMotionSource()
        self.addCleanup(source.close)
        native = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(native.close)
        native.bind(('127.0.0.1', 0))
        epoch = 'c' * 32
        source.configure(epoch, 1)
        native.connect(source.socket.getsockname())
        service.set_running(True)
        grant = service.admit(1, 'b' * 32, 1, 'sector_a', 'a' * 32, epoch)
        trace = MotionTransportTrace()
        motion = ReconnectingCompanyMotionClient(service.port, grant, source,
                                                   lambda address: address == native.getsockname(),
                                                   transport_trace=trace)
        self.addCleanup(motion.close)

        def publish(sequence):
            capture = time.monotonic()
            packet = f'SAMPLE3|{epoch}|1|{sequence}|sector_a|{sequence}|{capture}|1|2|3|-|-|-|'
            native.send(source._prefix() + packet.encode('ascii'))

        self.assertIsNone(motion.native_motion_wake_reader)
        motion.poll()
        service.poll()
        motion.poll()
        self.assertIsNone(motion.native_motion_wake_reader)
        publish(1)
        motion.poll()
        service.poll()
        motion.poll()
        self.assertIs(motion.native_motion_wake_reader, source.socket)

        publish(2)
        service.set_running(False)
        service.poll()
        self.server.sendall(frame(command()))
        original_poll = motion.poll
        with unittest.mock.patch.object(motion, 'poll', wraps=original_poll) as transport:
            poll_menu_flight(self.client, motion, wake_on_motion=True, wake_on_native_motion=True)
            transport.assert_called_once()
            self.assertEqual(self.controller.calls, [('pause', (1,))])
        self.assertIsNone(motion.native_motion_wake_reader)
        self.assertEqual([row['sequence'] for row in trace.rows()
                          if row['stage'] == 'source_write_started'], [1])

        service.set_running(True)
        service.poll()
        motion.poll()
        self.assertIs(motion.native_motion_wake_reader, source.socket)
        service.close()
        motion.poll()
        self.assertIsNone(motion.native_motion_wake_reader)

    def test_local_native_reader_shared_with_health_is_selected_once(self):
        ready = object()
        remote = object()
        preview = object()
        motion = SimpleNamespace(wake_reader=remote, native_health_wake_reader=ready,
                                 native_motion_wake_reader=ready, preview_wake_reader=preview, poll=lambda: None)
        waits = []
        session = SimpleNamespace(poll=lambda timeout, *, wake_reader: waits.append((timeout, wake_reader)))
        poll_menu_flight(session, motion, wake_on_motion=True, wake_on_native_motion=True)
        self.assertEqual(waits, [(0.1, (ready, preview, remote))])

    def test_fragmented_commands_have_exact_receipts_and_increasing_ids(self):
        for number, op in ((4,'pause'),(9,'resume')):
            expected = dict(command(number,op), kind='participant_receipt', status='confirmed')
            self.assertEqual(self.exchange(command(number,op)), expected)
        self.assertEqual(self.controller.calls, [('pause',(1,)),('resume',(1,))])

    def test_stale_request_faults_without_second_dispatch(self):
        self.exchange(command())
        self.server.sendall(frame(command()))
        with self.assertRaises(ValueError): self.client.poll(.1)
        self.assertEqual(self.controller.calls, [('pause',(1,))])
        self.assertEqual(self.server.recv(1), b'')

    def test_controller_must_confirm(self):
        self.controller.response = False
        self.server.sendall(frame(command()))
        with self.assertRaises(RuntimeError): self.client.poll(.1)
        self.assertEqual(self.server.recv(1), b'')

    def test_reentrant_controller_fails_even_if_it_catches_error(self):
        def nested(_):
            try: self.client.poll()
            except RuntimeError: pass
            return True
        self.controller.pause = nested
        self.server.sendall(frame(command()))
        with self.assertRaises(RuntimeError): self.client.poll(.1)
        self.assertEqual(self.server.recv(1), b'')

    def test_late_controller_receipt_is_never_emitted(self):
        def slow(_): time.sleep(.22); return True
        self.controller.pause = slow
        self.server.sendall(frame(command()))
        with self.assertRaises(TimeoutError): self.client.poll(.1)
        self.assertEqual(self.server.recv(1), b'')

    def test_foreign_epoch_handle_and_duplicate_json_refused(self):
        for bad in (command(epoch='b'*32), command(handle=2), command(number=True),
                    b'{"version":1,"version":1}\n'):
            with self.subTest(bad=bad):
                fixture = ClientTest('test_stale_request_faults_without_second_dispatch'); fixture.setUp()
                try:
                    fixture.server.sendall(bad if isinstance(bad,bytes) else frame(bad))
                    with fixture.assertRaises(ValueError): fixture.client.poll(.1)
                    fixture.assertEqual(fixture.controller.calls, [])
                    fixture.assertEqual(fixture.server.recv(1), b'')
                finally: fixture.doCleanups()

    def test_peer_eof_before_controller_dispatch_refused(self):
        self.server.sendall(frame(command())); self.server.shutdown(socket.SHUT_WR)
        with self.assertRaises(RuntimeError): self.client.poll(.1)
        self.assertEqual(self.controller.calls, [])


class PairedAdapterTest(unittest.TestCase):
    def test_host_participant_and_pumpable_client_exchange(self):
        fixture = host_fixture.ParticipantTCPTest('test_adapter_refuses_use_outside_active_host_operation'); fixture.setUp()
        try:
            conn = fixture.connect(); fixture.offer_and_claim(conn)
            controller = Controller(); ready = threading.Event(); stop = threading.Event(); errors = []
            def client_loop():
                try:
                    conn.settimeout(1); ack = b''
                    while not ack.endswith(b'\n'): ack += conn.recv(1)
                    assert json.loads(ack)['kind'] == 'accepted'
                    adapter = ExperimentalTCPParticipantClient(conn, controller, enabled=True,
                                                               epoch='a'*32, handle=1, timeout=.5)
                    ready.set()
                    while not stop.is_set(): adapter.poll(.05)
                    if not adapter._failed: adapter.close()
                except BaseException as error: errors.append(error); ready.set()
            worker = threading.Thread(target=client_loop); worker.start()
            try:
                fixture.host.tick(.1)  # flush ACK, synchronously request resume
                self.assertTrue(ready.wait(1))
                second = fixture.connect()
                fixture.host.tick(.1)  # joining schedules pause of first client
                self.assertEqual(controller.calls, [('resume',(1,)),('pause',(1,))])
                self.assertEqual(fixture.world.session.state, 'saving')
                second.close()
            finally:
                stop.set(); worker.join(2)
            self.assertFalse(worker.is_alive()); self.assertEqual(errors, [])
        finally: fixture.doCleanups()


if __name__ == '__main__': unittest.main()
