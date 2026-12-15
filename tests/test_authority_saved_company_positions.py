"""Offline report comparison with synthetic registry observations."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from xml.parsers.expat import ParserCreate

import authority_saved_company_positions as subject


class SavedCompanyPositionsTests(unittest.TestCase):
    def test_ship_left_in_an_earlier_window_cannot_decide_final_status(self):
        checkpoint = SimpleNamespace(checkpoint_id='confirmed', sha256='digest', marker='marker')
        store = SimpleNamespace(latest_marked_confirmed=lambda: checkpoint, latest=lambda: checkpoint)
        position = dict(x=5, y=0, z=0, sector_macro='sector_a', window=1)
        earlier = dict(ship_index=1, last_accepted_position=position)
        final = dict(ship_index=2, last_accepted_position=dict(position, window=3))
        traffic = dict(window=4, running=False, active=[], recently_closed=[earlier, final],
                       older_grants_omitted=0)
        result = dict(success=True, final_world_state='paused', owned_processes_remaining=[],
                      final_checkpoint_id=checkpoint.checkpoint_id, final_checkpoint_sha256=checkpoint.sha256,
                      company_motion_participants=traffic)
        saved = {index: ('sector_a', (5, 0, 0)) for index in (1, 2)}
        with patch.object(subject, 'verify_saved_marker'), patch.object(subject, '_saved_positions', return_value=saved):
            for x, expected in [(5, 'match'), (25, 'mismatch')]:
                position['x'] = x
                report = subject.compare(result, store)
                self.assertEqual(report['status'], 'unknown')
                first, second = report['pilots']
                self.assertEqual(first['status'], 'unknown')
                self.assertEqual(second['status'], 'match')
                self.assertNotIn('earlier_observation', second)
                evidence = first['earlier_observation']
                self.assertEqual((evidence['window'], evidence['distance_m'], evidence['status']),
                                 (1, x - 5, expected))
            for invalid in [True, 1.0, -1, 0, 2, 5]:
                position['window'] = invalid
                self.assertNotIn('earlier_observation', subject.compare(result, store)['pilots'][0])
            position['window'] = 1
            traffic['window'] = 3
            self.assertEqual(subject.compare(result, store)['status'], 'unknown')
            traffic['window'] = 4
            traffic['older_grants_omitted'] = 1
            self.assertNotIn('earlier_observation', subject.compare(result, store)['pilots'][0])
            traffic['older_grants_omitted'] = 0
            traffic['recently_closed'].append(earlier)
            self.assertNotIn('earlier_observation', subject.compare(result, store)['pilots'][0])

    def test_only_direct_or_translated_undocked_company_frames(self):
        def ship(index, owner='player', connection='space'):
            return (f'<component class="ship_s" owner="{owner}" connection="{connection}" index="{index}">'
                    '<offset><position x="5"/><rotation yaw="1"/></offset></component>')

        def link(name, xml):
            return f'<connections><connection connection="{name}">{xml}</connection></connections>'

        def zone(xml, offset=''):
            return '<component class="zone">' + offset + link('ships', xml) + '</component>'

        def observe_save(checkpoint, *, observe_universe):
            depth = 1

            def start(tag, attrs):
                nonlocal depth
                depth += 1
                observe_universe(tag, depth, attrs, int(attrs['index']) if 'index' in attrs else None)

            def end(_):
                nonlocal depth
                depth -= 1

            parser = ParserCreate()
            parser.StartElementHandler, parser.EndElementHandler = start, end
            parser.Parse('<universe><component class="sector" macro="sector_a">'
                         + link('ships', ship(1) + ship(5, 'argon') + ship(6, connection='dock'))
                         + link('zones', zone(ship(2), '<offset><position y="3"/></offset>')
                                + zone(ship(3), '<offset><rotation yaw="1"/></offset>')
                                + zone(zone(ship(4)))) + '</component></universe>', True)

        with patch.object(subject, 'verify_join_snapshot', side_effect=observe_save):
            self.assertEqual(subject._saved_positions(None, range(1, 7)),
                             {1: ('sector_a', (5, 0, 0)), 2: ('sector_a', (5, 3, 0))})

    def test_proven_mismatch_and_incomplete_observations(self):
        cp = SimpleNamespace(checkpoint_id='confirmed', sha256='digest', marker='marker')
        store = SimpleNamespace(latest_marked_confirmed=lambda: cp, latest=lambda: cp)

        def observed(index, *, x=5, window=3):
            return dict(ship_index=index, last_accepted_position=dict(x=x, y=0, z=0,
                                                                      sector_macro='sector_a', window=window))

        rows = [observed(1), observed(2, x=25), observed(3, window=1),
                observed(4), observed(4), {'ship_index': 5}]
        result = dict(success=True, final_world_state='paused', owned_processes_remaining=[],
                      final_checkpoint_id=cp.checkpoint_id, final_checkpoint_sha256=cp.sha256,
                      company_motion_participants=dict(window=4, running=False, active=[],
                                                       recently_closed=rows, older_grants_omitted=0))
        with patch.object(subject, 'verify_saved_marker') as marker:
            with patch.object(subject, '_saved_positions', return_value={i: ('sector_a', (5, 0, 0))
                                                                        for i in range(1, 6)}):
                report = subject.compare(result, store)
                self.assertEqual(report['status'], 'mismatch')
                self.assertEqual([row['status'] for row in report['pilots']],
                                 ['match', 'mismatch', 'unknown', 'unknown', 'unknown', 'unknown'])
                rows[:] = [observed(1)]
                self.assertEqual(subject.compare(result, store)['status'], 'match')
                result['company_motion_participants'].pop('window')
                self.assertEqual(subject.compare(result, store)['status'], 'unknown')
                result['final_checkpoint_sha256'] = 'wrong'
                self.assertIn('CONFIRMED', subject.compare(result, store)['reason'])
            self.assertEqual(marker.call_count, 3)
