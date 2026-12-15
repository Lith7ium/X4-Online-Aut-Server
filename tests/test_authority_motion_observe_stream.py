"""Exercise bounded observation via real Lua owner/setter; never starts X4."""
from base64 import b64encode
import struct
import sys
import time
import subprocess
import unittest
from pathlib import Path

from authority.company_motion_observer import CompanyMotionObserver, MAX_NATIVE_DATAGRAM, TRAIL_SAMPLE_SUFFIX
from authority.company_motion_trail import compact_point
from run_fixture_lua import _fixture_runtime

ROOT = Path(__file__).resolve().parents[1]

class ObserveStreamTest(unittest.TestCase):
    def test_owner_and_setter(self):
        subprocess.run(['luajit', 'tests/authority_motion_observe_stream.lua'], cwd=ROOT,
                       check=True, capture_output=True, text=True, timeout=5)


class FlightTrailStreamTest(unittest.TestCase):
    epoch = 'a' * 32
    prefix = ('C|' + 'b' * 32 + '|' + 'c' * 32 + '|').encode('ascii')

    def sample(self, sequence, sector='sector'):
        return dict(version=4, epoch=self.epoch, generation='d' * 32, sector_macro=sector,
                    index=2, sequence=sequence, source_time=7+sequence/10,
                    capture_time=17000+sequence/10, x=50+sequence/9, y=-0.05, z=-697.124361,
                    real_velocity=dict(x=+4727.33337, y=-79.24950431, z=-.12345678987654321),
                    orientation=dict(yaw=-.3, pitch=.2, roll=.4))

    def observer(self, sent, *, enabled=True, sector='sector'):
        result = CompanyMotionObserver((self.epoch, 1), lambda message: sent.append(message) or True,
                                       cockpit_playback_slots=1, roster_with_samples=True,
                                       private_map_marker=True, flight_trail_trial=enabled)
        result.bind_views(lambda _: None)
        result.set_pilot_roster((2,))
        for slot in ('cockpit','map'):
            result.receive(['VIEW', slot, '1', self.epoch, sector, '2', '0x22', 'TST-002'])
        return result

    def test_exact_compact_doubles_cross_lua_once_without_attitude_history_or_extra_ack(self):
        sent = []
        observer = self.observer(sent)
        sample = self.sample(4)
        trail = [compact_point(self.sample(seq)) for seq in (1, 2, 3)]
        observer.snapshot_with_trail(sample, trail)
        self.assertEqual(len(sent), 3)  # One roster heartbeat and one newest per current slot.
        cockpit, map_packet = sent[-2:]
        self.assertIn(TRAIL_SAMPLE_SUFFIX, cockpit)
        self.assertNotIn(TRAIL_SAMPLE_SUFFIX, map_packet)
        self.assertLessEqual(len(self.prefix) + len(cockpit), MAX_NATIVE_DATAGRAM)

        lua = _fixture_runtime()
        module = lua.execute((ROOT/'src/authority/lua/company_observer_stream.lua').read_bytes())
        playback, echoes = [], []
        pending = [self.prefix + entry.encode('ascii') for entry in sent]
        table = lua.table_from
        def send(_, packet):
            echoes.append(packet)
            fields = packet.removeprefix(self.prefix).decode('ascii').split('|')
            observer.receive(fields)
            return True
        net = table({b'receive':lambda _: pending.pop(0) if pending else None, b'send':send})
        binding = table({b'epoch':self.epoch.encode(), b'sector_macro':b'sector', b'index':2,
                         b'actor':b'0x22', b'code':b'TST-002'})
        reader = table({b'tick':lambda _:binding, b'matches':lambda *_:True})
        controller = table({b'view':lambda *_:None, b'tick':lambda *_:None,
                            b'sample':lambda _self,_binding,_serial,pose,_when,_slot:playback.append(pose)})
        roster = table({b'set_pilot_roster':lambda *_:True})
        now = time.perf_counter() if sys.platform == 'win32' else time.monotonic()
        stream = module.new(table({b'cockpit': reader,b'map':reader}), self.epoch.encode(), net, self.prefix,
                            lambda:now,controller,roster,None,None,None,True,None,True)
        stream.tick(stream,True)
        self.assertEqual(len(playback), 1)
        played, = playback
        self.assertEqual(played[b'sequence'], 4)
        self.assertEqual(played[b'capture_time'], sample['capture_time'])
        self.assertEqual(played[b'attitude'][b'yaw'], sample['orientation']['yaw'])
        got = [[played[b'trail'][row][field] for field in range(1, 10)] for row in range(1, 4)]
        self.assertEqual(got, trail)
        self.assertIsNone(played[b'trail'][1][b'attitude'])
        self.assertEqual(observer.stats()['samples_confirmed'], 2)
        self.assertEqual(sum(b'|SEEN4|' in entry for entry in echoes), 2)

        base, _ = cockpit.split(TRAIL_SAMPLE_SUFFIX)
        bad_rows = [struct.pack('>9d', *trail[-1]), struct.pack('<9d', *trail[0])[:-1]]
        for corrupt in (float('nan'), float('inf'), -float('inf')):
            values = trail[2].copy()
            values[6] = corrupt
            bad_rows.append(struct.pack('<9d', *values))
        for raw in bad_rows:
            pending.append(self.prefix + (base + TRAIL_SAMPLE_SUFFIX).encode() + b64encode(raw))
        pending.append(self.prefix + (base + TRAIL_SAMPLE_SUFFIX + ('?' * 96)).encode())
        pending.append(self.prefix + (map_packet + TRAIL_SAMPLE_SUFFIX).encode() + b64encode(struct.pack('<9d', *trail[-1])))
        stream.tick(stream,True)
        self.assertEqual(len(playback), 1)
        self.assertEqual(sum(b'|SEEN4|' in entry for entry in echoes), 2)

        sent = []
        observer = self.observer(sent)
        observer.snapshot_with_trail(self.sample(5), trail)
        self.assertTrue(all(TRAIL_SAMPLE_SUFFIX not in packet for packet in sent))
        self.assertEqual(sum(packet.startswith('REMOTE4|') for packet in sent), 2)

    def test_ordinary_when_disabled_unrostered_or_a_complete_trail_would_overflow(self):
        sector = 's' * 128
        sample = self.sample(4, sector)
        for name, value in dict(x=-9999999.34567891, y=9765432.134567891, z=9234567.234567891,
                                source_time=99999999999.8912, capture_time=999999999999.8912).items():
            sample[name] = value
        sample['sequence'] = 9007199254740991
        trail = [compact_point(sample | {'sequence':sample['sequence']-step,
                                         'capture_time':sample['capture_time']-step/10})
                 for step in (3, 2, 1)]
        for enabled, roster in ((False, (2,)), (True, ()), (True, (2,))):
            with self.subTest(enabled=enabled, roster=roster):
                sent = []
                observer = self.observer(sent, enabled=enabled, sector=sector)
                observer.set_pilot_roster(roster)
                observer.snapshot_with_trail(sample, trail)
                cockpit = next(msg for msg in sent if msg.startswith('REMOTE4|cockpit|'))
                if enabled and roster:
                    self.assertGreater(len(self.prefix) + len(cockpit) + len(TRAIL_SAMPLE_SUFFIX) + 3*96,
                                       MAX_NATIVE_DATAGRAM)
                self.assertNotIn(TRAIL_SAMPLE_SUFFIX, cockpit)

if __name__ == '__main__':
    unittest.main()
