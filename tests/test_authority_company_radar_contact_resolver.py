"""Static Mission Director contract for the private local contact resolver."""
from pathlib import Path
import unittest
import xml.etree.ElementTree as ET


MD = Path(__file__).resolve().parents[1] / 'tools/dev/authority_company_radar_contact_resolver.xml'
REGISTRY = 'md.X4AuthorityShipRegistry.State.'
SCREEN = 'X4AuthorityCompanyRadarContactResolver'


class CompanyRadarContactResolverTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = ET.parse(MD).getroot()
        cls.envelope = cls.doc.find('./cues/cue/actions/do_if')
        cls.registry = cls.doc.find("./cues/library[@name='CheckContact']/actions/do_if")
        cls.eligibility = cls.registry.find('./do_if')
        cls.range_gate = cls.eligibility.find('./do_if')

    def test_single_local_read_event_cannot_mutate_world_or_saved_registry(self):
        self.assertEqual(self.doc.get('name'), SCREEN)
        cue, = self.doc.findall('./cues/cue')
        self.assertEqual(cue.attrib, {'name': 'Read', 'instantiate': 'true'})
        trigger, = cue.findall('./conditions/event_ui_triggered')
        self.assertEqual(trigger.attrib, {'screen': f"'{SCREEN}'", 'control': "'Read'"})
        self.assertEqual({node.tag for node in self.doc.iter()}, {
            'mdscript', 'cues', 'cue', 'conditions', 'event_ui_triggered', 'actions',
            'set_value', 'do_if', 'create_position', 'raise_lua_event', 'library', 'include_actions',
        })
        for setter in self.doc.iter('set_value'):
            name = setter.get('name')
            self.assertTrue(name.startswith('$'))
            self.assertNotIn('.', name)
        reply, = self.doc.iter('raise_lua_event')
        self.assertEqual(reply.attrib, {'name': f"'{SCREEN}.Result'", 'param': '$receipt'})
        self.assertEqual(self.envelope[0].get('exact'), "'%s|UNAVAILABLE'.[$request.$request_id]")
        self.assertEqual(self.envelope[1].attrib, {'name': '$verifying', 'exact': 'false'})
        self.assertEqual(self.envelope[2].attrib, {'ref': 'CheckContact'})
        candidate = self.envelope.find("do_if[@value='$eligible']")
        self.assertEqual(candidate[0].get('exact'), "'%s|CANDIDATE'.[$request.$request_id]")
        self.assertEqual(candidate[1].attrib, {'ref': 'AppendContact'})

    def test_checkpoint_and_live_registry_bind_both_seats(self):
        registry_guard = self.registry.get('value')
        for check in (
            'not ' + REGISTRY + '$faulted',
            '$request.$epoch == ' + REGISTRY + '$epoch',
            '$request.$count le ' + REGISTRY + '$last',
            '$request.$own le $request.$count', '$request.$own == ($request.$own)i',
            '$request.$target le $request.$count', '$request.$target == ($request.$target)i',
            '$request.$target != $request.$own', 'not $request.$source? or typeof $request.$source == datatype.string',
        ):
            self.assertIn(check, registry_guard)
        for actor, index in (('seat', 'own'), ('ship', 'target')):
            self.assertEqual(self.registry.find(f"set_value[@name='${actor}']").get('exact'),
                             f'@{REGISTRY}$ships.{{$request.${index}}}')
            self.assertIn(f'@{REGISTRY}$byship.{{${actor}}} == $request.${index}', self.eligibility.get('value'))

    def test_native_ship_must_be_outside_local_radar_or_in_another_sector(self):
        guard = self.eligibility.get('value')
        for check in (
            '$seat == player.controlled', '$seat == player.occupiedship',
            '$seat == player.container', '$seat.pilot == player.entity',
            '$seat.sector == $destination', '$destination.macro.id == $request.$destination',
            '$seat.isphysicsready', '$seat.currentradarrange gt 0m',
            '$ship.owner == faction.player', '$ship.trueowner == faction.player', '$ship.isoperational',
            '$ship.idcode == $request.$target_code', '$ship != player.controlled', '$ship != player.ship',
            '$ship != player.occupiedship', '$ship != player.container', 'not @player.entity.hascontext.{$ship}',
            '(not $request.$source? or $ship.sector.macro.id == $request.$source)',
            '($ship.sector != $destination or $ship.distanceto.{$seat} gt $seat.currentradarrange)',
            'not @$ship.zone.islocalhighway', 'not @$ship.zone.issuperhighway',
            'not @$ship.dock.exists', 'not @$ship.assigneddock.exists', 'not @$ship.parkedat.exists',
            'not $ship.isinternallystored', 'not @$ship.pilot.exists',
            'not @$ship.assignedpilot.exists', 'not @$ship.assignedaipilot.exists',
            'not @$ship.commander.exists', 'not @$ship.order.exists',
            'not $ship.orders.count', 'not $ship.tradeorders.count',
        ):
            self.assertIn(check, guard)
        self.assertEqual(self.registry.find("set_value[@name='$destination']").get('exact'), '@player.sector')

    def test_candidate_uses_live_radar_and_reads_each_ship_in_its_own_sector(self):
        self.assertEqual(self.eligibility.find("set_value[@name='$radar']").get('exact'), '$seat.currentradarrange / 1m')
        self.assertEqual(self.eligibility.find('./create_position').attrib, {
            'name': '$observer_pose', 'space': '$destination', 'object': '$seat',
        })
        for axis in 'xyz':
            self.assertEqual(self.eligibility.find(f"set_value[@name='$d{axis}']").get('exact'),
                             f'$request.${axis} - $observer_pose.{axis} / 1m')
        self.assertEqual(self.range_gate.get('value'), '$dx * $dx + $dy * $dy + $dz * $dz le $radar * $radar')
        self.assertEqual(self.range_gate.find("set_value[@name='$source']").get('exact'),
                         'if @$transit then $ship.zone else $ship.sector')
        self.assertIsNone(self.range_gate.find('./create_position'))
        self.assertIsNone(self.envelope.find("set_value[@name='$transit']"))
        self.assertIn('$ship.sector == null', self.eligibility.get('value'))
        self.assertIn('$ship.zone == $transit.$zone', self.eligibility.get('value'))
        self.assertEqual(self.range_gate.find("do_if[@value='not @$transit']/create_position").attrib, {
            'name': '$target_pose', 'space': '$source', 'object': '$ship',
        })
        self.assertIsNotNone(self.range_gate.find("set_value[@name='$eligible'][@exact='true']"))
        receipt = self.doc.find("./cues/library[@name='AppendContact']/actions/set_value").get('exact')
        format_string, arguments = receipt.split('.[', 1)
        self.assertEqual(format_string.count('%s'), len(arguments.split(',')))
        self.assertEqual(format_string.count('%s'), 18)
        self.assertIn('$ship,$ship.idcode,$source,$source.macro.id', arguments)
        self.assertIn('player.age / 1s', arguments)
