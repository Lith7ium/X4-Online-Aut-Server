"""Exercise optional publisher and observer flight trails on real loopback sockets."""
import json
import socket
import time
import unittest
from unittest.mock import patch

from authority.company_motion_service import CompanyMotionService, MAX_SAMPLE_AGE
from authority.company_motion_trail import compact_point


class FlightTrailServiceTests(unittest.TestCase):
    def setUp(self):
        self.service = CompanyMotionService(flight_trail_trial=True)
        self.addCleanup(self.service.close)
        self.service.set_running(True)
        self.grant = self.admit(1)
        self.source, self.source_reply = self.bind(self.grant, flight_trail=True)
        self.viewer, self.viewer_reply = self.bind(self.admit(2), flight_trail=True)

    def admit(self, index):
        return self.service.admit(index, f'{index:032x}', index, 'sector_a', 'a'*32, 'b'*32)

    def connect(self, service):
        peer = socket.create_connection(('127.0.0.1', service.port), timeout=1)
        peer.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.addCleanup(peer.close)
        stream = peer.makefile('rb')
        self.addCleanup(stream.close)
        return peer, stream

    def bind(self, grant, *, last_sequence=0, **capability):
        peer, stream = self.connect(self.service)
        self.send(peer, kind='bind_motion', ticket=grant['ticket'], **capability)
        expected = dict(kind='motion_bound', window=self.service.window, running=True, last_sequence=last_sequence)
        self.assertEqual(self.read(stream), expected | capability)
        return peer, stream

    @staticmethod
    def read(stream):
        return json.loads(stream.readline())

    def send(self, peer, **message):
        peer.sendall(json.dumps(message).encode() + b'\n')
        self.pump()

    def pump(self):
        for _ in range(3):
            self.service.poll()

    def sample(self, sequence, *, velocity=True, sector='sector_a'):
        return dict(version=4, sequence=sequence, index=self.grant['index'],
                    generation=self.grant['generation'], epoch=self.grant['epoch'], sector_macro=sector,
                    source_time=sequence/10, capture_time=sequence/10, x=sequence*8, y=10, z=0,
                    real_velocity=dict(x=80,y=0,z=0) if velocity else None,
                    orientation=dict(yaw=sequence/100,pitch=0,roll=0))

    def publish(self, sequence, previous=(), *, velocity=True, sector='sector_a'):
        sample = self.sample(sequence, velocity=velocity, sector=sector)
        options = {'trail': [compact_point(self.sample(seq, sector=sector)) for seq in previous]} if previous else {}
        self.send(self.source, kind='motion_sample', window=self.service.window, sample=sample, **options)
        self.assertEqual(self.read(self.source_reply),
                         dict(kind='motion_sampled', window=self.service.window, sequence=sequence))
        return options.get('trail')

    def view(self, view_id, *, indices=(1,), peer=None, sector='sector_a'):
        self.send(peer or self.viewer, kind='motion_view', window=self.service.window,
                  view_id=view_id, sector_macro=sector, indices=list(indices))

    def ack(self, frame, *, peer=None):
        sample = frame['sample']
        self.send(peer or self.viewer, kind='motion_received', window=self.service.window,
                  view_id=frame['view_id'], index=sample['index'], generation=sample['generation'],
                  sequence=sample['sequence'])

    def test_only_current_acknowledged_view_gets_suffix_and_unsubscribe_fences_old_ack(self):
        self.publish(1, velocity=False)
        self.publish(4, (2,3))
        self.view(1)
        first = self.read(self.viewer_reply)
        self.assertEqual(first['sample'], self.sample(4))
        self.assertNotIn('trail', first)

        # The provider coalesces 5–7 under the viewer's outstanding ACK.
        self.publish(5, (4,))
        self.publish(6, (4,5))
        expected = self.publish(7, (4,5,6))[1:]
        self.ack(first)
        latest = self.read(self.viewer_reply)
        self.assertEqual(latest['sample'], self.sample(7))
        self.assertEqual(latest['trail'], expected)
        self.assertTrue(all(len(row)==9 for row in latest['trail']))
        records = self.service.take_application_batch()
        self.assertEqual([record.sample for record in records], [self.sample(7)])

        self.view(2, indices=())
        self.publish(9, (7,8))
        self.view(3)
        self.ack(latest)  # Old view's in-flight ACK cannot seed re-subscription history.
        resumed = self.read(self.viewer_reply)
        self.assertEqual((resumed['view_id'], resumed['sample']['sequence']), (3,9))
        self.assertNotIn('trail', resumed)
        self.ack(resumed)

        old_peer, old_reply = self.bind(self.admit(3))
        self.view(1, peer=old_peer)
        old_sample = self.read(old_reply)
        self.ack(old_sample, peer=old_peer)
        expected = self.publish(16, (13,14,15))
        result, legacy = self.read(self.viewer_reply),self.read(old_reply)
        self.assertEqual(result['trail'], expected)  # No interpolation from 9 through missing 10–12.
        self.assertEqual(legacy, dict(kind='motion_snapshot', window=self.service.window,
                                      view_id=1, sample=self.sample(16)))

    def test_coalesced_rate_loss_and_sector_round_trip_cannot_reuse_the_previous_anchor(self):
        self.publish(1, velocity=False)
        self.view(1)
        self.ack(self.read(self.viewer_reply))
        self.publish(2)
        still_in_flight = self.read(self.viewer_reply)
        self.publish(3, velocity=False)
        self.publish(6, (4,5))
        self.ack(still_in_flight)
        held = self.read(self.viewer_reply)
        self.assertEqual(held['sample']['sequence'], 6)
        self.assertNotIn('trail', held)
        self.ack(held)
        self.publish(7, velocity=False, sector='sector_b')
        self.assertEqual(self.read(self.viewer_reply)['kind'], 'motion_end')
        self.publish(8, velocity=False)
        returned = self.read(self.viewer_reply)
        self.assertEqual(returned['sample']['sequence'], 8)
        self.assertNotIn('trail', returned)
        self.ack(returned)
        expected=self.publish(10, (9,))
        self.assertEqual(self.read(self.viewer_reply)['trail'], expected)

    def test_visibility_timeout_transport_rebind_and_window_changes_reset_the_anchor(self):
        self.publish(1, velocity=False)
        self.view(1)
        self.ack(self.read(self.viewer_reply))
        with patch('authority.company_motion_service.time.monotonic',
                   return_value=time.monotonic() + MAX_SAMPLE_AGE + .1):
            self.pump()
        self.assertEqual(self.read(self.viewer_reply)['kind'], 'motion_end')
        self.publish(4, (2,3))
        after_timeout = self.read(self.viewer_reply)
        self.assertNotIn('trail', after_timeout)
        self.ack(after_timeout)

        self.source.shutdown(socket.SHUT_RDWR)
        self.pump()
        self.assertEqual(self.read(self.viewer_reply)['kind'], 'motion_end')
        self.source, self.source_reply = self.bind(self.grant, last_sequence=4, flight_trail=True)
        self.publish(5, velocity=False)
        after_rebind = self.read(self.viewer_reply)
        self.assertNotIn('trail', after_rebind)
        self.ack(after_rebind)

        for running in (False, True):
            self.service.set_running(running)
            self.pump()
            for reply in (self.viewer_reply, self.source_reply):
                self.assertEqual(self.read(reply)['running'], running)
        self.publish(6, velocity=False)
        self.publish(9, (7,8))
        self.view(1)
        after_pause = self.read(self.viewer_reply)
        self.assertEqual(after_pause['sample']['sequence'], 9)
        self.assertNotIn('trail', after_pause)

    def test_forged_known_point_and_unnegotiated_payload_fail_closed(self):
        self.publish(1, velocity=False)
        self.publish(2)
        changed = compact_point(self.sample(2))
        changed[3] += 1
        self.send(self.source, kind='motion_sample', window=self.service.window, sample=self.sample(3),
                  trail=[changed])
        self.assertEqual(self.source_reply.readline(), b'')
        self.assertEqual(self.service.accepted_samples, 2)

        peer, stream = self.bind(self.admit(3))
        sample = dict(self.sample(1, velocity=False), index=3)
        self.send(peer, kind='motion_sample', window=self.service.window, sample=sample, trail=[])
        self.assertEqual(stream.readline(), b'')
        self.assertEqual(self.service.accepted_samples, 2)

    def test_disabled_or_false_capability_recovers_without_negotiating_history(self):
        disabled = CompanyMotionService()
        self.addCleanup(disabled.close)
        grant = disabled.admit(1, '1'*32, 1, 'sector_a', 'a'*32, 'b'*32)
        for service, credential, value in ((disabled,grant,True), (self.service,self.admit(3),False)):
            peer, stream = self.connect(service)
            peer.sendall(json.dumps(dict(kind='bind_motion',ticket=credential['ticket'],flight_trail=value)).encode()+b'\n')
            service.poll()
            self.assertEqual(stream.readline(), b'')
