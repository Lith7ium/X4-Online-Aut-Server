"""Static contracts for the opt-in generated Mission Director action."""
from pathlib import Path
import unittest
from xml.etree import ElementTree as ET

from authority.company_radar_contact_scene import render_radar_contact_action

ROOT = Path(__file__).resolve().parents[1]
SCREEN = 'X4AuthorityCompanyRadarContactAction'
LEASE = 'a1b2' * 8
RESOLVER = ROOT / 'tools/dev/authority_company_radar_contact_resolver.xml'


class RadarContactSceneTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = render_radar_contact_action(LEASE)
        cls.scene = ET.fromstring(cls.raw)
        cls.cues = cls.scene.find('cues')
        cls.libraries = {node.get('name'): node.find('actions') for node in cls.cues.findall('library')}

    def test_lease_is_injected_once_and_gates_every_control(self):
        self.assertEqual(self.scene.get('name'), SCREEN)
        self.assertEqual(self.raw.count(LEASE.encode()), 1)
        self.assertNotIn(b'__RADAR_CONTACT_ACTION_LEASE__', self.raw)
        for invalid in ('', LEASE.upper(), 'a' * 31, 'x' * 32, '\'' + 'a' * 31, None):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                render_radar_contact_action(invalid)
        controls = self.cues.findall('cue/conditions/event_ui_triggered')
        self.assertEqual([node.attrib for node in controls], [
            {'screen': f"'{SCREEN}'", 'control': f"'{phase}'"}
            for phase in ('Read', 'Dispatch', 'Verify')
        ])
        for name in ('Read', 'Dispatch', 'Verify'):
            self.assertEqual(self.cues.find(f"cue[@name='{name}']/actions/include_actions").get('ref'), 'Handle')
        envelope = self.libraries['Handle'].find('do_if').get('value')
        self.assertIn(f"@$request.$lease == '{LEASE}'", envelope)
        self.assertIn('not State.$lease? or $request.$lease == State.$lease', envelope)
        self.assertEqual(self.libraries['Prepare'].find(".//set_value[@name='State.$lease']").get('exact'),
                         '$request.$lease')

    def test_shared_eligibility_and_readback_use_the_read_only_resolver(self):
        resolver = ET.parse(RESOLVER).getroot()
        for name in ('CheckContact', 'AppendContact'):
            baseline = resolver.find(f"./cues/library[@name='{name}']")
            installed = self.cues.find(f"library[@name='{name}']")
            self.assertEqual([(n.tag, n.attrib) for n in baseline.iter()], [(n.tag, n.attrib) for n in installed.iter()])
        guard = self.libraries['CheckContact'].find('do_if/do_if').get('value')
        for term in (
            '$ship.sector == $destination and $ship.distanceto.{$seat} le $seat.currentradarrange',
            '$ship.sector != $destination or $ship.distanceto.{$seat} gt $seat.currentradarrange',
            'not @$ship.pilot.exists', 'not @$ship.assignedpilot.exists', 'not @$ship.assignedaipilot.exists',
            'not @$ship.commander.exists', '$seat.pilot == player.entity',
        ):
            self.assertIn(term, guard)
        for include in self.scene.iter('include_actions'):
            self.assertIn(include.get('ref'), self.libraries)

    def test_correlated_request_pins_grant_coordinates_and_actor_refs(self):
        handlers = self.libraries['Handle'].find('do_if')
        binding = next(node.get('value') for node in handlers.findall('do_elseif')
                       if '$offer.$id ==' in node.get('value'))
        for field in ('id', 'epoch', 'generation', 'visit', 'own', 'target', 'code', 'requested_source', 'frame', *'xyz'):
            self.assertIn(f'$offer.${field} ==', binding)
        self.assertEqual(handlers.find("set_value[@name='$verifying']").get('exact'), "$operation == 'Verify'")
        bound = self.libraries['CheckBoundContact'].find("set_value[@name='$eligible']").get('exact')
        for field in ('seat', 'ship', 'destination', 'radar'):
            self.assertIn(f'${field} == $offer.${field}', bound)
        self.assertEqual(self.libraries['CheckBoundContact'].find('include_actions').get('ref'), 'CheckContact')
        self.assertEqual(handlers.find("set_value[@name='$receipt']").get('exact').split('.[', 1)[0].count('%s'), 5)
        self.assertEqual(handlers.find('raise_lua_event').get('name'), f"'{SCREEN}.Result'")

    def test_read_monotonic_and_visit_reservation_survives_the_offer(self):
        prepare = self.libraries['Prepare']
        accepted = prepare.find("do_if[@value='$request.$request_id gt State.$last_id']")
        self.assertEqual(accepted[0].get('name'), 'State.$last_id')
        self.assertIn('State.$reserved_visits.count lt 128', accepted[1].get('value'))
        eligibility = accepted[1].find("do_if[@value='$eligible']")
        entries = eligibility.find("do_for_each[@in='State.$reserved_visits']")
        duplicate = entries.find('do_if')
        self.assertIn('$request.$sector_revision le $visit.$revision', duplicate.get('value'))
        reservation = eligibility.find("do_if")
        self.assertEqual(reservation[1].tag, 'append_to_list')
        self.assertEqual(reservation[1].get('name'), 'State.$reserved_visits')
        confirmed = reservation.find('do_if')
        for field in ('epoch', 'own', 'target', 'generation'):
            self.assertIn(f'$visit.${field} == $request.${field}', duplicate.get('value'))
            self.assertIn(f'@$stored.${field} == $request.${field}', confirmed.get('value'))
        self.assertIn('State.$reserved_visits.count == $next_slot', confirmed.get('value'))
        self.assertIn('@$stored.$revision == $request.$sector_revision', confirmed.get('value'))
        self.assertIn('$expires=player.age + 1s', confirmed.find("set_value[@name='State.$offer']").get('exact'))
        self.assertFalse(any(node.get('name', '').startswith('State.$reserved_visits')
                             for node in self.scene.iter('remove_value')))

    def test_one_warp_is_consumed_and_only_separate_later_read_can_verify(self):
        warp, = self.scene.iter('warp')
        move = self.libraries['MoveOnce']
        duplicate = move.find("do_if[@value='$offer.$used?']")
        self.assertEqual(duplicate[0].get('exact'), "'DUPLICATE'")
        first = move.find('do_else')
        self.assertEqual(first[0].attrib, {'name': 'State.$offer.$used', 'exact': 'true'})
        valid_age = first.find('do_if')
        self.assertIn('player.age gt $offer.$opened and player.age le $offer.$expires', valid_age.get('value'))
        self.assertIn('$source == $offer.$source and $ship.parent == $offer.$old_parent', valid_age.find('do_if').get('value'))
        source = valid_age.find('do_if')
        self.assertIn('le 1', source.find("do_else/set_value[@name='$source_confirmed']").get('exact'))
        dispatch = source.find("do_if[@value='$source_confirmed']")
        self.assertEqual(dispatch[0].get('name'), 'State.$offer.$dispatch_age')
        self.assertEqual(dispatch[1].get('exact'), 'player.age + 5s')
        self.assertIs(dispatch[2], warp)
        self.assertEqual(warp.attrib, {'object': '$ship', 'sector': '$destination'})
        self.assertEqual(warp.find('position').attrib, {axis: f'$offer.${axis} * 1m' for axis in 'xyz'})
        verification = self.libraries['ReadBack'].find('do_if')
        self.assertIn('player.age gt $offer.$dispatch_age', verification.get('value'))
        self.assertEqual(verification[0].get('ref'), 'CheckBoundContact')
        self.assertIn('$at_destination', verification.find('do_if/do_if').get('value'))
        self.assertIn('le 9', self.libraries['CheckDestination'].find("set_value[@name='$at_destination']").get('exact'))
        self.assertFalse(list(self.scene.iter('create_ship')))

    def test_only_a_retired_transit_can_brake_once_at_the_confirmed_exit(self):
        transit = self.libraries['ResolveTransit']
        self.assertIn('State.$transits.{$candidate}', transit.find("set_value[@name='$retired']").get('exact'))
        guard = transit.find('do_if').get('value')
        for field in ('index', 'seat', 'slot', 'lease', 'epoch', 'generation', 'zone'):
            self.assertIn(f'$retired.${field} ==', guard)
        self.assertIn('$request.$visit_start gt $request.$retired_sequence', guard)
        self.assertIn('$request.$sequence ge $request.$visit_start', guard)
        hooks = self.libraries['MoveOnce'].find("do_else/do_if/do_if/do_if[@value='$transit']")
        self.assertEqual(hooks.find('add_to_group').get('object'), '$ship')
        self.assertIn('State.$transits.{$ship}', hooks.find('remove_value').get('name'))
        brake = self.cues.find("cue[@name='State']/cues/cue[@name='BrakeOnExit']")
        self.assertEqual(brake.find('conditions/event_object_changed_zone').get('group'), 'State.$exiting')
        event = brake.find('actions/do_if')
        for check in ('not @$offer.$braked', 'event.object == $offer.$ship', 'event.param2 == $offer.$source',
                      '@event.param2.issuperhighway', 'player.age le $offer.$expires'):
            self.assertIn(check, event.get('value'))
        self.assertEqual(event.find('include_actions').get('ref'), 'CheckBoundContact')
        arrival = event.find("do_if[@value='$eligible']/do_if[@value='$at_destination']")
        write, = self.scene.iter('set_object_velocity')
        self.assertEqual(arrival[0].get('name'), 'State.$offer.$braked')
        self.assertIs(arrival[1], write)
        self.assertEqual(write.attrib, {'object': '$ship', 'constantvel': 'false'})
        self.assertEqual(write.find('linear').attrib, dict.fromkeys('xyz', '0'))
        verify = self.libraries['ReadBack'].find('do_if/do_if/do_if').get('value')
        self.assertIn('player.age gt $offer.$braked', verify)
        self.assertIn('$ship.isphysicsready', verify)
        for axis in 'xyz':
            self.assertIn(f'$ship.velocity.{axis} == 0m', verify)
