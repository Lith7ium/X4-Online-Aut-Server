"""Structural contracts for the two X4 map cues. No game or MD interpreter."""
from pathlib import Path
import unittest
import xml.etree.ElementTree as ET


MD = Path(__file__).resolve().parents[1] / 'src/authority/md'
READ_ACTIONS = {
    'mdscript', 'cues', 'cue', 'conditions', 'event_ui_triggered', 'actions', 'library', 'include_actions',
    'do_if', 'do_else', 'do_elseif', 'do_for_each', 'do_while', 'set_value', 'find_sector', 'find_station',
    'raise_lua_event',
}


def conditions(root, node):
    """Look at guards enclosing this action, never those on a sibling branch."""
    parents = {child: parent for parent in root.iter() for child in parent}
    values = []
    while node in parents:
        node = parents[node]
        if node.tag in ('do_if', 'do_elseif'):
            values.append(node.get('value'))
    return ' '.join(' '.join(values).split())


class CompanyMapTests(unittest.TestCase):
    def cue(self, role, action):
        screen = 'X4AuthorityCompanyMap' + role
        script = ET.parse(MD / f'company_map_{role.lower()}.xml').getroot()
        self.assertEqual(script.get('name'), screen)
        allowed = READ_ACTIONS if role == 'Reader' else READ_ACTIONS | {'set_known'}
        self.assertFalse({node.tag for node in script.iter()} - allowed)
        self.assertTrue(all(node.get('name').startswith('$') for node in script.iter('set_value')))
        cue, = script.findall('./cues/cue')
        self.assertEqual(cue.get('namespace'), 'this')
        event, = cue.findall('./conditions/event_ui_triggered')
        self.assertEqual(event.attrib, dict(screen=repr(screen), control=repr(action)))
        reply, = script.iter('raise_lua_event')
        self.assertEqual(reply.get('name'), repr(screen + '.Result'))
        return script, reply.get('param')

    def test_reader_pages_known_objects_without_persistent_state_or_writes(self):
        script, reply = self.cue('Reader', 'Read')
        self.assertEqual(reply, "'%s|%s|%s|%s|%s'.[$args.$request_id,$args.$epoch,$status,$cursor,$next] + $rows")
        for kind in ('sector', 'station'):
            scan, = script.findall(f".//find_{kind}[@space='player.galaxy']")
            self.assertEqual(scan.get('known'), 'true')
            guards = conditions(script, scan)
            for check in ('State.$epoch == $args.$epoch', 'not md.X4AuthorityShipRegistry.State.$faulted',
                          '$args.$cursor ge 0', '$args.$cursor le 65535', '$args.$cursor == ($args.$cursor)i'):
                self.assertIn(check, guards)
        loop, = script.iter('do_while')
        self.assertEqual(loop.get('value'), '$position lt $total and $position lt $cursor + 8')
        self.assertEqual(loop[0].attrib, dict(name='$position', operation='add', exact='1'))
        self.assertIsNotNone(loop.find("./include_actions[@ref='AppendKnown']"))
        advance = script.find(".//set_value[@name='$next'][@exact='$position']")
        self.assertIn('$position lt $total', conditions(script, advance))

    def test_reader_omits_unknown_or_ambiguous_stations_and_local_component_ids(self):
        script, _ = self.cue('Reader', 'Read')
        sector, station = script.findall("./cues/library//set_value[@name='$rows']")
        for row in (sector, station):
            self.assertIn('$sector.isknown', conditions(script, row))
            self.assertIn('$matches.count == 1 and $matches.{1} == $sector', conditions(script, row))
        self.assertEqual(sector.get('exact'), "$rows + '|%s,-,-'.[$sector.macro.id]")
        self.assertEqual(station.get('exact'), "$rows + '|%s,%s,%s'.[$sector.macro.id,$station.idcode,$station.macro.id]")
        for check in ('$station.isknown', '$station.sector == $sector', '$count == 1', '$local.indexof.{$station} gt 0'):
            self.assertIn(check, conditions(script, station))

    def test_receiver_gates_resolution_on_the_exact_active_company_cockpit(self):
        script, reply = self.cue('Receiver', 'Apply')
        self.assertEqual(reply, "'%s|%s|%s|%s|%s|%s|%s'.[$args.$request_id,$args.$epoch,$status,$own,$args.$sector,$args.$code,$args.$macro]")
        resolve, = script.findall(".//include_actions[@ref='Resolve']")
        guards = conditions(script, resolve)
        for check in ('State.$epoch == $args.$epoch', 'not md.X4AuthorityShipRegistry.State.$faulted',
                      '$own le md.X4AuthorityShipRegistry.State.$last', '$seat.isoperational',
                      '$seat.owner == faction.player', '$seat == player.controlled', '$seat == player.occupiedship',
                      '$seat == player.container', 'State.$byship.{$seat} == $own'):
            self.assertIn(check, guards)
        self.assertEqual(script.find(".//set_value[@name='$seat']").get('exact'),
                         '@md.X4AuthorityShipRegistry.State.$ships.{$own}')

    def test_receiver_resolves_full_identity_before_revealing_even_the_containing_sector(self):
        script, _ = self.cue('Receiver', 'Apply')
        sector, station = script.findall(".//include_actions[@ref='AddKnown']")
        for row in (sector, station):
            self.assertIn('$matches.count == 1', conditions(script, row))
            self.assertIn('$matches.{1}.macro.id == $args.$sector', conditions(script, row))
        self.assertIn("$args.$code == '-' and $args.$macro == '-'", conditions(script, sector))
        scan, = script.iter('find_station')
        self.assertEqual(scan.attrib, dict(name='$local', space='$sector', multiple='true', checkoperational='false'))
        increment, = script.findall(".//set_value[@name='$count'][@operation='add']")
        self.assertIn('$candidate.idcode == $args.$code', conditions(script, increment))
        self.assertNotIn('$candidate.macro', conditions(script, increment))
        for check in ("$args.$code != '-' and $args.$macro != '-'", '$count == 1', '$station.isclass.station',
                      '$station.isoperational', '$station.sector == $sector', '$station.idcode == $args.$code',
                      '$station.macro.id == $args.$macro'):
            self.assertIn(check, conditions(script, station))

    def test_only_local_player_additions_and_success_requires_readback(self):
        script, _ = self.cue('Receiver', 'Apply')
        sector, station = script.iter('set_known')
        self.assertEqual(sector.attrib, dict(object='$sector', known='true'))
        self.assertEqual(station.attrib, dict(object='$station', known='true', updatesnapshot='true'))
        self.assertIn('not $sector.isknown', conditions(script, sector))
        self.assertIn('$sector.isknown and $station and not $station.isknown', conditions(script, station))
        actions = script.find("./cues/library[@name='AddKnown']/actions")
        values = list(actions.iter())
        known, unconfirmed, applied = actions.findall(".//set_value[@name='$status']")
        self.assertEqual([node.get('exact') for node in (known, unconfirmed, applied)],
                         ["'KNOWN'", "'UNCONFIRMED'", "'APPLIED'"])
        for node in (known, applied):
            self.assertIn('$sector.isknown and (not $station or $station.isknown)', conditions(actions, node))
        order = [values.index(node) for node in (known, unconfirmed, sector, station, applied)]
        self.assertEqual(order, sorted(order))
