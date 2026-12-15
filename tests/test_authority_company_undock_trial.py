"""Offline source/overlay checks for the isolated authority undock developer trial."""
import tempfile
import time
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

import authority_company_undock_trial as trial


class CompanyUndockTrialTests(unittest.TestCase):
    def test_one_stock_order_behind_identity_berth_idle_and_replay_guards(self):
        tree = ET.parse(trial.ROOT / 'tools/dev' / trial.CUE)
        order, = tree.iter('create_order')
        self.assertEqual(order.attrib, dict(name='$Order', id="'Undock'", object='$Ship', immediate='true'))
        ordered = list(tree.iter())
        for refusal in ("'berth_mismatch'", "'identity_mismatch'", "'duplicate_or_attempted'"):
            branch = tree.find(f".//set_value[@exact=\"{refusal}\"]/..")
            self.assertLess(ordered.index(branch), ordered.index(order))
        prechecked = next(branch for branch in tree.iter('do_elseif') if '$Input.$checked_ship?' in branch.get('value'))
        for actor in ('ship', 'captain', 'station', 'bay'):
            self.assertIn(f'$Input.$checked_{actor}', prechecked.get('value'))
        self.assertEqual(prechecked.find('set_value').get('exact'), "'identity_mismatch'")
        self.assertLess(ordered.index(prechecked), ordered.index(order))
        guard = next(branch for branch in tree.iter('do_elseif') if '$Ship.tradeorders.count' in branch.get('value'))
        self.assertIn('$Ship.orders.count', guard.get('value'))
        self.assertLess(ordered.index(guard), ordered.index(order))
        latch, = (action for action in tree.iter('set_value')
                   if action.get('name') == 'State.$AttemptedNonce')
        self.assertEqual(latch.get('exact'), '$Nonce')
        self.assertLess(ordered.index(latch), ordered.index(order))
        for bypass in ('undock', 'cancel_order', 'spawn_docked', 'teleport_player', 'remove_docking_request'):
            self.assertEqual(list(tree.iter(bypass)), [])

    def test_only_a_witnessed_request_can_admit_a_different_departure(self):
        tree = ET.parse(trial.ROOT / 'tools/dev' / trial.CUE)
        refused = tree.find(".//set_value[@exact=\"'duplicate_or_attempted'\"]/..")
        for condition in ("State.$AttemptedNonce != ''", "not $HasRequestID",
                          "@State.$CompletedNonce != State.$AttemptedNonce",
                          "not State.$CompletedIDs?", "State.$CompletedIDs.indexof.{$RequestID} gt 0"):
            self.assertIn(condition, refused.get('value'))
        success = tree.find(".//cue[@name='Readback']/actions/do_if")
        finish = success.find("do_elseif[@value='State.$AttemptedNonce == $Nonce']")
        append = finish.find("append_to_list[@name='State.$CompletedIDs']")
        self.assertEqual(append.get('exact'), '$RequestID')
        recorded = finish.find("do_if[@value='@State.$CompletedIDs.indexof.{$RequestID} gt 0']")
        self.assertLess(list(finish).index(append), list(finish).index(recorded))
        release, = tree.findall(".//set_value[@name='State.$CompletedNonce']")
        self.assertIn(release, list(recorded))
        self.assertEqual(release.get('exact'), '$Nonce')
        self.assertEqual(recorded.find("set_value[@name='$Status']").get('exact'), "'undocked'")

    def test_success_requires_stock_event_and_later_physical_release(self):
        tree = ET.parse(trial.ROOT / 'tools/dev' / trial.CUE)
        event = tree.find(".//cue[@name='Undocked']/conditions/check_value").get('value')
        for guard in ('event.object == $Ship', 'event.param == $Station', 'event.param3 == $Bay'):
            self.assertIn(guard, event)
        receipt = tree.find(".//cue[@name='Readback']/actions/do_if")
        for guard in ('$Witness', '$SameIdentity', '$SameBerth', 'not @$Order.exists',
                      'not @$Ship.dock.exists', 'not @$Ship.assigneddock.exists',
                      '$Ship.parent.isclass.zone', 'not $Ship.orders.count'):
            self.assertIn(guard, receipt.get('value'))
        ready = tree.find(".//cue[@name='Readback']/conditions/check_value")
        for guard in ('not @$Ship.parkedat.exists', 'not $Ship.isinternallystored'):
            self.assertIn(guard, ready.get('value'))
            self.assertIn(guard, receipt.get('value'))
        standalone = receipt.find("do_if[@value='not $HasRequestID']/set_value[@name='$Status']")
        self.assertEqual(standalone.get('exact'), "'undocked'")
        successes = [node for node in tree.iter('set_value') if node.get('exact') == "'undocked'"]
        self.assertEqual(len(successes), 2)
        self.assertTrue(all(node in set(receipt.iter()) for node in successes))

    def test_settled_original_berth_may_hold_another_ship(self):
        tree = ET.parse(trial.ROOT / 'tools/dev' / trial.CUE)
        readback = tree.find(".//cue[@name='Readback']")
        for predicate in (readback.find('conditions/check_value'), readback.find('actions/do_if')):
            value = predicate.get('value')
            self.assertIn('@$Bay.assignedship != $Ship', value)
            self.assertIn('@$Bay.docked.indexof.{$Ship} == 0', value)
            self.assertIn('$Bay.dockstate == dockstate.default', value)
            self.assertNotIn('$Bay.assignedship.exists', value)
            self.assertNotIn('$Bay.docked.count', value)

    def test_trace_records_individual_fields_even_if_bay_event_does_not_match(self):
        tree = ET.parse(trial.ROOT / 'tools/dev' / trial.CUE)
        trace = tree.find(".//cue[@name='UndockEventTrace']")
        self.assertEqual(trace.find('conditions/event_object_undocked').attrib, {'object': '$Ship'})
        self.assertNotIn('param3', trace.find('conditions/check_value').get('value'))
        event = trace.find('actions/debug_text').get('text')
        for field in ('event.param3', 'expected_bay', 'matches'):
            self.assertIn(field, event)
        values = ' '.join(row.get('text') for row in tree.findall(".//library[@name='TraceDetachment']/actions/debug_text"))
        for field in ('$Ship.dock', '$Ship.assigneddock', '$Ship.parkedat', '$Ship.isinternallystored',
                      '$Bay.docked.indexof.{$Ship}', '$Bay.assignedship', '$Ship.order.id',
                      '$Ship.order.state', '$Order.exists'):
            self.assertIn(field, values)

    def test_private_overlay_stages_and_rejects_reinstallation(self):
        with tempfile.TemporaryDirectory() as temporary:
            case = Path(temporary)
            extension = case / 'extensions/x4_lan_lab'
            (extension / 'ui').mkdir(parents=True)
            (extension / 'md').mkdir()
            bridge = extension / 'ui/authority_world_bridge_probe.lua'
            bridge.write_text(' local ok,reason=bridge:update();assert(ok,reason)\n')
            manifest = extension / 'ui.xml'
            manifest.write_text('    <file name="ui/authority_world_bridge_probe.lua" />\n')
            cue, lua, _, _ = trial.install(case, 'inspect', 'e' * 32, 'a' * 32)
            self.assertEqual(cue.name, trial.CUE)
            self.assertIn('company_undock_trial_tick', bridge.read_text())
            self.assertIn('507326418098681806', lua.read_text())
            self.assertLess(manifest.read_text().index(trial.DRIVER),
                            manifest.read_text().index(bridge.name))
            with self.assertRaises(FileExistsError):
                trial.install(case, 'inspect', 'e' * 32, 'a' * 32)

    def test_final_log_rejects_dispatch_without_readback(self):
        statuses = ('busy', 'berth_mismatch', 'idle', 'awaiting', 'undocked',
                    'duplicate_or_attempted', 'duplicate_or_attempted')
        with tempfile.TemporaryDirectory() as temporary:
            log = Path(temporary) / 'log'
            for rows in (statuses, tuple(status for status in statuses if status != 'undocked')):
                log.write_text(''.join(f'{trial.PREFIX}nonce|id|{status}\n' for status in rows)
                               + f'{trial.PREFIX}nonce|DONE\n')
                deadline = time.monotonic() + 1
                if rows == statuses:
                    self.assertTrue(trial.await_result(log, 'nonce', deadline, lambda: None)['undock_observed'])
                else:
                    with self.assertRaisesRegex(ValueError, 'Unexpected undock'):
                        trial.await_result(log, 'nonce', deadline, lambda: None)
