"""Offline structural checks for the isolated NPC shield MD template."""
from pathlib import Path
import unittest
import xml.etree.ElementTree as ET


MD = Path(__file__).resolve().parents[1] / 'src/authority/md/npc_shield_sync.xml'


class NpcShieldMdTests(unittest.TestCase):
    def setUp(self):
        source = MD.read_text(encoding='utf-8')
        self.assertEqual(source.count('__NPC_SHIELD_LEASE__'), 1)
        self.root = ET.fromstring(source.replace('__NPC_SHIELD_LEASE__', 'a' * 32))
        self.command = self.root.find('.//cue[@name="Command"]')
        self.gate = self.command.find('actions/do_if')
        self.prepare, self.apply = self.gate.findall('do_elseif')

    def test_leased_commands_and_correlated_result(self):
        self.assertEqual(self.root.get('name'), 'X4AuthorityNpcShieldSync')
        self.assertEqual(self.command.find('conditions/event_ui_triggered').get('screen'),
                         "'X4AuthorityNpcShieldSync'")
        self.assertIn("$args.$lease == '" + 'a' * 32 + "'", self.gate.get('value'))
        clear = self.gate.find('do_if')
        self.assertIn("event.param2 == 'Clear' and $args.$request ge State.$last_request", clear.get('value'))
        self.assertIn("event.param2 == 'Prepare' and $args.$request gt State.$last_request", self.prepare.get('value'))
        for branch in (clear, self.prepare):
            self.assertEqual(branch.find('remove_value').get('name'), 'State.$proposal')
        statuses = [node.get('exact') for node in self.gate.iter('set_value') if node.get('name') == '$status']
        self.assertEqual(statuses, ["''", "'prepare_rejected'", "'prepared'", "'apply_rejected'", "'applied'"])
        self.assertEqual(self.gate.find('do_if/raise_lua_event').attrib, {
            'name': "'X4AuthorityNpcShieldSync.Result'",
            'param': "'%s|%s|%s'.[$args.$lease,($args.$request)i,$status]",
        })

    def test_both_stages_resolve_the_same_pinned_radar_contact(self):
        for branch in (self.prepare.find('do_if'), self.apply):
            self.assertEqual(branch.find('include_actions').get('ref'), 'ResolveNpc')
            self.assertIn('$matched', branch.find('do_if').get('value'))
        resolve = self.root.find('.//library[@name="ResolveNpc"]/actions')
        self.assertEqual(resolve.find('set_value').attrib, {'name': '$matched', 'exact': 'false'})
        guards = ' '.join(node.get('value') or node.get('exact', '') for node in resolve.iter())
        for guard in (
            'not md.X4AuthorityShipRegistry.State.$faulted', '$proposal.$epoch == md.X4AuthorityShipRegistry.State.$epoch',
            '$proposal.$index == 943', 'State.$ships.{$pilot_index}', 'State.$byship.{$own} == $pilot_index',
            "$own.idcode == '__NPC_SHIELD_CODE__'",
            '$own.owner == faction.player', '$own.trueowner == faction.player', '$own == player.controlled',
            '$own == player.occupiedship', '$own == player.container', '$own == player.ship',
            'State.$ships.{943}', 'State.$byship.{$ship} == 943', "$ship.idcode == 'MFQ-419'",
            "'%s'.[$ship] == $proposal.$actor", '$ship.isoperational', '$ship != $own',
            '$ship.owner != null', '$ship.owner != faction.player', '$ship.trueowner != faction.player',
            '$ship.pilot.isclass.npc', '$ship.pilot.assignedcontrolled == $ship',
            'not $ship.dock.exists', 'not $ship.isinternallystored', '$ship.sector == player.sector',
            '$ship.sector.macro.id == $proposal.$sector', '$ship.attention ge attention.visible',
            '$ship.isphysicsready', '$own.currentradarrange gt 0m', '$ship.distanceto.{$own} le $own.currentradarrange',
            '$ship.hull gt 0', '$ship.hull == $proposal.$hull', '$ship.maxhull == $proposal.$maxhull',
            '$ship.shield gt 0', '$ship.maxshield == $proposal.$maxshield',
        ):
            self.assertIn(guard, guards)

    def test_only_a_fresh_consumed_proposal_can_set_shield_percentage(self):
        validation = self.prepare.find('do_if').get('value')
        for guard in ('$args.$validity gt 0', '$args.$validity le 0.25', '$args.$shield gt 0',
                      '$args.$shield le @$args.$maxshield', '$args.$hull gt 0', '$args.$hull le @$args.$maxhull'):
            self.assertIn(guard, validation)
        self.assertIn("event.param2 == 'Apply' and State.$proposal?", self.apply.get('value'))
        for field in ('request', 'generation', 'window', 'sequence'):
            self.assertIn(f'$args.${field} == State.$proposal.${field}', self.apply.get('value'))
        self.assertEqual(self.apply[0].attrib, {'name': '$proposal', 'exact': 'State.$proposal'})
        self.assertEqual(self.apply[1].tag, 'remove_value')
        self.assertEqual(self.apply[1].get('name'), 'State.$proposal')
        fresh = self.apply.find('do_if')
        for guard in ('$args.$validity gt 0', '$args.$validity le $proposal.$validity',
                      'player.age ge State.$prepared', 'player.age lt State.$prepared + $args.$validity * 1s'):
            self.assertIn(guard, fresh.get('value'))
        changed = fresh.find('do_if')
        self.assertIn('$ship.shield != $proposal.$shield', changed.get('value'))
        setter = changed.find('set_object_shield')
        self.assertEqual([node for node in self.root.iter() if node.tag.startswith('set_object_')], [setter])
        self.assertEqual(setter.attrib, {'object': '$ship', 'exact': '100.0 * $proposal.$shield / $proposal.$maxshield'})
