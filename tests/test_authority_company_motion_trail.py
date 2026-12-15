"""The pilot's trial trail survives capture coalescing without creating extra snapshots."""
import csv
from pathlib import Path
import socket
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from authority.company_motion_client import CompanyMotionClient
from authority.company_motion_service import CompanyMotionService
from authority.company_motion_source import CompanyMotionSource
from authority.company_motion_trail import FlightTrail, compact_point, validate_trail


def pose(sequence, **changes):
    return dict(dict(version=3, index=1, sequence=sequence, epoch='e' * 32, generation='c' * 32,
                     sector_macro='sector_a', source_time=sequence / 10, capture_time=sequence / 10,
                     x=10 * sequence, y=0, z=0, real_velocity=dict(x=100, y=0, z=0)), **changes)


class FlightTrailTests(unittest.TestCase):
    def test_keeps_only_adjacent_points_in_one_native_frame(self):
        history = FlightTrail()
        for sequence in range(1, 8):
            history.record(pose(sequence))
        rows = history.previous_points(pose(7))
        self.assertEqual([row[0] for row in rows], [4, 5, 6])
        self.assertEqual(validate_trail(pose(7), rows), rows)
        self.assertEqual(history.previous_points(pose(7, x=0)), [])
        for boundary in (dict(generation='d' * 32), dict(sector_macro='sector_b'), dict(index=2),
                         dict(real_velocity=None), dict(capture_time=5), dict(sequence=10)):
            with self.subTest(boundary=boundary):
                previous = pose(7)
                current = pose(8)
                current.update(boundary)
                history.clear()
                history.record(previous)
                history.record(current)
                self.assertEqual(history.previous_points(current), [])

    def test_invalid_history_cannot_become_a_second_pose_or_reset_the_clock(self):
        current = pose(7)
        middle = compact_point(pose(5))
        for field, value in ((0, 5.0), (0, 4), (1, 20), (2, 0), (2, .65), (3, float('nan')),
                             (6, 5001), (8, False)):
            with self.subTest(field=field, value=value):
                row = middle.copy()
                row[field] = value
                with self.assertRaises(ValueError):
                    validate_trail(current, [compact_point(pose(4)), row, compact_point(pose(6))])
        with self.assertRaises(ValueError):
            validate_trail(pose(7, real_velocity=None), [compact_point(pose(6))])

    def test_udp_coalescing_carries_three_prior_captures_to_a_subscribed_pilot(self):
        service = CompanyMotionService(flight_trail_trial=True)
        self.addCleanup(service.close)
        epoch = 'e' * 32
        sender_grant, observer_grant = (
            service.admit(i, f'{i:032x}', i, 'sector_a', 'a' * 32, epoch) for i in (1, 2))
        service.set_running(True)
        source = CompanyMotionSource(flight_trail_trial=True)
        self.addCleanup(source.close)
        config = source.configure(epoch, 1)
        native = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(native.close)
        native.bind(('127.0.0.1', 0))
        sender = CompanyMotionClient(service.port, sender_grant, source, lambda peer: peer == native.getsockname())
        self.addCleanup(sender.close)
        snapshots, trails = [], []
        observer_source = SimpleNamespace(registry=(epoch, 2), poll=lambda validate: None)
        observer = CompanyMotionClient(service.port, observer_grant, observer_source, lambda _: True,
                                       on_snapshot=lambda sample: snapshots.append(sample['sequence']),
                                       on_end=lambda *_: None,
                                       on_flight_trail=lambda sample, rows, result: trails.append((sample['sequence'], rows, result)))
        self.addCleanup(observer.close)
        observer.set_view('sector_a', [1])

        def pump():
            for _ in range(15):
                sender.poll()
                observer.poll()
                service.poll()

        def emit(sequence, game, captured, components):
            values = '|'.join(map(str, components))
            row = (f'C|{config["lease"]}|{config["generation"]}|SAMPLE3|{epoch}|1|{sequence}|sector_a|'
                   f'{game}|{captured}|{values}|')
            native.sendto(row.encode(), ('127.0.0.1', config['port']))

        fixture = Path(__file__).with_name('fixtures') / 'company_flight_history_turn.tsv'
        with fixture.open(encoding='ascii') as stream:
            turn = list(csv.DictReader(stream, delimiter='\t'))
        axes = ('dx_m', 'dy_m', 'dz_m', 'vx_m_s', 'vy_m_s', 'vz_m_s')
        with (patch('authority.company_motion_source.native_capture_now', return_value=100.0),
              patch('authority.company_motion_client.time') as local_time):
            local_time.monotonic.return_value = 10.0
            pump()
            # A moving ship binds with its current native rate. The client's
            # first network pose must still establish a rate-less baseline.
            emit(332, .9, 100.9, [0, 0, 0, -4500, -500, 1100])
            pump()
            for row in turn:
                emit(int(row['sequence']), 1 + float(row['relative_game_s']), 101 + float(row['relative_capture_s']),
                     [row[axis] for axis in axes])
                if row['sequence'] == '333':
                    pump()  # Anchor before coalescing the next four native samples.
            pump()
            local_time.monotonic.return_value += 5
            emit(338, 1.6, 101.6, [turn[-1][axis] for axis in axes])
            pump()
        self.assertEqual(snapshots, [])  # Each newest endpoint used the trial callback exactly once.
        self.assertEqual([(sequence, [row[0] for row in rows]) for sequence, rows, _ in trails],
                         [(332, []), (333, []), (337, [334, 335, 336]), (338, [])])
        recovered = trails[2][2]
        self.assertEqual((recovered.coverage, recovered.checked_steps, recovered.first_excess), ('consecutive', 4, None))
        self.assertEqual(trails[-1][2].reason, 'no_anchor')
        self.assertEqual([row[3:] for row in trails[2][1]], [[float(row[axis]) for axis in axes] for row in turn[1:4]])
        self.assertEqual(service.accepted_samples, 4)
