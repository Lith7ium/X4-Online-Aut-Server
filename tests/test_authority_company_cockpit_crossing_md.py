"""Contract checks for the private stock-MD crossing adapter."""

from pathlib import Path
import unittest
from xml.etree import ElementTree as ET


SOURCE = Path(__file__).resolve().parents[1] / "src/authority/md/company_cockpit_crossing.xml"
TICKET_FIELDS = (
    "nonce", "request", "epoch", "generation", "own", "index", "actor", "code",
    "sector", "frame", "from_zone", "to_zone", "x", "y", "z", "at_sample",
)


class CockpitCrossingMDTests(unittest.TestCase):
    def setUp(self):
        self.template = SOURCE.read_text(encoding="utf-8")
        self.cues = ET.fromstring(self.template).find("cues")

    def library(self, name):
        return self.cues.find(f"library[@name='{name}']/actions")

    def test_only_local_events_can_reach_the_operation(self):
        for op in ("Dispatch", "Verify"):
            cue = self.cues.find(f"cue[@name='{op}']")
            self.assertEqual(len(cue.find("conditions")), 1)
            event = cue.find("conditions/event_ui_triggered")
            self.assertEqual(event.attrib, {
                "screen": "'X4AuthorityCompanyCockpitCrossing'",
                "control": f"'{op}'",
            })
            self.assertEqual(cue.find("actions/set_value").get("exact"), f"'{op}'")
            self.assertEqual(cue.find("actions/include_actions").get("ref"), "Handle")
        self.assertEqual(len(self.cues.find("cue[@name='State']")), 0)
        self.assertEqual(self.template.count("__COCKPIT_CROSSING_NONCE__"), 1)
        handle = self.library("Handle").find("do_if")
        self.assertIn("@$args.$nonce == '__COCKPIT_CROSSING_NONCE__'", handle.get("value"))
        self.assertIn("and $args.$generation", handle.get("value"))

    def test_consumes_ticket_before_the_only_stock_sector_warp(self):
        handle = self.library("Handle").find("do_if/do_if")
        self.assertEqual(handle.get("value"), "$operation == 'Dispatch'")
        admission = handle.find("do_if").get("value")
        for condition in ("not $ticket and $args.$request == 1", "$args.$request == $ticket.$request + 1",
                          "$ticket.$nonce == $args.$nonce", "$ticket.$epoch == @$args.$epoch",
                          "$ticket.$own == @$args.$own", "$ticket.$verified_reads == 2",
                          "not @$ticket.$finished"):
            self.assertIn(condition, admission)
        self.assertEqual(handle.find("do_if/set_value").get("exact"), "'duplicate'")
        self.assertEqual(handle.find("do_else/include_actions").get("ref"), "DispatchOnce")
        dispatch = self.library("DispatchOnce")
        guard = dispatch.find("do_if")
        self.assertIn("$actual_zone == $args.$from_zone", guard.get("value"))
        self.assertEqual(guard.find("set_value[@name='$destination_position']").get("exact"), "null")
        mode, guarded_lookup = guard.findall("do_if")
        self.assertEqual(mode.get("value"), "@$args.$at_sample == 1")
        self.assertEqual(mode.find("include_actions").get("ref"), "TravelDestination")
        close = guard.find("do_else/do_if")
        self.assertEqual(close.get("value"), "$dx^2 + $dy^2 + $dz^2 le 25")
        position, = close
        self.assertEqual(guarded_lookup.get("value"), "$destination_position != null")
        lookup, live_zone = guarded_lookup
        self.assertEqual(position.tag, "create_position")
        self.assertEqual(position.attrib, {
            "name": "$destination_position",
            **{axis: f"$args.${axis} * 1m" for axis in "xyz"},
        })
        self.assertEqual(lookup.tag, "get_zone_at_position")
        self.assertEqual(lookup.attrib, {
            "name": "$destination_zone",
            "value": "$destination_position",
            "sector": "$sector",
            "createifnone": "false",
        })
        self.assertEqual(live_zone.tag, "do_if")
        for condition in ("@$destination_zone.isclass.zone",
                          "$destination_zone.parent == $sector",
                          "'%s'.[$destination_zone] == $args.$to_zone"):
            self.assertIn(condition, live_zone.get("value"))
        reserve, warp, status = live_zone
        self.assertEqual(reserve.get("name"), "State.$ticket")
        self.assertIn("$verified_reads=0", reserve.get("exact"))
        for field in TICKET_FIELDS:
            with self.subTest(field=field):
                self.assertIn(f"${field}=$args.${field}", reserve.get("exact"))
        self.assertEqual(warp.tag, "warp")
        self.assertEqual(warp.attrib, {"object": "$ship", "sector": "$sector"})
        self.assertEqual(warp.find("position").attrib, {"value": lookup.get("value")})
        self.assertEqual(warp.find("rotation").attrib, {"value": "$basis"})
        self.assertEqual(status.get("exact"), "if $args.$at_sample == 1 then 'dispatched_here' else 'dispatched'")
        self.assertEqual(list(self.cues.iter("warp")), [warp])
        self.assertEqual(list(self.cues.iter("set_object_velocity")), [])

    def test_travel_only_uses_the_live_pose_on_a_fresh_bounded_path(self):
        inputs = self.library("TravelDestination").find("do_if")
        self.assertEqual(inputs.find("set_value[@name='$elapsed']").get("exact"),
                         "($age - $args.$game_time * 1s)f")
        self.assertEqual(inputs.find("set_value[@name='$speed_squared']").get("exact"),
                         " + ".join(f"($velocity.{axis})f^2" for axis in "xyz"))
        limits = inputs.find("do_if")
        for condition in ("$elapsed ge 0", "$elapsed le 0.035",
                          "$rate_squared gt 605^2", "$rate_squared le 5000^2",
                          "$speed_squared gt 605^2", "$speed_squared le 5000^2"):
            self.assertIn(condition, limits.get("value"))
        for axis in "xyz":
            error = limits.find(f"set_value[@name='$d{axis}']")
            self.assertEqual(error.get("exact"),
                             f"$args.$origin_{axis} + $args.$rate_{axis} * $elapsed - ($position.{axis})f")
        bounded = limits.find("do_if")
        self.assertEqual(bounded.get("value"), "$dx^2 + $dy^2 + $dz^2 le 25")
        self.assertEqual(bounded.find("set_value").attrib,
                         {"name": "$destination_position", "exact": "$position"})

    def test_verify_matches_ticket_checks_identity_and_only_reads_destination(self):
        verify = self.library("Handle").find("do_if/do_elseif")
        self.assertEqual(verify.find("include_actions").get("ref"), "ReadBack")
        # A late duplicate Verify cannot add a third proof or mark a
        # completed ticket refused while its replacement is pending.
        self.assertIn("$ticket.$verified_reads lt 2", verify.get("value"))
        for field in TICKET_FIELDS:
            with self.subTest(field=field):
                self.assertIn(f"$ticket.${field} == ", verify.get("value"))
        read = self.library("ReadBack")
        self.assertEqual(read.find("include_actions").get("ref"), "SampleEligible")
        live = read.find("do_if")
        for condition in ("$ship == $ticket.$ship_entity", "$sector == $ticket.$sector_entity",
                          "$seat == $ticket.$seat_entity", "$age le $ticket.$dispatch_age + 0.75s"):
            self.assertIn(condition, live.get("value"))
        destination = live.find("do_if")
        self.assertEqual(destination.get("value"), "$actual_zone == $ticket.$to_zone")
        self.assertEqual(destination.find("do_if").get("value"), "$age gt $ticket.$last_read_age")
        count = destination.find("do_if/set_value[@name='State.$ticket.$verified_reads']")
        self.assertEqual(count.get("exact"), "$ticket.$verified_reads + 1")
        self.assertEqual(destination.find("do_if/set_value[@name='$status']").get("exact"), "'read'")
        old = live.find("do_elseif")
        self.assertIn("$actual_zone == $ticket.$from_zone", old.get("value"))
        self.assertIn("$ticket.$last_read_age == $ticket.$dispatch_age", old.get("value"))
        self.assertEqual(old.find("set_value").get("exact"), "'pending'")
        self.assertEqual(read.find("do_if[@value=\"$status == 'refused'\"]/set_value").get("name"),
                         "State.$ticket.$finished")

    def test_payload_is_derived_from_current_native_sample(self):
        live = self.library("SampleEligible").find("do_if/do_if")
        for condition in ("$seat == player.controlled", "$seat.pilot == player.entity",
                          "$ship.distanceto.{$seat} le $seat.currentradarrange",
                          "$ship.attention ge attention.visible", "$ship.isphysicsready",
                          "$ship.parent.parent == $sector", "$sector.parent == $ship.cluster"):
            self.assertIn(condition, live.get("value"))
        sample = self.library("SampleAligned").find("do_if")
        self.assertEqual(sample.get("value"), "$basis_error lt 0.00000001")
        self.assertEqual(sample.find("set_value[@name='$position']").get("exact"),
                         "$ship.relativeposition.{$sector}")
        self.assertEqual(sample.find("set_value[@name='$velocity']").get("exact"),
                         "$ship.velocity")
        self.assertEqual(sample.find("set_value[@name='$basis']").get("exact"),
                         "$ship.relativerotation.{$sector}")
        self.assertEqual(self.library("DispatchOnce").find("include_actions").get("ref"), "SampleEligible")
        self.assertEqual(len(self.cues.findall(".//set_value[@name='$basis']")), 1)
        self.assertEqual(sample.find("set_value[@name='$age']").get("exact"), "player.age")
        handle = self.library("Handle").find("do_if")
        self.assertEqual(handle.find("raise_lua_event").get("name"),
                         "'X4AuthorityCompanyCockpitCrossing.Result'")
        statuses = "$status == 'dispatched' or $status == 'dispatched_here' or $status == 'read'"
        receipt = handle.find(f'do_if[@value="{statuses}"]/set_value')
        fields = receipt.get("exact")
        self.assertIn("$args.$actor,$args.$sector,$args.$frame,$actual_zone,$age / 1s", fields)
        self.assertEqual(fields.count("%s"), 20)
        vectors = ("$position", "$velocity", "$basis.right", "$basis.up", "$basis.forward")
        self.assertEqual([field.strip() for field in fields.rstrip("]").split(",")[-15:]],
                         [f"{vector}.{axis} / 1m" for vector in vectors for axis in "xyz"])


if __name__ == "__main__":
    unittest.main()
