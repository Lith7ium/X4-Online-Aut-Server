import csv
from pathlib import Path
import unittest

from authority.company_flight_path import LateralStep, assess_flight_path
from authority.company_motion_trail import compact_point


def pose(sequence, captured_at, *, game_time=None, x=0, y=0, z=0, velocity=(650, 0, 0), **identity):
    return dict({
        'version': 3,
        'epoch': 'a' * 32,
        'generation': 'b' * 32,
        'index': 2,
        'sector_macro': 'sector_a',
    }, **identity, sequence=sequence, capture_time=captured_at,
        source_time=captured_at if game_time is None else game_time,
        x=x, y=y, z=z, real_velocity=None if velocity is None else dict(zip('xyz', velocity, strict=True)))


class CompanyFlightPathTests(unittest.TestCase):
    def test_recorded_turn_requires_three_missing_captures(self):
        fixture = Path(__file__).parent / 'fixtures' / 'company_flight_history_turn.tsv'
        with fixture.open(newline='') as stream:
            samples = [
                pose(int(row['sequence']), float(row['relative_capture_s']),
                     game_time=float(row['relative_game_s']),
                     **{axis: float(row[f'd{axis}_m']) for axis in 'xyz'},
                     velocity=tuple(float(row[f'v{axis}_m_s']) for axis in 'xyz'))
                for row in csv.DictReader(stream, delimiter='\t')
            ]
        anchor, *history, current = samples
        assessed = assess_flight_path(anchor, current, [compact_point(s) for s in history])
        self.assertEqual(assessed.coverage, 'consecutive')
        self.assertIsNone(assessed.reason)
        self.assertEqual(assessed.checked_steps, 4)
        self.assertIsNone(assessed.first_excess)
        self.assertLess(assessed.maximum.metres, 50)
        partial = assess_flight_path(anchor, current, [compact_point(s) for s in history[1:]])
        self.assertEqual((partial.coverage, partial.reason, partial.checked_steps), ('partial', 'gap', 2))

    def test_partial_suffix_exposes_internal_120_m_step_without_proving_anchor(self):
        anchor = pose(76, 0)
        points = [pose(seq, (seq - 76) / 10, x=(seq - 76) * 65, z=0 if seq == 80 else 120)
                  for seq in range(80, 84)]
        known = assess_flight_path(points[0], points[1], [])
        self.assertEqual(known.first_excess, LateralStep(80, 81, 120))
        self.assertEqual(known.coverage, 'consecutive')
        suffix = [compact_point(p) for p in points[:-1]]
        checked = assess_flight_path(anchor, points[-1], suffix)
        self.assertEqual((checked.coverage, checked.reason, checked.checked_steps), ('partial', 'gap', 3))
        self.assertEqual(checked.first_excess, LateralStep(80, 81, 120))
        self.assertEqual(checked.maximum, checked.first_excess)
        missing = assess_flight_path(anchor, points[-1], suffix[1:])
        self.assertIsNone(missing.first_excess)

    def test_reports_first_and_maximum_in_order_using_capture_seconds(self):
        anchor = pose(1, 0, velocity=(600, -50, 0))
        middle = pose(2, .5, game_time=1, x=300, y=120, velocity=(600, 50, 0))
        end = pose(3, 1, game_time=2, x=600, y=330, velocity=(600, -50, 0))
        result = assess_flight_path(anchor, end, [compact_point(middle)])
        self.assertEqual(result.first_excess, LateralStep(1, 2, 70))
        self.assertEqual(result.maximum, LateralStep(2, 3, 160))

    def test_opposing_rates_are_indeterminate_and_stationary_step_uses_displacement(self):
        anchor = pose(10, 1)
        opposite = pose(11, 1.1, y=120, velocity=(-650, 0, 0))
        result = assess_flight_path(anchor, opposite, [])
        self.assertEqual((result.coverage, result.checked_steps, result.indeterminate_steps), ('consecutive', 0, 1))
        self.assertIsNone(result.maximum)
        still = pose(11, 1.1, velocity=(0, 0, 0))
        boundary = pose(12, 1.2, y=50, velocity=(0, 0, 0))
        result = assess_flight_path(still, boundary, [])
        self.assertEqual(result.maximum, LateralStep(11, 12, 50))
        self.assertIsNone(result.first_excess)

    def test_scope_changes_do_not_link_and_null_velocity_starts_a_new_chain(self):
        anchor = pose(1, 1)
        versions = {'version': 4, 'orientation': dict(yaw=0, pitch=0, roll=0)}
        for changed in ({'epoch': 'c' * 32}, {'generation': 'c' * 32}, {'index': 3},
                        {'sector_macro': 'sector_b'}, versions):
            with self.subTest(changed=changed):
                middle = pose(2, 1.1, **changed)
                current = pose(3, 1.2, **changed)
                result = assess_flight_path(anchor, current, [compact_point(middle)])
                self.assertEqual((result.coverage, result.reason, result.checked_steps),
                                 ('partial', 'different_scope', 1))
        null = pose(2, 1.1, velocity=None)
        self.assertEqual(assess_flight_path(anchor, null, []).reason, 'unknown_velocity')
        self.assertEqual(assess_flight_path(null, pose(3, 1.2), []).reason, 'unknown_velocity')

    def test_rejects_clock_regression_legacy_version_and_conflicting_echo(self):
        anchor, current = pose(2, 1.2), pose(4, 1.4)
        with self.assertRaisesRegex(ValueError, 'clocks precede'):
            assess_flight_path(anchor, current, [compact_point(pose(3, 1.1))])
        with self.assertRaisesRegex(ValueError, 'capture time'):
            assess_flight_path(anchor, pose(3, 1.2), [])
        with self.assertRaisesRegex(ValueError, 'source game time'):
            assess_flight_path(anchor, pose(3, 1.3, game_time=1.1), [])
        with self.assertRaisesRegex(ValueError, 'real-time motion'):
            legacy = pose(2, 1.2, version=1)
            legacy['velocity'] = legacy.pop('real_velocity')
            del legacy['capture_time']
            assess_flight_path(legacy, current, [])
        echoed = [compact_point(anchor), compact_point(pose(3, 1.3))]
        valid = assess_flight_path(anchor, current, echoed)
        self.assertEqual(valid.coverage, 'consecutive')
        self.assertEqual(valid.checked_steps, 2)
        echoed[0][3] = 50
        with self.assertRaisesRegex(ValueError, 'changed the known anchor'):
            assess_flight_path(anchor, current, echoed)
