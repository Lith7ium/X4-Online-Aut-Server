"""Offline LuaJIT 2.1 and Python tests for opt-in one-shot (constantvel=false) native
velocity integration into the genuine receiving cockpit.

NOTE: These offline tests use a mocked X4 physics/MD harness in LuaJIT 2.1 to exercise
the real Lua modules (motion_buffer, motion_playback, company_hull_playback,
company_hull_playback_x4, company_cockpit_playback, company_cockpit_velocity,
company_cockpit_observer, company_observer_stream). They are synthetic/mocked checks,
not native X4 evidence.
"""
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

try:
    from lupa import luajit21
except ImportError:  # pragma: no cover
    luajit21 = None

from authority.client_seat_overlay import company_motion_md, company_motion_ui
from authority.company_motion_source import CompanyMotionSource

ROOT = Path(__file__).resolve().parents[1]
MD_PATH = ROOT / 'src/authority/md/company_cockpit_velocity.xml'


class WindowsSpeedTrialTests(unittest.TestCase):
    def test_lock_override_refuses_unrelated_files_and_stale_lock_lookalikes(self):
        from tools.dev import authority_windows_cockpit_velocity_trial as trial

        for contents in (b'{"pid": 42, "note": "ordinary file"}',
                         b'{"pid": 42, "agent": "Neon", "profile": 45857, "started_at": "2000-01-01"}'):
            with self.subTest(contents=contents), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / 'selected.json'
                path.write_bytes(contents)
                with (patch.object(trial, 'LOCKFILE', path), patch.object(trial, '_LOCKFILE_OVERRIDE', str(path)),
                      patch.object(trial, 'pid_alive', return_value=False) as pid_alive,
                      patch.object(trial.cockpit, 'x4_running', return_value=False),
                      self.assertRaisesRegex(SystemExit, 'fresh dedicated test lock')):
                    trial.acquire_lockfile(45857)
                pid_alive.assert_not_called()
                self.assertEqual(path.read_bytes(), contents)

    def test_lock_override_can_create_and_release_fresh_lock(self):
        from tools.dev import authority_windows_cockpit_velocity_trial as trial

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'selected.json'
            with patch.object(trial, 'LOCKFILE', path), patch.object(trial, '_LOCKFILE_OVERRIDE', str(path)):
                trial.acquire_lockfile(45857)
                self.assertTrue(path.is_file())
                trial.release_lockfile()
            self.assertFalse(path.exists())

    @unittest.skipIf(luajit21 is None, 'Lupa LuaJIT 2.1 binding required')
    def test_radar_only_skips_soft_target_writes_and_does_not_accept_hud_mode(self):
        for radar_only in (True, False):
            with self.subTest(radar_only=radar_only):
                lua = luajit21.LuaRuntime(unpack_returned_tuples=True)
                lua.globals()['radar_only'] = radar_only
                lua.globals()['driver'] = str(ROOT / 'tools/dev/authority_windows_cockpit_velocity_x4.lua')
                lua.execute(r"""
                    X4NEON_COCKPIT_VEL = {enabled=true, radar_only=radar_only, recorded_flight=true,
                        copied_world=true, extension_id='test', epoch=('a'):rep(32),
                        nonce='nonce', udp_port=42, udp_lease='lease', udp_generation='generation'}
                    local now, target_calls, finished = 0, 0, {}
                    local mode = radar_only and 'hud' or 'radar'
                    local update, md_reply
                    local yes, no = function() return true end, function() return false end
                    local own = function() return 1 end
                    package.loaded.ffi = {cdef=function() end, C={
                        IsStartmenu=no, IsPlayerValid=yes, IsGamePaused=no, IsHUDActive=yes,
                        IsExternalTargetMode=no, IsExternalViewActive=no, GetPlayerControlledShipID=own,
                        GetPlayerOccupiedShipID=own, GetPlayerContainerID=own,
                        SetSofttarget=function() target_calls=target_calls+1 end,
                        GetSofttarget2=function() return {softtargetID=0} end,
                        GetComponentDetails=function() return {speed=0} end,
                        GetComponentScreenPosition=function() return {onScreen=true} end,
                        GetCurrentGameTime=function() return now end,
                        GetObjectPositionInSector=function() return {x=0,y=0,z=0,yaw=0,pitch=0,roll=0} end,
                    }}
                    package.loadlib = function()
                        return function() return {monotonic=function() return now end, open=function() return {} end} end
                    end
                    X4LAN_RESOLVE_STRING = {parse_hex=tonumber}
                    X4LAN_COMPANY_COCKPIT_OBSERVER = {new_multi_x4=function()
                        return {mode=function() return mode end, readers={cockpit={
                            current=function() return {index=2, mode=mode} end, is_active_pilot=yes,
                        }}}
                    end}
                    X4LAN_COMPANY_COCKPIT_PLAYBACK = {new_multi_x4=function() return {} end}
                    X4LAN_COMPANY_OBSERVER_STREAM = {new=function() return {tick=function() end} end}
                    GetPlayerTarget = function() return nil end
                    SetScript = function(_, callback) update=callback end
                    RegisterEvent = function(_, callback) md_reply=callback; return true end
                    AddUITriggeredEvent = function(_, control, args)
                        assert(control=='Setup')
                        md_reply(nil, args.request_id .. '|Ready|1|OWN-001|sector_a|2|TGT-002|3|0')
                    end
                    DebugError = function(row)
                        assert(not row:find('kind=error',1,true), row)
                        if row:find('kind=resp',1,true) then finished[#finished+1]=row end
                    end
                    local real_loadfile=loadfile
                    loadfile = function(path)
                        if path=='extensions/test/ui/command.lua' then
                            return function() return {op='lock_hud_and_start',seq=1} end
                        end
                        return real_loadfile(path)
                    end
                    dofile(driver)
                    local function tick(at) now=at; update() end
                    tick(0); tick(4); tick(5); tick(5.1); tick(6.1)
                    assert(#finished==0, 'wrong observation mode must not pass')
                    assert(target_calls==(radar_only and 0 or 2), 'unexpected soft-target write count')
                    mode = radar_only and 'radar' or 'hud'
                    tick(6.2)
                    assert(#finished==1 and finished[1]:find('status=ok',1,true))
                    assert(finished[1]:find('obs_mode='..mode,1,true))
                    assert(target_calls==(radar_only and 0 or 2), 'finishing must not change the HUD target')
                """)

    def test_receipt_identity_and_plateau_bound_the_standard_speed_verdict(self):
        from tools.dev import authority_windows_cockpit_velocity_trial as trial

        valid = trial.TrialBridge._parse_kv(
            'slot=cockpit index=2 ship=TGT-002 lease=1 n=2 fwd=400.000 tot=400.000 cmd=0.000,0.000,401.000')
        for label, mode, receipts, stall, reason in (
                ('proof', 'standard', [valid], False, None),
                ('positions only', 'standard', [], False, 'confirmed_native_set_below_cap'),
                ('wrong ship or invalid native lease', 'standard',
                 [dict(valid, ship='BAD-003'), dict(valid, lease='0')], False, 'confirmed_native_set_below_cap'),
                ('SET above standard cap', 'standard', [valid, dict(valid, tot='2700')], False,
                 'standard_set_receipts_within_cap'),
                ('zero readback straddles braking', 'standard', [valid], True, 'native_plateau_speed'),
                ('raised speed requires prior native SET evidence', 'raised', [], False,
                 'confirmed_native_set_below_cap'),
                ('raised proof', 'raised', [valid], False, None),
        ):
            with self.subTest(label=label):
                clock = [0.0]
                sent = []
                source = SimpleNamespace(items=[])

                def advance(seconds):
                    clock[0] += seconds

                def pump():
                    sent.extend(source.items)
                    source.items.clear()

                def read_native(op, *, pump, timeout):
                    pump()
                    if stall and op == 'probe' and 3.4 < clock[0] < 3.7:
                        while clock[0] < 4.0:
                            advance(0.01)
                            pump()
                    speed = '3100' if mode == 'raised' and 3.0 <= clock[0] <= 3.7 else '0'
                    return {'status': 'ok', 'md_actor': '0x202', 'md_sector': 'sector_a',
                            'md_tot_mps': speed, 'md_own_xyz': '0,0,0',
                            'md_xyz': ','.join(str(sent[-1][axis]) for axis in 'xyz')}

                bridge = SimpleNamespace(request=read_native, vel_sets=receipts, vel_stops=[],
                                         vel_cap_stops=[], vel_refusals=[], cockpit_events=[])

                def sample(generation, sequence, position, velocity, yaw, game_time, capture_time):
                    return dict(position, sequence=sequence, real_velocity=velocity)

                with patch.object(trial.time, 'monotonic', side_effect=lambda: clock[0]), \
                        patch.object(trial.time, 'sleep', side_effect=advance):
                    result = trial.run_speed_trial(
                        mode, bridge, pump, source,
                        SimpleNamespace(stats=lambda: {'last_acknowledged_sample': sent[-1]}),
                        SimpleNamespace(observer_stats=dict), sample,
                        {'remote_actor': '0x202', 'remote_code': 'TGT-002', 'remote_sector': 'sector_a'},
                        {'x': 0, 'y': 0, 'z': 1200}, dict.fromkeys('xyz', 0), 0.0, 'a' * 64)
                self.assertEqual(result['passed'], reason is None)
                if reason:
                    self.assertFalse(result['checks'][reason])
                if stall:
                    plateau = result['native_readbacks'][2]
                    self.assertEqual(plateau['issued']['acknowledged_phase'], 'plateau')
                    self.assertEqual(plateau['received']['acknowledged_phase'], 'brake')
                    self.assertFalse(plateau['plateau_evidence'])


class FixtureExecutableTests(unittest.TestCase):
    def test_existing_pin_still_controls_the_default(self):
        import hashlib
        import tempfile

        from lockstep.launcher import game
        from tools.dev import authority_windows_cockpit_velocity_trial as trial

        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            image = b'fixture executable'
            (folder/'X4.exe').write_bytes(image)
            with patch.object(game, 'verify_exe', side_effect=SystemExit('legacy pin')) as verify:
                with self.assertRaisesRegex(SystemExit, 'legacy pin'):
                    trial.verify_fixture_exe(folder, None)
                verify.assert_called_once_with(folder)
            with (patch.object(game, 'EXE_SIZE', len(image)),
                  patch.object(game, 'EXE_SHA256', hashlib.sha256(image).hexdigest()),
                  patch.object(game, 'verify_exe', wraps=game.verify_exe) as verify):
                self.assertEqual(trial.verify_fixture_exe(folder, None), hashlib.sha256(image).hexdigest())
                verify.assert_called_once_with(folder)

    def test_opt_in_pins_both_size_and_hash_without_using_lockstep_gate(self):
        import hashlib
        import tempfile

        from authority import windows_stock_build
        from lockstep.launcher import game
        from tools.dev import authority_windows_cockpit_velocity_trial as trial

        self.assertEqual(trial.STOCK_STEAM_BUILD, '27093066')
        self.assertEqual(windows_stock_build.STOCK_X4_EXE_SIZE, 55_413_280)
        self.assertEqual(windows_stock_build.STOCK_X4_EXE_SHA256,
                         '747d79777ff60cea1b426be565d139acb1483a6e8ae0f2b1b28d9f3b47bda5cd')
        image = b'fixture executable'
        digest = hashlib.sha256(image).hexdigest()
        with (tempfile.TemporaryDirectory() as work, patch.object(game, 'verify_exe') as verify,
              patch.object(windows_stock_build, 'STOCK_X4_EXE_SIZE', len(image)),
              patch.object(windows_stock_build, 'STOCK_X4_EXE_SHA256', digest)):
            folder = Path(work)
            executable = folder/'X4.exe'
            executable.write_bytes(image)
            self.assertEqual(trial.verify_fixture_exe(folder, '27093066'), digest)
            with self.assertRaisesRegex(SystemExit, 'unsupported stock Steam build'):
                trial.verify_fixture_exe(folder, '27093067')
            executable.write_bytes(image + b'!')
            with self.assertRaisesRegex(SystemExit, 'size does not match'):
                trial.verify_fixture_exe(folder, '27093066')
            executable.write_bytes(b'!' + image[1:])
            with self.assertRaisesRegex(SystemExit, 'SHA-256 does not match'):
                trial.verify_fixture_exe(folder, '27093066')
            verify.assert_not_called()


class RecordedFlightTests(unittest.TestCase):
    @staticmethod
    def payload():
        import json

        samples = []
        for sequence, capture_time, position_x, speed_x in ((15, 0, 1000, 0), (17, .5, 1050, 100), (19, 1, 1100, 100),
                                    (20, 1.5, 1150, 100), (22, 2, 1185, 60), (23, 2.5, 1200, 0),
                                    (24, 3, 1200, 0)):
            samples.append(dict(sequence=sequence, version=4, x=position_x, y=145, z=311,
                                source_time=capture_time * 1.05, capture_time=capture_time,
                                real_velocity=dict(x=speed_x, y=0, z=0),
                                attitude=dict(yaw=.8, pitch=.1, roll=-.2)))
        return json.dumps(dict(samples=samples, brake_capture_s=1.6, brake_sequences=[20,22],
                               settled_sequence=23, capture_time_basis='relative seconds',
                               source_time_basis='relative game seconds')).encode()

    def test_translation_keeps_capture_gaps_and_attitude_and_checks_polyline_clearance(self):
        from tools.dev import authority_windows_cockpit_velocity_trial as trial

        samples, brake, settled = trial.load_recorded_flight(self.payload())
        source = trial._QueueSource(trial.EPOCH, 2, 'c' * 32)
        start = dict(x=200, y=0, z=1200)
        own = dict(x=0, y=0, z=0)
        placed, _ = trial.place_recorded_flight(samples, source, 'test_sector', start, own, 40000)
        self.assertEqual((brake, settled), (1.6, 23))
        self.assertEqual([row['sequence'] for row in placed], [15, 17, 19, 20, 22, 23, 24])
        self.assertEqual(placed[0]['x'], start['x'])
        self.assertEqual(placed[-1]['x'] - start['x'], 200)
        for actual, expected in zip(placed, samples):
            for key in ('capture_time', 'source_time', 'orientation', 'real_velocity'):
                self.assertEqual(actual[key], expected[key])
            self.assertNotIn('trail', actual)
        crossing = [dict(samples[0], x=-1000, y=145, z=311), dict(samples[-1], x=1000, y=145, z=311)]
        with self.assertRaisesRegex(ValueError, 'corridor'):
            trial.place_recorded_flight(crossing, source, 'test_sector', dict(x=-1000,y=0,z=0), own, 40000)
        with self.assertRaisesRegex(ValueError, 'corridor'):
            trial.place_recorded_flight(samples, source, 'test_sector', start, own, 1500)

    def test_refuses_bad_brake_marker_and_moving_tail(self):
        import json

        from tools.dev import authority_windows_cockpit_velocity_trial as trial

        report = json.loads(self.payload())
        report['brake_sequences'] = [19,20]
        with self.assertRaisesRegex(ValueError, 'brake bracket'):
            trial.load_recorded_flight(json.dumps(report))
        report['brake_sequences'] = [20,22]
        report['samples'][-1]['real_velocity']['x'] = 1
        with self.assertRaisesRegex(ValueError, 'zero-speed'):
            trial.load_recorded_flight(json.dumps(report))

    def test_native_movement_and_stop_remain_independent_of_source_delivery(self):
        from tools.dev import authority_windows_cockpit_velocity_trial as trial

        recorded = trial.load_recorded_flight(self.payload())
        for failure in (None, 'wrong_pose', 'still_moving', 'wrong_attitude', 'late_brake'):
            with self.subTest(failure=failure):
                source = trial._QueueSource(trial.EPOCH, 2, 'c' * 32)
                now = [50.0]
                batch = []
                acknowledged = {}
                ready = dict(remote_actor='actor', remote_sector='fixture')
                baseline = dict(status='ok', md_actor='actor', md_sector='fixture', md_xyz='200,0,1200',
                                md_own_xyz='0,0,0', radar_range_m='40000')

                def pump():
                    row = source.poll(None)
                    if row is not None:
                        acknowledged.update(row)
                        batch.append(SimpleNamespace(sample=row, accepted_at=now[0]))

                def take_batch():
                    result = list(batch)
                    batch.clear()
                    return result

                def sleep(duration):
                    now[0] += duration

                def request(op, *, pump, timeout):
                    elapsed = now[0] - 50
                    if op == 'finish':
                        return dict(status='ok')
                    samples = recorded[0]
                    before, after = next(((left, right) for left, right in zip(samples, samples[1:])
                                          if left['capture_time'] <= elapsed <= right['capture_time']),
                                         (samples[-1], samples[-1]))
                    interval = after['capture_time'] - before['capture_time']
                    fraction = (elapsed - before['capture_time']) / interval if interval else 0
                    position_x = 200 + before['x'] - 1000 + fraction * (after['x'] - before['x'])
                    observed_speed = before['real_velocity']['x'] + fraction * (
                        after['real_velocity']['x'] - before['real_velocity']['x'])
                    if failure == 'wrong_pose' and elapsed < 3:
                        position_x = 200
                    if failure == 'still_moving' and elapsed >= 3:
                        observed_speed = 12
                    if failure == 'late_brake' and 1.67 <= elapsed <= 2.2:
                        while now[0] - 50 < 2.51:
                            pump()
                            sleep(.002)
                    orientation = '0.8,0.1,-0.2' if failure != 'wrong_attitude' else '0.8,0.1,0.2'
                    position = f'{position_x},0,1200'
                    return dict(status='ok', md_actor='actor', md_sector='fixture',
                                md_xyz=position, ffi_xyz=position, ffi_rot=orientation, md_own_xyz='0,0,0',
                                md_tot_mps=str(observed_speed), is_active_pilot='true', radar_range_m='40000')

                bridge = SimpleNamespace(request=request, vel_sets=[], vel_stops=[],
                                         vel_refusals=[], cockpit_events=[])
                with (patch.object(trial.time, 'monotonic', side_effect=lambda: now[0]),
                      patch.object(trial.time, 'sleep', side_effect=sleep)):
                    result = trial.run_recorded_flight(
                        recorded, bridge, pump, SimpleNamespace(take_application_batch=take_batch), source,
                        SimpleNamespace(stats=lambda: {'last_acknowledged_sample': acknowledged}),
                        SimpleNamespace(observer_stats=dict), ready, baseline, 'example')
                self.assertTrue(result['checks']['source_delivered'])
                self.assertTrue(result['checks']['source_delivery_timing'])
                self.assertEqual([item['sequence'] for item in result['source_delivery']], [15,17,19,20,22,23,24])
                self.assertEqual(result['checks']['native_moving_positions_and_speed'], failure != 'wrong_pose')
                self.assertEqual(result['checks']['native_stop_speed'], failure != 'still_moving')
                self.assertEqual(result['checks']['native_attitude'], failure not in ('wrong_attitude', 'wrong_pose'))
                if failure == 'late_brake':
                    self.assertFalse(result['checks']['native_braking_position_and_speed'])
                self.assertEqual(result['passed'], failure is None)


_VELOCITY_RECEIPT_FIXTURE = r"""
            local root = _ROOT .. '/src/authority/lua/'
            local velocity_mod = dofile(root .. 'company_cockpit_velocity.lua')
            local epoch = ('a'):rep(32)
            local gen1 = ('1'):rep(32)
            local zone_a = '0x194'
            local bind1 = {epoch = epoch, index = 2, actor = '0xca', sector_macro = 'sector_a', code = 'TGT-002', generation = gen1}

            local function anchor_ok()
                return {x = 0, y = 0, z = 1200, yaw = 0, pitch = 0, roll = 0,
                        zone = zone_a, actor = '0xca', sector_macro = 'sector_a'}
            end

            local function set_reply(req, lease, vx, vy, vz, gt)
                return ('%d|set|%d|0xca|sector_a|%s|%.6f|0,0,1200|%.6f,%.6f,%.6f|1,0,0|0,1,0|0,0,1|%.6f,%.6f,%.6f'):format(
                    req, lease, zone_a, gt, vx, vy, vz, vx, vy, vz)
            end

            local function stop_reply(req, lease, gt)
                return ('%d|stopped|%d|0xca|sector_a|%s|%.6f|0,0,1200|0,0,0|1,0,0|0,1,0|0,0,1|0,0,1200|0,0,100'):format(
                    req, lease, zone_a, gt)
            end
"""


class CompanyCockpitVelocityMdContractTests(unittest.TestCase):
    def test_idle_crew_is_bound_to_the_same_slot_and_checked_on_set_and_stop(self):
        root = ET.parse(MD_PATH).getroot()
        guards = [node.get('exact') for node in root.iter('set_value') if node.get('name') == '$crew_ok']
        self.assertEqual(len(guards), 3)
        self.assertIn('not $ship.assignedaipilot.exists', guards[1])
        for check in ("'%s'.[$captain] == $args.$captain", '$ship.pilot == $captain',
                      '$captain.assignedcontrolled == $ship', '$captain.hascontext.{$ship}',
                      'not $captain.isbusy', 'not $ship.orders.count', 'not $ship.tradeorders.count',
                      'not @$ship.tradecomputer.exists', "$ship.defaultorder.id == 'Wait'",
                      "$ship.order.id == 'Wait'", '$ship.order.state != orderstate.critical'):
            self.assertIn(check, guards[2])
        self.assertTrue(any('$active_captain == @$args.$captain' in node.get('value', '')
                            for node in root.iter('do_if')))
        self.assertIn('$crew_ok', root.find(".//set_value[@name='$valid_ship']").get('exact'))
        # A plain UI string such as "cockpit" cannot be used directly
        # as a Mission Director table key. Use the same fields as the lease.
        self.assertFalse(any('.{$slot}' in node.get('name', '') for node in root.iter('set_value')))
        for slot in ('cockpit', 'cockpit2', 'cockpit3'):
            field = f'State.${slot}_captain'
            self.assertTrue(any(node.get('name') == '$active_captain' and node.get('exact') == '@' + field
                                for node in root.iter('set_value')))
            self.assertEqual([node.get('exact') for node in root.iter('set_value')
                              if node.get('name') == field], ['null', '@$args.$captain'])

    def test_transit_retirement_requires_superhighway_and_never_moves_the_ship(self):
        root = ET.parse(MD_PATH).getroot()
        branch = next(n for n in root.iter() if "$op == 'retire_transit'" in n.get('value', ''))
        guard = branch.get('value')
        self.assertIn('$valid_ship and', guard)
        self.assertIn('$ship.sector == null and @$ship.zone.issuperhighway', guard)
        self.assertIn('$active_ship == $ship and $active_lease == $lease', guard)
        updates = {n.get('name'): n.get('exact') for n in branch.iter('set_value')}
        self.assertEqual(updates['$status'], "'retired_transit'")
        for slot in ('cockpit', 'cockpit2', 'cockpit3'):
            self.assertEqual(updates[f'State.${slot}'], 'null')
            self.assertNotIn(f'State.${slot}_lease', updates)
            self.assertNotIn(f'State.${slot}_stopped', updates)
        reply = next(n for n in root.iter() if "$status == 'retired_transit'" in n.get('value', ''))
        self.assertIn('[$ship,$slot,$args.$index,$args.$epoch,$args.$generation,$ship.zone,player.age / 1s]',
                      reply.find('set_value').get('exact'))
        for node in (branch, reply):
            self.assertNotRegex(ET.tostring(node, encoding='unicode'),
                                r'set_object_|relativeposition|relativerotation|\.velocity')
        set_guard, = (node.get('value') for node in root.iter('do_elseif')
                      if "$op == 'set'" in node.get('value', '')
                      and node.find(".//set_object_velocity/linear[@x='$args.$vx']") is not None)
        self.assertIn('not @$active_ship.exists and $lease gt $active_lease', set_guard)

    def test_md_uses_only_constantvel_false_and_enforces_safety_guards(self):
        root = ET.parse(MD_PATH).getroot()
        self.assertEqual(root.tag, 'mdscript')
        self.assertEqual(root.attrib.get('name'), 'X4AuthorityCompanyCockpitVelocity')
        vel_nodes = list(root.iter('set_object_velocity'))
        self.assertEqual(len(vel_nodes), 2)
        for node in vel_nodes:
            self.assertEqual(node.attrib.get('constantvel'), 'false')
        text = MD_PATH.read_text(encoding='utf-8')
        self.assertNotIn('constantvel="true"', text)
        guards = ' '.join(node.get('value') or node.get('exact', '') for node in root.iter())
        for required in (
            "$slot == 'cockpit' or $slot == 'cockpit2' or $slot == 'cockpit3'",
            '$lease ge 1 and $lease == ($lease)i',
            'State.$epoch == $args.$epoch',
            'not md.X4AuthorityShipRegistry.State.$faulted',
            '$ship != player.controlled',
            'not $ship.pilot.exists',
            'not $ship.assignedpilot.exists',
            "$ship.sector.macro.id == $args.$sector",
            "'%s'.[$ship.parent] == @$args.$zone",
            '((not @$active_ship.exists and $lease gt $active_lease) or ($active_ship == $ship and $active_lease == $lease))',
            '$basisError lt 0.00000001',
            '$active_ship == $ship and $active_lease == $lease',
            '$lease gt $stopped_lease',
            'State.$cockpit',
            'State.$cockpit_lease',
            'State.$cockpit_stopped',
            'State.$cockpit2',
            'State.$cockpit2_lease',
            'State.$cockpit2_stopped',
            'State.$cockpit3',
            'State.$cockpit3_lease',
            'State.$cockpit3_stopped',
            '$args.$vx ge -2800 and $args.$vx le 2800',
            '@$args.$trial_5000 == true',
            '$args.$vx^2 + $args.$vy^2 + $args.$vz^2 le 25000000',
            "'%s|%s|%s'.[$args.$request,$status,$lease]",
        ):
            self.assertIn(required, guards)
        # Stop branch must NOT require currentradarrange so out-of-radar stops remain possible when anchored.
        stop_branch = next(
            node for node in root.iter('do_if')
            if node.get('value') == "$op == 'stop' and $active_ship == $ship and $active_lease == $lease"
        )
        self.assertNotIn('currentradarrange', ET.tostring(stop_branch, encoding='unicode'))


class CompanyCockpitVelocityConfigTests(unittest.TestCase):
    def test_default_off_and_explicit_opt_in_overlay_selection(self):
        default_src = CompanyMotionSource(cockpit_radar_playback=True, cockpit_continuous_playback=True)
        try:
            self.assertFalse(default_src.cockpit_native_velocity)
            self.assertNotIn('company_cockpit_velocity.lua', company_motion_ui(default_src))
            self.assertNotIn('company_cockpit_velocity.xml', company_motion_md(default_src))
            cfg = default_src.configure('a' * 32, 1, operational_bits='1' * 10)
            self.assertNotIn('cockpit_native_velocity', cfg)
        finally:
            default_src.close()

        with self.assertRaises(ValueError):
            CompanyMotionSource(cockpit_native_velocity=True)
        with self.assertRaises(ValueError):
            CompanyMotionSource(cockpit_radar_playback=True, cockpit_native_velocity='yes')

        opt_src = CompanyMotionSource(
            cockpit_radar_playback=True,
            cockpit_continuous_playback=True,
            cockpit_native_velocity=True,
        )
        try:
            self.assertTrue(opt_src.cockpit_native_velocity)
            ui = company_motion_ui(opt_src)
            md = company_motion_md(opt_src)
            self.assertIn('company_cockpit_velocity.lua', ui)
            self.assertIn('company_cockpit_velocity.xml', md)
            ui_keys = list(ui.keys())
            self.assertLess(ui_keys.index('company_cockpit_velocity.lua'), ui_keys.index('company_motion_source.lua'))
            cfg = opt_src.configure('a' * 32, 1, operational_bits='1' * 10)
            self.assertIs(cfg['cockpit_native_velocity'], True)
            self.assertIs(cfg['cockpit_continuous_playback'], True)
        finally:
            opt_src.close()


_HULL_VELOCITY_FIXTURE = r"""
local path = _ROOT .. '/src/authority/lua/'
local buffer = dofile(path .. 'motion_buffer.lua')
local playback = dofile(path .. 'motion_playback.lua')
local hull = dofile(path .. 'company_hull_playback.lua')
local epoch, generation = ('a'):rep(32), ('b'):rep(32)
local view = {slot = 'cockpit', serial = 1, index = 2,
    epoch = epoch, generation = generation, sector_macro = 'sector_a',
    actor = '0x202', code = 'TGT-002'}
local now = initial_time
local function pose_at(x)
    return {x = x, y = 0, z = 0, yaw = 0, pitch = 0, roll = 0}
end
local actual = pose_at(0)
local writes = {}
local ctrl = assert(hull.new({
    enabled = true, own_index = 1, binding = view, buffer = buffer, playback = playback, sample_version = version,
    continuous_playback = true, native_velocity = true, flight_trail_trial = true,
    clock = function() return now end, game = function() return now end,
    paused = function() return false end, guard = function() return true end,
    read = function() return actual, now, now end,
    write = function(_, position, before, authorize, attitude, rate)
        assert(authorize(before))
        actual = position
        if attitude then actual.yaw, actual.pitch, actual.roll = attitude.yaw, attitude.pitch, attitude.roll end
        writes[#writes + 1] = {position = position, rate = rate}
        return true
    end,
    record = function() return true end,
    fault = function() end,
}))
"""


@unittest.skipIf(luajit21 is None, 'lupa.luajit21 required')
class CompanyCockpitNativeVelocityLuaIntegrationTests(unittest.TestCase):
    def _run_lua(self, body):
        lua = luajit21.LuaRuntime(unpack_returned_tuples=True)
        lua.globals()._ROOT = str(ROOT).replace('\\', '/')
        return lua.execute(body)

    def test_local_arrival_limit_keeps_native_rate_until_five_second_cutoff(self):
        self._run_lua("local initial_time = 100\n" + _HULL_VELOCITY_FIXTURE + r"""
            local function push(seq, capture, x, z)
                assert(ctrl:push(view, {version = 3, epoch = epoch, generation = generation,
                    index = view.index, sequence = seq, source_time = capture, capture_time = capture,
                    sector_macro = view.sector_macro, x = x, y = 0, z = z,
                    real_velocity = {x = 100, y = 0, z = -30}}, now))
            end
            local function check(time, expected_x)
                now = time
                local count = #writes
                assert(ctrl:tick())
                assert(#writes == count + 1)
                local write = writes[#writes]
                assert(write.rate.x == 100 and write.rate.y == 0 and write.rate.z == -30,
                    ('arrival-limited velocity at %.2f was %.3f,%.3f,%.3f'):format(
                        now, write.rate.x, write.rate.y, write.rate.z))
                assert(write.rate.positive_slew_factor == nil)
                if now >= 100.55 then
                    assert(write.rate.uses_source_rate and write.rate.source_sequence == 2)
                end
                if expected_x then
                    assert(math.abs(write.position.x - expected_x) < .001)
                    assert(math.abs(write.position.z + expected_x * .3) < .001)
                end
            end

            push(1, 100, 0, 0)
            assert(ctrl:tick())
            check(100.54)
            now = 100.55
            push(2, 100.1, 10, -3)
            -- The buffer is slewing at 0.9 here. Arrival, not that derivative,
            -- bounds the selected position.
            check(100.55)
            -- A long frame and no new input. The capture horizon crosses five
            -- seconds between these ticks while the arrival deadline is still live.
            check(105.24, 479)
            check(105.26, 481)
            check(105.40, 495)
            check(105.54, 509)
            now = 105.55
            local count = #writes
            local ok, reason = ctrl:tick()
            assert(not ok and reason == 'stale' and #writes == count)
        """)

    def test_fresh_zero_velocity_writes_once_when_pose_already_matches(self):
        self._run_lua("local initial_time, version = 10, 4\n" + _HULL_VELOCITY_FIXTURE + r"""
            local function push(sequence, capture, x, velocity)
                assert(ctrl:push(view, {version = version, attitude = {yaw = 0, pitch = 0, roll = 0},
                    epoch = epoch, generation = generation,
                    index = view.index, sequence = sequence, source_time = capture,
                    capture_time = capture, sector_macro = view.sector_macro,
                    x = x, y = 0, z = 0, real_velocity = {x = velocity, y = 0, z = 0}}, now))
            end

            push(1, 10, 0, 128)
            assert(ctrl:tick())
            now = 10.25
            push(2, 10.25, 32, 128)
            assert(ctrl:tick())
            local moving = writes[#writes]
            assert(moving and moving.rate.x == 128)
            actual = pose_at(moving.position.x + 32)
            now = 10.5
            push(3, 10.5, 64, 128)
            assert(ctrl:tick())
            moving = writes[#writes]
            assert(moving.rate.x == 128)

            -- Let the native velocity advance the pose exactly to the source endpoint.
            local stopped_x = moving.position.x + 64
            actual = pose_at(stopped_x)
            local count = #writes
            now = 11
            push(4, 10.75, stopped_x, 0)
            assert(ctrl:tick())
            assert(#writes == count + 1, 'fresh zero velocity was skipped at the matching pose')
            local stopped = writes[#writes]
            assert(stopped.position.x == stopped_x and stopped.position.y == 0 and stopped.position.z == 0)
            assert(stopped.rate.x == 0 and stopped.rate.y == 0 and stopped.rate.z == 0)

            now = 11.25
            push(5, 11, stopped_x, 0)
            assert(ctrl:tick())
            assert(#writes == count + 1, 'unchanged stopped target queued another write')
        """)

    def test_at_a_turn_native_velocity_uses_the_displayed_sample(self):
        for recovered_from_trail in (False, True):
            with self.subTest(recovered_from_trail=recovered_from_trail):
                setup = f"local use_trail = {str(recovered_from_trail).lower()}\nlocal initial_time = 10\n"
                self._run_lua(setup + _HULL_VELOCITY_FIXTURE + r"""
                    local function push(seq, at, x, y, vx, vy, trail)
                        now = at
                        assert(ctrl:push(view, {version = 3, epoch = epoch, generation = generation,
                            index = view.index, sequence = seq, source_time = at, capture_time = at,
                            sector_macro = view.sector_macro, x = x, y = y, z = 0,
                            real_velocity = {x = vx, y = vy, z = 0}, trail = trail}, now))
                    end
                    push(1, 10, 0, 0, 100, 0)
                    assert(ctrl:tick())
                    local trail
                    if use_trail then
                        trail = {{2, 10.0625, 10.0625, 6.25, 0, 0, 100, 0, 0}}
                    else
                        push(2, 10.0625, 6.25, 0, 100, 0)
                    end
                    push(3, 10.125, 6.25, 6.25, 0, 100, trail)
                    now = 10.1875
                    assert(ctrl:tick())
                    local count = #writes
                    -- The receiver plays 150 ms behind the source. It already has
                    -- sample 3, but is displaying exactly the instant of sample 2.
                    now = 10.0625 + .15
                    assert(ctrl:tick())
                    assert(#writes == count + 1)
                    local rate = writes[#writes].rate
                    assert(rate.x == 100 and rate.y == 0 and rate.z == 0,
                        ('velocity at the turn was %.3f,%.3f,%.3f'):format(rate.x, rate.y, rate.z))
                    assert(rate.source_sequence == 2 and rate.uses_source_rate == true)
                    now = now + .01
                    assert(ctrl:tick())
                    local next_rate = writes[#writes].rate
                    assert(next_rate.x == 0 and next_rate.y == 100)
                """)

    def test_private_speed_trial_is_bounded_and_preserves_anchored_stop(self):
        self._run_lua(r"""
            local velocity = dofile(_ROOT .. '/src/authority/lua/company_cockpit_velocity.lua')
            local epoch, generation = ('a'):rep(32), ('b'):rep(32)
            local target = {epoch = epoch, generation = generation, index = 2,
                actor = '0x202', sector_macro = 'sector_a', code = 'TGT-002'}
            local emitted = {}
            local function controller(trial)
                return velocity.new({enabled = true, trial_5000 = trial,
                    pinned = {epoch = epoch, issued_count = 2}, own_index = 1,
                    clock = function() return 10 end,
                    register = function() return true end,
                    issue = function(args) emitted[#emitted + 1] = args; return true end})
            end
            local function anchor()
                return {x = 0, y = 0, z = 0, zone = '0x404'}
            end

            local standard = controller(nil)
            local ok, reason = standard:apply(target, {x = 2501, y = 0, z = 0}, anchor, '0x404')
            assert(ok and reason == 'speed_unsupported_stopped' and #emitted == 0)
            assert(standard:apply(target, {x = 2500, y = 0, z = 0}, anchor, '0x404'))
            assert(emitted[1].op == 'set' and emitted[1].trial_5000 == nil)

            local trial = controller(true)
            assert(trial:apply(target, {x = 3000, y = 4000, z = 0}, anchor, '0x404'))
            assert(emitted[2].op == 'set' and emitted[2].trial_5000 == true)
            assert(emitted[2].vx == 3000 and emitted[2].vy == 4000)
            ok, reason = trial:apply(target, {x = 3000, y = 4000, z = 1}, anchor, '0x404')
            assert(ok and reason == 'speed_unsupported_stopping')
            assert(emitted[3].op == 'stop' and emitted[3].trial_5000 == nil and trial:has_pending_stop())
        """)

    def test_private_guard_caps_only_supported_source_vectors_with_positive_slew(self):
        self._run_lua(r"""
            local ffi = require('ffi')
            local velocity = dofile(_ROOT .. '/src/authority/lua/company_cockpit_velocity.lua')
            local epoch, generation = ('a'):rep(32), ('b'):rep(32)
            local target = {epoch = epoch, generation = generation, index = 2,
                actor = '0x202', sector_macro = 'sector_a', code = 'TGT-002'}

            local function binary32(value)
                return ffi.new('float[1]', value)[0]
            end

            local function apply(trial, proposed)
                local command
                local ctl = velocity.new({enabled = true, trial_cap_positive_slew = true,
                    trial_5000 = trial, pinned = {epoch = epoch, issued_count = 2}, own_index = 1,
                    clock = function() return 10 end, register = function() return true end,
                    issue = function(args) command = args; return true end})
                local ok, reason = ctl:apply(target, proposed, function() error('unexpected anchor') end, '0x404')
                return ok, reason, command
            end

            for _, cap in ipairs({2500, 5000}) do
                local trial = cap == 5000
                -- A diagonal vector with the unslewed magnitude exactly at the cap.
                local ok, reason, command = apply(trial,
                    {x = cap*.66, y = -cap*.88, z = 0, positive_slew_factor = 1.1})
                assert(ok and reason == 'dispatched' and command.op == 'set')
                local length = math.sqrt(command.vx^2 + command.vy^2 + command.vz^2)
                assert(length <= cap and cap-length < .001)
                assert(math.abs(command.vx/length-.6) < 1e-10 and math.abs(command.vy/length+.8) < 1e-10)

                -- Check emitted components under a possible binary32 bridge.
                -- This direction rounds all three components outward with the old margin.
                local component = (trial and 4700 or 2400)*1.1/math.sqrt(3)
                ok, reason, command = apply(trial, {
                    x = component, y = -component, z = component, positive_slew_factor = 1.1,
                })
                assert(ok and reason == 'dispatched' and command.op == 'set')
                local rounded = ffi.new('float[3]', {command.vx, command.vy, command.vz})
                assert(rounded[0]^2 + rounded[1]^2 + rounded[2]^2 <= cap^2,
                    'emitted SET exceeds the cap after rounding its components')
                local x2, y2, z2 = binary32(rounded[0]^2), binary32(rounded[1]^2), binary32(rounded[2]^2)
                assert(binary32(binary32(x2+y2)+z2) <= cap^2)

                for _, factor in ipairs({false, 0, .9, 1, 2.01, '1.1', math.huge, 0/0}) do
                    ok, reason, command = apply(trial, {x = cap*1.05, y = 0, z = 0, positive_slew_factor = factor})
                    assert(ok and reason == 'speed_unsupported_stopped' and command == nil)
                end
                ok, reason, command = apply(trial,
                    {x = (cap+1)*1.1, y = 0, z = 0, positive_slew_factor = 1.1})
                assert(ok and reason == 'speed_unsupported_stopped' and command == nil)
                ok, reason, command = apply(trial,
                    {x = (cap-100)*.9, y = 0, z = 0, positive_slew_factor = .9})
                assert(ok and reason == 'dispatched' and command.vx == (cap-100)*.9)
                ok, reason, command = apply(trial, {x = cap-1, y = 0, z = 0, positive_slew_factor = 1.1})
                assert(ok and reason == 'dispatched' and command.vx == cap-1)
                ok, reason, command = apply(trial,
                    {x = (cap+1)*.99, y = 0, z = 0, arrival_source_speed = cap+1})
                assert(ok and reason == 'speed_unsupported_stopped' and command == nil)
                ok, reason, command = apply(trial,
                    {x = cap*.99, y = 0, z = 0, arrival_source_speed = cap})
                assert(ok and reason == 'dispatched' and command.vx == cap*.99)
                ok, reason, command = apply(trial, {x = 0, y = 0, z = 0, arrival_source_speed = 0/0})
                assert(not ok and reason == 'invalid_apply_args' and command == nil)
                ok, reason, command = apply(trial, {x = 0/0, y = 0, z = 0, positive_slew_factor = 1.1})
                assert(not ok and reason == 'invalid_apply_args' and command == nil)
            end
        """)

    def test_forward_turn_5s_cutoff_and_explicit_revoke_without_double_movement_or_snapback(self):
        summary = self._run_lua(r"""
            local root = _ROOT .. '/src/authority/lua/'
            X4LAN_MOTION_BUFFER = dofile(root .. 'motion_buffer.lua')
            dofile(root .. 'motion_playback.lua')
            dofile(root .. 'company_hull_playback.lua')
            local native = dofile(root .. 'company_hull_playback_x4.lua')
            local velocity_mod = dofile(root .. 'company_cockpit_velocity.lua')
            local cockpit = dofile(root .. 'company_cockpit_playback.lua')

            local epoch = ('a'):rep(32)
            local gen1, gen2 = ('1'):rep(32), ('2'):rep(32)
            local own_index, target_index, other_index = 1, 2, 3
            local own_actor, target_actor, other_actor = 101, 202, 203
            local sector_id, zone_id = 303, 404
            local zone_hex = ('0x%x'):format(zone_id)

            local function dist3(a, b)
                return math.sqrt((a.x - b.x)^2 + (a.y - b.y)^2 + (a.z - b.z)^2)
            end
            local function norm3(v)
                return math.sqrt(v.x^2 + v.y^2 + v.z^2)
            end

            local function run_scenario(continuous_mode, stop_reply_delay)
                local st = {
                    now = 10.0, gt = 50.0, paused = false,
                    can_observe = {[target_index] = true, [other_index] = true},
                    in_radar = {[target_actor] = true, [other_actor] = true},
                    poses = {
                        [own_actor] = {x = 0, y = 0, z = 0, yaw = 0, pitch = 0, roll = 0},
                        [target_actor] = {x = 0, y = 0, z = 1000, yaw = 0, pitch = 0, roll = 0},
                        [other_actor] = {x = 500, y = 0, z = 1000, yaw = 0, pitch = 0, roll = 0},
                    },
                    last_set_pos = {
                        [target_actor] = {x = 0, y = 0, z = 1000},
                        [other_actor] = {x = 500, y = 0, z = 1000},
                    },
                    last_set_at = {
                        [target_actor] = 10.0,
                        [other_actor] = 10.0,
                    },
                    native_vel = {
                        [target_actor] = {x = 0, y = 0, z = 0},
                        [other_actor] = {x = 0, y = 0, z = 0},
                    },
                    md_active = {},
                    md_lease = {},
                    md_stopped = {},
                    md_queue = {},
                    md_handler = nil,
                    readbacks = {},
                    deviations = 0,
                    vel_events = {},
                    stop_anchor_drifts = {},
                    faults = {},
                }

                local views = {
                    cockpit = {epoch = epoch, index = target_index, actor = '0xca', code = 'TGT-002', sector_macro = 'sector_a'},
                    cockpit2 = {epoch = epoch, index = other_index, actor = '0xcb', code = 'OTH-003', sector_macro = 'sector_a'},
                }
                local actor_by_hex = {['0xca'] = target_actor, ['0xcb'] = other_actor}
                local code_by_actor = {[target_actor] = 'TGT-002', [other_actor] = 'OTH-003'}

                local function make_observer(slot)
                    local obs_row = views[slot]
                    return {
                        matches = function(_, ep, frame, idx, act, code)
                            return st.can_observe[idx] == true and ep == obs_row.epoch
                                and frame == obs_row.sector_macro and idx == obs_row.index
                                and act == obs_row.actor and code == obs_row.code
                        end,
                        is_active_pilot = function(_, idx) return st.can_observe[idx] == true end,
                        current_radar_range = function() return 40000 end,
                    }
                end

                local function make_vel(slot)
                    return velocity_mod.new({
                        enabled = true,
                        slot = slot,
                        pinned = {epoch = epoch, issued_count = 10},
                        own_index = own_index,
                        clock = function() return st.now end,
                        register = function(cb) st.md_handler = cb; return true end,
                        issue = function(args)
                            args._queued_at = st.now
                            st.md_queue[#st.md_queue + 1] = args
                            return true
                        end,
                        on_event = function(row)
                            st.vel_events[#st.vel_events + 1] = row
                            if row.op == 'stop' and row.ok and row.confirmed_zero then
                                st.stop_anchor_drifts[#st.stop_anchor_drifts + 1] = row.anchor_drift_m
                            end
                        end,
                    })
                end

                local vels = {cockpit = make_vel('cockpit'), cockpit2 = make_vel('cockpit2')}
                local shared_claims = {by_actor = {}, by_slot = {}}
                local adapters = {}
                for _, slot in ipairs({'cockpit', 'cockpit2'}) do
                    adapters[slot] = native.new({
                        enabled = true,
                        pinned = {epoch = epoch, issued_count = 10},
                        own_index = own_index,
                        observer = make_observer(slot),
                        guard = function() return not st.paused end,
                        velocity = vels[slot],
                        exclusive_claims = shared_claims,
                    }, {
                        cockpit = function()
                            if st.paused then return nil end
                            return {actor = own_actor, sector = sector_id, zone = zone_id}
                        end,
                        target = function(actor_hex)
                            local aid = actor_by_hex[actor_hex]
                            if not aid then return nil end
                            return {actor = aid, sector = sector_id, zone = zone_id,
                                sector_macro = 'sector_a', code = code_by_actor[aid]}
                        end,
                        read = function(aid)
                            local p = st.poses[aid]
                            return {x = p.x, y = p.y, z = p.z, yaw = p.yaw, pitch = p.pitch, roll = p.roll}
                        end,
                        write = function(aid, sec, pose)
                            assert(aid ~= own_actor and sec == sector_id, 'own ship must never be written')
                            st.poses[aid] = {x = pose.x, y = pose.y, z = pose.z,
                                yaw = pose.yaw, pitch = pose.pitch, roll = pose.roll}
                            st.last_set_pos[aid] = {x = pose.x, y = pose.y, z = pose.z}
                            st.last_set_at[aid] = st.now
                            return true
                        end,
                        destination_zone = function() return zone_id end,
                        within_radar = function() return true end,
                    })
                end

                local ctrl = cockpit.new_multi({
                    enabled = true,
                    continuous_playback = continuous_mode,
                    native_velocity = true,
                    allow_reacquire_align = true,
                    own_index = own_index,
                    slot_names = {'cockpit', 'cockpit2'},
                    adapters = adapters,
                    clock = function() return st.now end,
                    game = function() return st.gt end,
                    paused = function() return st.paused end,
                    record = function(ev)
                        if ev.kind == 'readback' then
                            st.readbacks[#st.readbacks + 1] = ev
                        elseif ev.kind == 'position_deviation' then
                            st.deviations = st.deviations + 1
                        end
                        return true
                    end,
                    fault = function(reason) st.faults[#st.faults + 1] = reason end,
                })

                local function basis_from_yaw(yaw)
                    local s, c = math.sin(yaw), math.cos(yaw)
                    return {x = c, y = 0, z = -s}, {x = 0, y = 1, z = 0}, {x = s, y = 0, z = c}
                end

                local function process_md()
                    if st.held_stop and st.now >= st.held_stop.due then
                        st.md_handler(nil, st.held_stop.reply)
                        st.held_stop = nil
                    end
                    local q = st.md_queue
                    st.md_queue = {}
                    for _, args in ipairs(q) do
                        local aid = actor_by_hex[args.actor]
                        local status = 'refused'
                        local before_pos, before_vel
                        local stopped_lease = st.md_stopped[args.slot] or 0
                        local active_ship = st.md_active[args.slot]
                        local active_lease = st.md_lease[args.slot] or 0
                        if args.op == 'set' and aid and st.in_radar[aid]
                                and args.zone == zone_hex and args.sector == 'sector_a'
                                and args.lease > stopped_lease
                                and (active_ship == nil or (active_ship == aid and active_lease == args.lease)) then
                            st.native_vel[aid] = {x = args.vx, y = args.vy, z = args.vz}
                            st.md_active[args.slot] = aid
                            st.md_lease[args.slot] = args.lease
                            status = 'set'
                        elseif args.op == 'stop' and aid and active_ship == aid and active_lease == args.lease
                                and args.zone == zone_hex and args.sector == 'sector_a' then
                            local p = st.poses[aid]
                            before_pos = {x = p.x, y = p.y, z = p.z}
                            before_vel = {x = st.native_vel[aid].x, y = st.native_vel[aid].y, z = st.native_vel[aid].z}
                            -- Model real X4 9.00 constantvel=false stop behavior: returns to last SetObjectSectorPos.
                            -- When anchor_live_pose() ran at stop dispatch, this lands within 0 m of the stop anchor!
                            local anchor = st.last_set_pos[aid]
                            st.poses[aid].x, st.poses[aid].y, st.poses[aid].z = anchor.x, anchor.y, anchor.z
                            st.native_vel[aid] = {x = 0, y = 0, z = 0}
                            st.md_active[args.slot] = nil
                            st.md_stopped[args.slot] = args.lease
                            status = 'stopped'
                        end
                        local reply = ('%s|%s|%s'):format(tostring(args.request), status, tostring(args.lease))
                        if status ~= 'refused' then
                            local p = st.poses[aid]
                            local v = st.native_vel[aid]
                            local right, up, fwd = basis_from_yaw(p.yaw)
                            local lv = {
                                x = v.x * right.x + v.y * right.y + v.z * right.z,
                                y = v.x * up.x + v.y * up.y + v.z * up.z,
                                z = v.x * fwd.x + v.y * fwd.y + v.z * fwd.z,
                            }
                            reply = reply .. ('|%s|sector_a|%s|%.6f|%.6f,%.6f,%.6f|%.6f,%.6f,%.6f|%.6f,%.6f,%.6f|%.6f,%.6f,%.6f|%.6f,%.6f,%.6f'):format(
                                args.actor, zone_hex, st.gt, p.x, p.y, p.z, lv.x, lv.y, lv.z,
                                right.x, right.y, right.z, up.x, up.y, up.z, fwd.x, fwd.y, fwd.z)
                            if status == 'set' then
                                reply = reply .. ('|%.6f,%.6f,%.6f'):format(args.vx, args.vy, args.vz)
                            else
                                reply = reply .. ('|%.6f,%.6f,%.6f|%.6f,%.6f,%.6f'):format(
                                    before_pos.x, before_pos.y, before_pos.z,
                                    before_vel.x, before_vel.y, before_vel.z)
                            end
                        end
                        if stop_reply_delay and args.slot == 'cockpit' and status == 'stopped' and not st.delayed_first_stop then
                            st.delayed_first_stop = true
                            st.held_stop = {due = st.now + stop_reply_delay, reply = reply}
                        else
                            st.md_handler(nil, reply)
                        end
                    end
                end

                local function step(dt)
                    st.now = st.now + dt
                    if not st.paused then
                        st.gt = st.gt + dt
                        for _, aid in ipairs({target_actor, other_actor}) do
                            local v = st.native_vel[aid]
                            local p = st.poses[aid]
                            p.x = p.x + v.x * dt
                            p.y = p.y + v.y * dt
                            p.z = p.z + v.z * dt
                        end
                    end
                    process_md()
                    ctrl:view(st.can_observe[target_index] and views.cockpit or nil, 1, 'cockpit')
                    ctrl:view(st.can_observe[other_index] and views.cockpit2 or nil, 1, 'cockpit2')
                    ctrl:tick(st.now)
                end

                local seq = {[target_index] = 0, [other_index] = 0}
                local function push_sample(slot, idx, gen, x, y, z, vx, vy, vz, yaw)
                    seq[idx] = seq[idx] + 1
                    local sample = {
                        version = 4, epoch = epoch, index = idx, generation = gen,
                        sector_macro = 'sector_a', sequence = seq[idx],
                        source_time = st.gt, capture_time = st.now,
                        x = x, y = y, z = z,
                        real_velocity = vx and {x = vx, y = vy, z = vz} or nil,
                        attitude = {yaw = yaw or 0, pitch = 0, roll = 0},
                    }
                    return ctrl:sample(views[slot], 1, sample, st.now, slot)
                end

                -- 1. Forward flight at +60 m/s for 2.0 s (plus second pilot in cockpit2 at +30 m/s X).
                local rx, rz, ryaw = 0.0, 1000.0, 0.0
                local ox = 500.0
                assert(push_sample('cockpit', target_index, gen1, rx, 0, rz, nil, nil, nil, 0))
                assert(push_sample('cockpit2', other_index, gen1, ox, 0, 1000, nil, nil, nil, 0))
                for k = 1, 20 do
                    step(0.05)
                    rx, rz = rx, rz + 6.0
                    ox = ox + 3.0
                    step(0.05)
                    assert(push_sample('cockpit', target_index, gen1, rx, 0, rz, 0, 0, 60, 0))
                    assert(push_sample('cockpit2', other_index, gen1, ox, 0, 1000, 30, 0, 0, math.pi / 2))
                end
                step(0.05)
                local fwd_disp = st.poses[target_actor].z - 1000.0
                assert(fwd_disp > 100 and fwd_disp < 130, 'unexpected forward displacement: ' .. tostring(fwd_disp))
                assert(math.abs(st.native_vel[target_actor].z - 60) < 1.0, 'expected ~60 m/s native velocity')

                -- 2. Coupled turn 0 -> 35 deg + speed ramp 60 -> 90 m/s over 1.5 s.
                local turn_steps = 15
                local vx, vz = 0.0, 60.0
                for k = 1, turn_steps do
                    local frac = k / turn_steps
                    ryaw = math.rad(35.0) * frac
                    local spd = 60.0 + 30.0 * frac
                    vx, vz = spd * math.sin(ryaw), spd * math.cos(ryaw)
                    rx, rz = rx + vx * 0.1, rz + vz * 0.1
                    ox = ox + 3.0
                    step(0.05); step(0.05)
                    assert(push_sample('cockpit', target_index, gen1, rx, 0, rz, vx, 0, vz, ryaw))
                    assert(push_sample('cockpit2', other_index, gen1, ox, 0, 1000, 30, 0, 0, math.pi / 2))
                end
                step(0.05); step(0.05); step(0.05)
                local turn_pos_err = dist3(st.poses[target_actor], {x = rx, y = 0, z = rz})
                assert(turn_pos_err < 25.0, 'turn tracking error too high: ' .. tostring(turn_pos_err))
                assert(math.abs(st.poses[target_actor].yaw - ryaw) < 0.15, 'turn yaw did not follow')

                -- 3. 0.4 s render gap (continuous mode only) verifies no double movement or position_deviation.
                if continuous_mode then
                    local pre_gap_pos = {x = st.poses[target_actor].x, y = 0, z = st.poses[target_actor].z}
                    step(0.4)
                    local gap_move = dist3(st.poses[target_actor], pre_gap_pos)
                    assert(gap_move > 30 and gap_move < 45, 'render gap should advance ~36 m (1x): ' .. tostring(gap_move))
                    assert(st.deviations == 0, 'expected zero position_deviation across 0.4 s render gap')
                end

                -- 4. Five-second silent packet gap on cockpit ONLY (cockpit2 keeps streaming).
                local loss_start = st.now
                local pos_at_loss = {x = st.poses[target_actor].x, y = 0, z = st.poses[target_actor].z}
                local pos_at_cutoff = nil
                local other_x_before_loss = st.poses[other_actor].x
                local pending_probes, other_pending_start, other_pending_end = 0, nil, nil
                for k = 1, 120 do
                    step(0.05)
                    if k % 2 == 0 then
                        ox = ox + 3.0
                        assert(push_sample('cockpit2', other_index, gen1, ox, 0, 1000, 30, 0, 0, math.pi / 2))
                    end
                    if continuous_mode and vels.cockpit:has_pending_stop() then
                        local p, last_write = st.poses[target_actor], st.last_set_at[target_actor]
                        local ok, why = push_sample('cockpit', target_index, gen1, p.x, p.y, p.z, 0, 0, 60, 0)
                        assert(not ok and why == 'stop_pending')
                        assert(st.last_set_at[target_actor] == last_write)
                        for _, args in ipairs(st.md_queue) do
                            assert(args.slot ~= 'cockpit' or args.op ~= 'set', 'target velocity SET while STOP was pending')
                        end
                        assert(ctrl:slot_stats('cockpit2').active and norm3(st.native_vel[other_actor]) > 25)
                        other_pending_start = other_pending_start or st.poses[other_actor].x
                        other_pending_end = st.poses[other_actor].x
                        pending_probes = pending_probes + 1
                    end
                    if not pos_at_cutoff and (st.now - loss_start) >= 5.2 then
                        pos_at_cutoff = {x = st.poses[target_actor].x, y = 0, z = st.poses[target_actor].z}
                    end
                end
                local coast_dist = dist3(pos_at_cutoff, pos_at_loss)
                assert(coast_dist > 340 and coast_dist < 490, 'unexpected 5s coast distance: ' .. tostring(coast_dist))
                local post_cutoff_drift = dist3(st.poses[target_actor], pos_at_cutoff)
                assert(post_cutoff_drift < 1e-6, 'ship drifted after 5s cutoff: ' .. tostring(post_cutoff_drift))
                assert(norm3(st.native_vel[target_actor]) == 0, 'native velocity was not zeroed at 5s cutoff')
                assert(ctrl:slot_stats('cockpit').stale_cutoffs == 1)
                assert(ctrl:slot_stats('cockpit').closed == false)
                assert(ctrl:slot_stats('cockpit').velocity_cleanup_uncertain == false)
                assert(vels.cockpit:stats().confirmed_stops == 1)
                assert(st.poses[other_actor].x > other_x_before_loss + 150)
                assert(norm3(st.native_vel[other_actor]) > 25)

                if continuous_mode then
                    assert(pending_probes >= (stop_reply_delay and 5 or 1))
                    if stop_reply_delay then assert(other_pending_end > other_pending_start + 5) end
                    local p = st.poses[target_actor]
                    local x, z = p.x, p.z
                    local first_fresh = seq[target_index] + 1
                    assert(push_sample('cockpit', target_index, gen1, x, 0, z, 0, 0, 60, 0))
                    for k = 1, 8 do
                        step(.05); step(.05)
                        assert(push_sample('cockpit', target_index, gen1, x, 0, z + k * 6, 0, 0, 60, 0))
                    end
                    step(.05); step(.05)
                    assert(st.poses[target_actor].z > z + 30 and st.native_vel[target_actor].z == 60)
                    assert(ctrl:slot_stats('cockpit').active and ctrl:slot_stats('cockpit').active_generation == gen1)
                    local reread = false
                    for _, row in ipairs(st.readbacks) do
                        if row.index == target_index and row.generation == gen1 and row.source_sequence >= first_fresh
                                and row.applied_velocity and row.applied_velocity.z == 60 then reread = true end
                    end
                    assert(reread, 'same-generation resume had no matched position and velocity readback')
                    assert(st.md_lease.cockpit > st.md_stopped.cockpit, 'resuming must create a new native lease')
                end

                -- 5. Explicit END revoke of gen1, reacquire on gen2, forward flight, then explicit END revoke of gen2!
                ctrl:end_track(views.cockpit, 1, gen1, 'cockpit')
                local revoked_ok, revoked_reason = push_sample('cockpit', target_index, gen1,
                    st.poses[target_actor].x, 0, st.poses[target_actor].z + 5, 0, 0, 60, 0)
                assert(revoked_ok == false and revoked_reason == 'revoked_generation')

                if continuous_mode then step(0.05) end
                local w_x, w_z = st.poses[target_actor].x, st.poses[target_actor].z
                assert(push_sample('cockpit', target_index, gen2, w_x, 0, w_z, nil, nil, nil, 0))
                for k = 1, 8 do
                    w_z = w_z + 6.0
                    step(0.05); step(0.05)
                    assert(push_sample('cockpit', target_index, gen2, w_x, 0, w_z, 0, 0, 60, 0))
                end
                step(0.05)
                assert(norm3(st.native_vel[target_actor]) > 50)
                ctrl:end_track(views.cockpit, 1, gen2, 'cockpit')
                local pos_after_end_trigger = {x = st.poses[target_actor].x, y = 0, z = st.poses[target_actor].z}
                for _ = 1, 20 do step(0.05) end
                local end_drift = dist3(st.poses[target_actor], pos_after_end_trigger)
                assert(end_drift <= 3.1, 'excessive drift after END revoke: ' .. tostring(end_drift))
                local frozen_end = {x = st.poses[target_actor].x, y = 0, z = st.poses[target_actor].z}
                for _ = 1, 20 do step(0.05) end
                assert(dist3(st.poses[target_actor], frozen_end) == 0)
                assert(norm3(st.native_vel[target_actor]) == 0)
                assert(ctrl:slot_stats('cockpit').closed == false)
                assert(ctrl:slot_stats('cockpit').velocity_cleanup_uncertain == false)
                assert(vels.cockpit:stats().confirmed_stops == (continuous_mode and 3 or 2))

                -- Own ship untouched throughout and zero anchor drift (no snap-back) on every confirmed stop.
                assert(dist3(st.poses[own_actor], {x = 0, y = 0, z = 0}) == 0)
                local max_anchor_drift = 0
                for _, ad in ipairs(st.stop_anchor_drifts) do
                    if ad > max_anchor_drift then max_anchor_drift = ad end
                end
                assert(max_anchor_drift < 1e-6, 'unexpected anchor drift on stop: ' .. tostring(max_anchor_drift))

                ctrl:close()
                step(0.05)
                assert(norm3(st.native_vel[other_actor]) == 0)
                assert(vels.cockpit2:stats().confirmed_stops == 1)
                return {
                    readbacks = #st.readbacks,
                    deviations = st.deviations,
                    fwd_disp = fwd_disp,
                    coast_dist = coast_dist,
                    max_anchor_drift = max_anchor_drift,
                    stops = #st.stop_anchor_drifts,
                }
            end

            return {
                continuous = run_scenario(true),
                continuous_delayed = run_scenario(true, .55),
                standard = run_scenario(false),
            }
        """)
        for mode in ('continuous', 'continuous_delayed', 'standard'):
            res = summary[mode]
            self.assertGreater(res['readbacks'], 20)
            self.assertEqual(res['deviations'], 0)
            self.assertLess(res['max_anchor_drift'], 1e-6)
            self.assertGreaterEqual(res['stops'], 2)

    def test_readback_guard_detects_artificial_double_movement_fault(self):
        detected = self._run_lua(r"""
            local root = _ROOT .. '/src/authority/lua/'
            X4LAN_MOTION_BUFFER = dofile(root .. 'motion_buffer.lua')
            dofile(root .. 'motion_playback.lua')
            local hull = dofile(root .. 'company_hull_playback.lua')

            local now, gt = 10.0, 50.0
            local actual = {x = 0, y = 0, z = 1000, yaw = 0, pitch = 0, roll = 0}
            local active_v = {x = 0, y = 0, z = 0, game_time = 50.0, request = 1}
            local req = 1
            local faults = {}
            local binding = {slot = 'cockpit', serial = 1, epoch = ('a'):rep(32),
                sector_macro = 'sector_a', index = 2, actor = '0xca', code = 'TGT-002', generation = ('1'):rep(32)}
            local ctrl = hull.new({
                enabled = true, own_index = 1, binding = binding, velocity_steps = true,
                continuous_playback = false, native_velocity = true, sample_version = 4,
                acknowledged_velocity = function() return active_v end,
                clock = function() return now end, game = function() return gt end,
                paused = function() return false end, guard = function() return true end,
                read = function() return actual end,
                write = function(_, pose, _, _, _, vel)
                    actual = {x = pose.x, y = pose.y, z = pose.z, yaw = 0, pitch = 0, roll = 0}
                    if vel and vel.z ~= active_v.z then
                        req = req + 1
                        active_v = {x = vel.x, y = vel.y, z = vel.z, game_time = gt, request = req}
                    end
                    return true
                end,
                record = function() return true end,
                fault = function(reason) faults[#faults + 1] = reason end,
            })
            for k = 1, 6 do
                now, gt = now + 0.1, gt + 0.1
                actual.z = actual.z + 2.0 * active_v.z * 0.1
                ctrl:push(binding, {
                    version = 4, epoch = binding.epoch, index = 2, generation = binding.generation,
                    sector_macro = 'sector_a', sequence = k, source_time = gt, capture_time = now,
                    x = 0, y = 0, z = 1000 + k * 10, real_velocity = {x = 0, y = 0, z = 100},
                    attitude = {yaw = 0, pitch = 0, roll = 0},
                }, now)
                ctrl:tick()
            end
            return #faults >= 1 and faults[1] == 'readback_out_of_bounds'
        """)
        self.assertTrue(detected)

    def test_anchor_live_pose_guards_and_ownership_loss_refuse_raw_unanchored_stop(self):
        results = self._run_lua(r"""
            local root = _ROOT .. '/src/authority/lua/'
            X4LAN_MOTION_BUFFER = dofile(root .. 'motion_buffer.lua')
            dofile(root .. 'motion_playback.lua')
            dofile(root .. 'company_hull_playback.lua')
            local native = dofile(root .. 'company_hull_playback_x4.lua')
            local velocity_mod = dofile(root .. 'company_cockpit_velocity.lua')
            local cockpit = dofile(root .. 'company_cockpit_playback.lua')

            local epoch = ('a'):rep(32)
            local gen1 = ('1'):rep(32)
            local own_actor, target_actor, sector_id, zone_id = 101, 202, 303, 404
            local zone_hex = ('0x%x'):format(zone_id)

            local function run_fault_case(fault_mode)
                local view_transit = fault_mode == 'view_transit'
                local transit = fault_mode == 'post_write_transit' or fault_mode == 'refused_transit' or view_transit
                local enter_during_write, retirement = false, nil
                local retirements, rendered = transit and {[3] = {slot = 'cockpit2', actor = '0xcb'}} or nil, nil
                local now, gt = 10.0, 50.0
                local is_paused = false
                local guard_ok = true
                local obs_matches = true
                local cur_cockpit_actor = own_actor
                local cur_target_code = 'TGT-002'
                local cur_target_zone = zone_id
                local change_zone_during_lookup = false
                local pose = {x = 0, y = 0, z = 1000, yaw = 0, pitch = 0, roll = 0}
                local native_vel = {x = 0, y = 0, z = 0}
                local write_count, md_stop_count = 0, 0
                local events, faults = {}, {}
                local md_handler = nil
                local claims = {by_actor = {}, by_slot = {}}
                local view = {epoch = epoch, index = 2, actor = '0xca', code = 'TGT-002', sector_macro = 'sector_a'}

                local obs = {
                    matches = function(_, ep, frame, idx, act, code)
                        return obs_matches and ep == epoch and frame == 'sector_a'
                            and idx == 2 and act == '0xca' and code == 'TGT-002'
                    end,
                    is_active_pilot = function(_, idx) return idx == 2 end,
                    current_radar_range = function() return 40000 end,
                }
                local vel_ctrl = velocity_mod.new({
                    enabled = true, slot = 'cockpit', pinned = {epoch = epoch, issued_count = 10},
                    trial_transit_retirement = transit,
                    retirements = retirements,
                    own_index = 1, clock = function() return now end,
                    register = function(cb) md_handler = cb; return true end,
                    issue = function(args)
                        if args.op == 'retire_transit' then
                            assert(not retirement)
                            retirement = args
                            return true
                        end
                        if args.op == 'set' then
                            native_vel = {x = args.vx, y = args.vy, z = args.vz}
                            local reply = ('%d|set|%d|%s|sector_a|%s|%.6f|%.6f,%.6f,%.6f|%.6f,%.6f,%.6f|1,0,0|0,1,0|0,0,1|%.6f,%.6f,%.6f'):format(
                                args.request, args.lease, args.actor, zone_hex, gt,
                                pose.x, pose.y, pose.z, args.vx, args.vy, args.vz, args.vx, args.vy, args.vz)
                            md_handler(nil, reply)
                            return true
                        elseif args.op == 'stop' then
                            md_stop_count = md_stop_count + 1
                            return true
                        end
                        return false
                    end,
                })
                local adapter = native.new({
                    enabled = true, pinned = {epoch = epoch, issued_count = 10}, own_index = 1,
                    observer = obs, guard = function() return guard_ok and not is_paused end,
                    crossing = transit and {} or nil, active_revision = function() return 1, true end,
                    velocity = vel_ctrl, exclusive_claims = claims,
                }, {
                    cockpit = function()
                        if is_paused then return nil end
                        return {actor = cur_cockpit_actor, sector = sector_id, zone = zone_id}
                    end,
                    target = function()
                        return {actor = target_actor, sector = sector_id, zone = cur_target_zone,
                                sector_macro = 'sector_a', code = cur_target_code}
                    end,
                    read = function() return {x = pose.x, y = pose.y, z = pose.z, yaw = 0, pitch = 0, roll = 0} end,
                    write = function(_, _, p)
                        write_count = write_count + 1
                        if enter_during_write then obs_matches = false end
                        pose = {x = p.x, y = p.y, z = p.z, yaw = p.yaw, pitch = p.pitch, roll = p.roll}
                        return true
                    end,
                    destination_zone = function()
                        if change_zone_during_lookup then cur_target_zone = 777 end
                        return zone_id
                    end,
                    within_radar = function() return true end,
                })
                local adapter2 = native.new({
                    enabled = true, pinned = {epoch = epoch, issued_count = 10}, own_index = 1,
                    observer = obs, guard = function() return true end, exclusive_claims = claims,
                }, {
                    cockpit = function() return {actor = own_actor, sector = sector_id, zone = zone_id} end,
                    target = function() return {actor = target_actor, sector = sector_id, zone = zone_id, sector_macro = 'sector_a', code = 'TGT-002'} end,
                    read = function() return pose end,
                    write = function() return true end,
                    destination_zone = function() return zone_id end,
                    within_radar = function() return true end,
                })

                local ctrl = cockpit.new_multi({
                    enabled = true, continuous_playback = true, native_velocity = true, allow_reacquire_align = true,
                    own_index = 1, slot_names = {'cockpit'}, adapters = {cockpit = adapter},
                    clock = function() return now end, game = function() return gt end, paused = function() return is_paused end,
                    retirements = retirements,
                    record = function(ev)
                        if ev.kind == 'observation' then rendered = ev.source_sequence end
                        return true
                    end,
                    fault = function(reason, unc) faults[#faults + 1] = {reason = reason, uncertain = unc} end,
                    on_event = function(kind, detail) events[#events + 1] = {kind = kind, detail = detail} end,
                })

                function ctrl:radar_placement_released(index, actor)
                    return native.radar_placement_released(claims, index, actor)
                end
                local seq = transit and 700 or 0
                local function push(z, vz)
                    seq = seq + 1
                    return ctrl:sample(view, 1, {
                        version = 4, epoch = epoch, index = 2, generation = gen1, sector_macro = 'sector_a',
                        sequence = seq, source_time = gt, capture_time = now, x = 0, y = 0, z = z,
                        real_velocity = vz and {x = 0, y = 0, z = vz} or nil,
                        attitude = {yaw = 0, pitch = 0, roll = 0},
                    }, now, 'cockpit')
                end

                if transit then retirements[2] = {slot = 'cockpit3', actor = '0xca'} end
                assert(push(1000, nil))
                if transit then assert(not retirements[2], 'new binding cannot retain an earlier slot proof') end
                for k = 1, 6 do
                    now, gt = now + 0.1, gt + 0.1
                    pose.z = pose.z + native_vel.z * 0.1
                    assert(push(1000 + k * 6, 60))
                    ctrl:tick(now)
                end
                assert(native_vel.z == 60)

                -- While cockpit holds exclusive claim on 0xca, cockpit2 CANNOT bind 0xca!
                local dup_bind = adapter2:bind({
                    slot = 'cockpit2', serial = 1, epoch = epoch, index = 2,
                    actor = '0xca', code = 'TGT-002', sector_macro = 'sector_a', generation = gen1,
                })
                assert(dup_bind == nil, 'second slot must not acquire exclusive binding while active')

                local writes_before = write_count
                if transit then
                    -- The last sector write triggers native entry before the
                    -- post-write identity check. The next frame drops the view.
                    enter_during_write = true
                    now, gt = now + 0.1, gt + 0.1
                    assert(push(1042, 60))
                    if view_transit then
                        obs_matches = false -- queued newer sample never reached the renderer
                    else
                        ctrl:tick(now)
                    end
                    ctrl:view(nil, 1, 'cockpit')
                    assert(retirement and vel_ctrl:has_pending_stop(), 'expected a transit retirement')
                    assert(not ctrl:retired_transit(2))
                    assert(not native.radar_placement_released(claims, 2, '0xca'))
                    local confirmed = fault_mode ~= 'refused_transit'
                    local outcome = confirmed and 'retired_transit' or 'refused'
                    md_handler(nil, table.concat({retirement.request, outcome, retirement.lease,
                        '0xca', 'cockpit', 2, epoch, gen1, '0xdef', gt}, '|'))
                    ctrl:tick(now + 0.01)
                    assert(native.radar_placement_released(claims, 2, '0xca') == confirmed, fault_mode .. ' claim')
                    assert((not ctrl:slot_stats('cockpit').closed) == confirmed,
                        fault_mode .. ' slot state after ' .. tostring(events[#events] and events[#events].kind))
                    assert(write_count == writes_before + (view_transit and 0 or 1) and md_stop_count == 0)
                    local proof = ctrl:retired_transit(2)
                    if confirmed then
                        assert(proof and proof.sequence == rendered and proof.sequence > 700,
                            tostring(proof and proof.sequence) .. ' vs ' .. tostring(rendered))
                        if view_transit then assert(proof.sequence < seq) end
                        assert(proof.epoch == epoch and proof.generation == gen1 and proof.lease == retirement.lease)
                        assert(proof.slot == 'cockpit' and proof.index == 2 and proof.game_time == tonumber(tostring(gt)))
                        assert(proof.actor == '0xca' and proof.zone == '0xdef'
                            and proof.code == 'TGT-002' and proof.sector_macro == 'sector_a')
                        assert(not ctrl:consume_transit(3, proof) and not ctrl:consume_transit(2, {}))
                        assert(ctrl:consume_transit(2, proof) and not ctrl:consume_transit(2, proof))
                        assert(not ctrl:retired_transit(2))
                    else
                        assert(not proof and not retirements[2])
                    end
                    assert(ctrl:retired_transit(3).slot == 'cockpit2')
                    ctrl:close()
                    assert(not ctrl:retired_transit(3))
                    return
                elseif fault_mode == 'view_loss' then
                    obs_matches = false
                    ctrl:view(nil, 1, 'cockpit')
                elseif fault_mode == 'cockpit_changed' then
                    cur_cockpit_actor = 999
                    ctrl:end_track(view, 1, gen1, 'cockpit')
                elseif fault_mode == 'code_changed' then
                    cur_target_code = 'BAD-999'
                    ctrl:end_track(view, 1, gen1, 'cockpit')
                elseif fault_mode == 'zone_changed' then
                    cur_target_zone = 777
                    ctrl:end_track(view, 1, gen1, 'cockpit')
                elseif fault_mode == 'zone_changed_during_lookup' then
                    change_zone_during_lookup = true
                    ctrl:end_track(view, 1, gen1, 'cockpit')
                elseif fault_mode == 'exclusive_lost' then
                    claims.by_actor['0xca'] = {slot = 'cockpit2', actor = '0xca'}
                    ctrl:end_track(view, 1, gen1, 'cockpit')
                elseif fault_mode == 'paused' then
                    is_paused = true
                    now = now + 0.05
                    ctrl:tick(now)
                end

                -- Model remains untouched (keeps coasting without broadened write authority),
                -- and reacquisition/samples on this closed uncertain slot are rejected!
                local sample_after_ok, sample_after_reason = push(1200, 60)
                local st_c = ctrl:slot_stats('cockpit')
                local saw_uncertain_event = false
                for _, ev in ipairs(events) do
                    if ev.kind == 'closed_uncertain' and ev.detail.reason == 'velocity_cleanup_uncertain' then
                        saw_uncertain_event = true
                    end
                end
                return {
                    writes_after = write_count - writes_before,
                    md_stops = md_stop_count,
                    closed = st_c.closed,
                    uncertain = st_c.velocity_cleanup_uncertain,
                    reason = st_c.velocity_uncertain_reason,
                    saw_uncertain_event = saw_uncertain_event,
                    vel_uncertain = vel_ctrl:cleanup_uncertain(),
                    native_vel_after = native_vel.z,
                    sample_after_ok = sample_after_ok,
                    sample_after_reason = sample_after_reason,
                }
            end

            local now_m = 10.0
            local raw_stops = 0
            local v_missing = velocity_mod.new({
                enabled = true, slot = 'cockpit', pinned = {epoch = epoch, issued_count = 10},
                own_index = 1, clock = function() return now_m end,
                register = function() return true end,
                issue = function(args)
                    if args.op == 'stop' then raw_stops = raw_stops + 1 end
                    return true
                end,
            })
            assert(v_missing:apply({
                epoch = epoch, index = 2, actor = '0xca', sector_macro = 'sector_a', code = 'TGT-002', generation = gen1,
            }, {x = 0, y = 0, z = 60}, nil, zone_hex))
            local ok_s, s_reason = v_missing:stop(nil)

            run_fault_case('post_write_transit')
            run_fault_case('view_transit')
            run_fault_case('refused_transit')
            return {
                view_loss = run_fault_case('view_loss'),
                cockpit_changed = run_fault_case('cockpit_changed'),
                code_changed = run_fault_case('code_changed'),
                zone_changed = run_fault_case('zone_changed'),
                zone_changed_during_lookup = run_fault_case('zone_changed_during_lookup'),
                exclusive_lost = run_fault_case('exclusive_lost'),
                paused = run_fault_case('paused'),
                missing_anchor = {
                    ok = ok_s, reason = s_reason, raw_stops = raw_stops,
                    uncertain = v_missing:cleanup_uncertain(),
                },
            }
        """)
        for case_name, expected_reason in (
            ('view_loss', 'anchor_observer_mismatch'),
            ('cockpit_changed', 'anchor_cockpit_changed'),
            ('code_changed', 'anchor_target_identity_changed'),
            ('zone_changed', 'anchor_target_zone_changed'),
            ('zone_changed_during_lookup', 'anchor_target_changed_before_write'),
            ('exclusive_lost', 'anchor_exclusive_binding_lost'),
            ('paused', 'anchor_guard_failed'),
        ):
            r = results[case_name]
            self.assertEqual(r['writes_after'], 0, f'{case_name} must not write SetObjectSectorPos')
            self.assertEqual(r['md_stops'], 0, f'{case_name} must not dispatch raw unanchored MD stop')
            self.assertTrue(r['closed'], f'{case_name} must seal slot closed')
            self.assertTrue(r['uncertain'], f'{case_name} must expose velocity_cleanup_uncertain')
            self.assertTrue(r['vel_uncertain'], f'{case_name} velocity adapter must retain uncertain cleanup')
            self.assertTrue(r['saw_uncertain_event'], f'{case_name} must emit closed_uncertain event')
            self.assertEqual(r['reason'], expected_reason)
            self.assertEqual(r['native_vel_after'], 60, f'{case_name} model continues coasting without unanchored write')
            self.assertFalse(r['sample_after_ok'], f'{case_name} must keep identity checks intact and reject reuse')
            self.assertEqual(r['sample_after_reason'], 'velocity_cleanup_uncertain')

        ma = results['missing_anchor']
        self.assertFalse(ma['ok'])
        self.assertEqual(ma['reason'], 'anchor_missing')
        self.assertEqual(ma['raw_stops'], 0)
        self.assertTrue(ma['uncertain'])

    def test_transit_retirement_serializes_lease_and_fences_uncertain_cleanup(self):
        self._run_lua(_VELOCITY_RECEIPT_FIXTURE + r"""
            local function exercise(mode, field, invalid)
                local now, issued, handler, settled = 10, {}, nil, nil
                local proofs = {}
                local v = velocity_mod.new({
                    enabled = true, slot = 'cockpit', pinned = {epoch = epoch, issued_count = 10},
                    trial_transit_retirement = mode ~= 'off', own_index = 1, clock = function() return now end,
                    retirements = proofs,
                    register = function(cb) handler = cb; return true end,
                    issue = function(args) issued[#issued + 1] = args; return true end,
                })
                local function apply()
                    local rate = {x = 0, y = 0, z = 60}
                    if mode ~= 'unknown' then rate.source_sequence = 918 end
                    return v:apply(bind1, rate, anchor_ok, zone_a)
                end
                assert(apply())
                local first = issued[1]
                handler(nil, set_reply(first.request, first.lease, 0, 0, 60, now))
                assert(v:acknowledged_velocity(bind1, zone_a))
                now = 10.1
                if mode == 'ordinary' then
                    assert(v:stop(anchor_ok, 'session_close') and issued[2].op == 'stop')
                    handler(nil, stop_reply(issued[2].request, first.lease, now))
                    assert(v:stats().confirmed_stops == 1 and not proofs[2])
                    return
                end
                if mode == 'pending' then
                    assert(v:apply(bind1, {x = 0, y = 0, z = 90}, anchor_ok, zone_a))
                    assert(#issued == 2 and issued[2].op == 'set')
                end
                local function missing_anchor()
                    if mode == 'guard' then return false, 'anchor_guard_failed' end
                    return false, 'anchor_observer_mismatch'
                end
                local ok = v:stop(missing_anchor, mode == 'wrong_reason' and 'speed_unsupported' or 'session_close')
                if mode == 'off' or mode == 'pending' or mode == 'wrong_reason' or mode == 'guard' then
                    assert(not ok and v:cleanup_uncertain() and not v:has_pending_stop(), mode)
                    assert(#issued == (mode == 'pending' and 2 or 1) and not apply(), mode)
                    return
                end
                local req = issued[2]
                assert(ok and v:has_pending_stop() and req.op == 'retire_transit' and req.lease == first.lease)
                assert(not proofs[2] and req.sequence == nil)
                v:on_pending_stops_settled(function(confirmed) settled = confirmed end)
                local allowed, why = apply()
                assert(not allowed and why == 'stop_pending' and #issued == 2 and settled == nil)
                local fields = {req.request, 'retired_transit', first.lease, '0xca', 'cockpit', 2,
                                epoch, gen1, '0x1af', mode == 'same_tick' and 10 or now}
                local valid = table.concat(fields, '|')
                handler(nil, valid:gsub('^%d+', '99999'))
                assert(v:has_pending_stop() and settled == nil)
                if field then fields[field] = invalid end
                if mode == 'timeout' then
                    now = now + 2
                    v:tick()
                elseif mode == 'refused' then
                    handler(nil, req.request .. '|refused|' .. first.lease .. '|ship')
                elseif mode == 'stopped' then
                    handler(nil, stop_reply(req.request, first.lease, now))
                else
                    handler(nil, table.concat(fields, '|'))
                end
                assert(not v:has_pending_stop() and v:stats().confirmed_stops == 0, mode)
                if mode == 'success' or mode == 'same_tick' or mode == 'unknown' then
                    assert(settled and not v:cleanup_uncertain() and v:stats().confirmed_transit_retirements == 1)
                    if mode == 'unknown' then assert(not proofs[2])
                    else assert(proofs[2].sequence == 918) end
                    assert(apply() and issued[3].lease > first.lease and not proofs[2])
                else
                    handler(nil, valid) -- late success cannot undo a fence
                    assert(settled == false and v:cleanup_uncertain() and not apply(), mode)
                    assert(#issued == 2 and v:stats().confirmed_transit_retirements == 0 and not proofs[2], mode)
                end
            end
            for _, mode in ipairs({'success', 'same_tick', 'unknown', 'ordinary', 'timeout', 'refused', 'stopped',
                                    'off', 'pending', 'wrong_reason', 'guard'}) do
                exercise(mode)
            end
            for field, invalid in pairs({[3] = 9999, [4] = '0xcb', [5] = 'cockpit2', [6] = 3,
                    [7] = gen1, [8] = epoch, [9] = 'no_highway', [10] = 9.99, [11] = 'extra'}) do
                exercise('invalid field ' .. field, field, invalid)
            end
        """)

    def test_delayed_receipt_fencing_stop_verification_and_pending_bounds(self):
        summary = self._run_lua(r"""
            local root = _ROOT .. '/src/authority/lua/'
            local velocity_mod = dofile(root .. 'company_cockpit_velocity.lua')
            local epoch = ('a'):rep(32)
            local gen1, gen2 = ('1'):rep(32), ('2'):rep(32)
            local zone_a, zone_b = '0x194', '0x195'
            local bind1 = {epoch = epoch, index = 2, actor = '0xca', sector_macro = 'sector_a', code = 'TGT-002', generation = gen1}
            local bind2 = {epoch = epoch, index = 2, actor = '0xca', sector_macro = 'sector_a', code = 'TGT-002', generation = gen2}

            local function anchor_ok(x, y, z, zone)
                return function()
                    return {x = x, y = y, z = z, yaw = 0, pitch = 0, roll = 0,
                            zone = zone or zone_a, actor = '0xca', sector_macro = 'sector_a'}
                end
            end

            local function set_reply(req, lease, actor, sector, zone, vx, vy, vz, gt)
                return ('%d|set|%d|%s|%s|%s|%.6f|0,0,1000|%.6f,%.6f,%.6f|1,0,0|0,1,0|0,0,1|%.6f,%.6f,%.6f'):format(
                    req, lease, actor, sector, zone, gt or 10.0, vx, vy, vz, vx, vy, vz)
            end

            local function stop_reply(req, lease, actor, sector, zone, x, y, z, vx, vy, vz)
                return ('%d|stopped|%d|%s|%s|%s|10.1|%.6f,%.6f,%.6f|%.6f,%.6f,%.6f|1,0,0|0,1,0|0,0,1|%.6f,%.6f,%.6f|0,0,60'):format(
                    req, lease, actor, sector, zone, x, y, z, vx, vy, vz, x, y, z)
            end

            -- A repeated simulation tick may omit only an unchanged, supported SET.
            -- An old receipt survives a lost command for diagnostics, never for coasting.
            local function check_coast_after_lost_set(next_speed)
                local now, issued, receive = 10, {}, nil
                local bridge = velocity_mod.new({
                    enabled = true, slot = 'cockpit', pinned = {epoch = epoch, issued_count = 10},
                    own_index = 1, clock = function() return now end, receipt_timeout = 1.0,
                    register = function(cb) receive = cb; return true end,
                    issue = function(args) issued[#issued + 1] = args; return true end,
                })
                local cruise = {x = 0, y = 0, z = 2499.9}
                local anchor = anchor_ok(0, 0, 1000)
                assert(bridge:apply(bind1, cruise, anchor, zone_a))
                local id, lease = issued[1].request, issued[1].lease
                receive(nil, set_reply(id, lease, '0xca', 'sector_a', zone_a, 0, 0, cruise.z, now))
                assert(bridge:can_coast(bind1, zone_a, id, cruise))
                assert(not bridge:can_coast(bind1, zone_b, id, cruise))
                assert(not bridge:can_coast(bind2, zone_a, id, cruise))
                assert(not bridge:can_coast(bind1, zone_a, id, {x=0, y=0, z=2500.1}))
                assert(not bridge:can_coast(bind1, zone_a, id, {x=0, y=0, z=2499.9, arrival_source_speed=2501}))
                now = now + .2
                assert(bridge:apply(bind1, {x=0, y=0, z=next_speed}, anchor, zone_a))
                assert(#issued == 2 and not bridge:can_coast(bind1, zone_a, id, cruise))
                now = now + 1.5
                bridge:tick()
                assert(bridge:stats().pending_count == 0)
                assert(not bridge:can_coast(bind1, zone_a, id, cruise))
                -- A later retry at the original rate also needs its own receipt.
                -- A rate comparison alone would accept the old confirmation here.
                assert(bridge:apply(bind1, cruise, anchor, zone_a))
                assert(#issued == 3)
                now = now + 1.5
                bridge:tick()
                assert(bridge:stats().pending_count == 0)
                assert(bridge:acknowledged_velocity(bind1, zone_a).request == id)
                assert(not bridge:can_coast(bind1, zone_a, id, cruise))
            end
            check_coast_after_lost_set(0)
            check_coast_after_lost_set(800)

            -- 1. Pending STOP serializes new dispatches, and delayed set/stop receipts are fenced!
            local now = 10.0
            local issued, handler = {}, nil
            local v = velocity_mod.new({
                enabled = true, slot = 'cockpit', pinned = {epoch = epoch, issued_count = 10},
                own_index = 1, clock = function() return now end,
                register = function(cb) handler = cb; return true end,
                issue = function(args) issued[#issued + 1] = args; return true end,
            })
            assert(v:apply(bind1, {x = 0, y = 0, z = 60}, anchor_ok(0, 0, 1000), zone_a))
            local req1, lease1 = issued[1].request, issued[1].lease
            now = now + 0.1
            assert(v:stop(anchor_ok(0, 0, 1006)))
            local req2 = issued[2].request
            assert(v:has_pending_stop() == true)
            now = now + 0.1
            -- While lease1 STOP is unacknowledged, a new apply on this slot MUST refuse with 'stop_pending'.
            local ok_during_stop, why_during_stop = v:apply(bind2, {x = 0, y = 0, z = 40}, anchor_ok(0, 0, 1006), zone_a)
            assert(ok_during_stop == false and why_during_stop == 'stop_pending')
            assert(#issued == 2)

            -- Once lease1 STOP is confirmed cleanly, lease2 can dispatch cleanly.
            handler(nil, stop_reply(req2, lease1, '0xca', 'sector_a', zone_a, 0, 0, 1006, 0, 0, 0))
            assert(v:has_pending_stop() == false)
            assert(v:cleanup_uncertain() == false)
            assert(v:stats().confirmed_stops == 1)

            assert(v:apply(bind2, {x = 0, y = 0, z = 40}, anchor_ok(0, 0, 1006), zone_a))
            local req3, lease2 = issued[3].request, issued[3].lease
            assert(lease2 > lease1)
            handler(nil, set_reply(req3, lease2, '0xca', 'sector_a', zone_a, 0, 0, 40, 10.2))
            local ack_gen2 = v:acknowledged_velocity(bind2, zone_a)
            assert(ack_gen2 and ack_gen2.z == 40 and ack_gen2.game_time == 10.2 and ack_gen2.request == req3)

            -- Delayed set receipt from lease1 arriving after lease2 is active MUST be fenced!
            handler(nil, set_reply(req1, lease1, '0xca', 'sector_a', zone_a, 0, 0, 60, 10.0))
            local ack_after_late_set = v:acknowledged_velocity(bind2, zone_a)
            assert(ack_after_late_set and ack_after_late_set.z == 40)
            assert(v:cleanup_uncertain() == false)

            now = now + 0.1
            assert(v:stop(anchor_ok(0, 0, 1010)))
            local req4 = issued[4].request
            handler(nil, stop_reply(req4, lease2, '0xca', 'sector_a', zone_a, 0, 0, 1010, 0, 0, 0))
            assert(v:cleanup_uncertain() == false)
            assert(v:stats().confirmed_stops == 2)
            assert(v:stats().fenced_receipts == 1)

            -- 2. Stop receipt validation failures MUST refuse to confirm and retain explicit uncertainty.
            local function test_bad_stop(mode)
                local t = 20.0
                local q, h = {}, nil
                local vc = velocity_mod.new({
                    enabled = true, slot = 'cockpit', pinned = {epoch = epoch, issued_count = 10},
                    own_index = 1, clock = function() return t end,
                    receipt_timeout = 1.0,
                    register = function(cb) h = cb; return true end,
                    issue = function(args) q[#q + 1] = args; return true end,
                })
                assert(vc:apply(bind1, {x = 0, y = 0, z = 60}, anchor_ok(0, 0, 1000), zone_a))
                h(nil, set_reply(q[1].request, q[1].lease, '0xca', 'sector_a', zone_a, 0, 0, 60))
                t = t + 0.1
                assert(vc:stop(anchor_ok(0, 0, 1006)))
                local sr, sl = q[2].request, q[2].lease
                if mode == 'wrong_actor' then
                    h(nil, stop_reply(sr, sl, '0xdead', 'sector_a', zone_a, 0, 0, 1006, 0, 0, 0))
                elseif mode == 'wrong_zone' then
                    h(nil, stop_reply(sr, sl, '0xca', 'sector_a', zone_b, 0, 0, 1006, 0, 0, 0))
                elseif mode == 'nonzero_speed' then
                    h(nil, stop_reply(sr, sl, '0xca', 'sector_a', zone_a, 0, 0, 1006, 0, 0, 1.5))
                elseif mode == 'refused' then
                    h(nil, ('%d|refused|%d'):format(sr, sl))
                elseif mode == 'timeout' then
                    t = t + 1.5
                    vc:tick()
                elseif mode == 'late_set_after_stop' then
                    local q2, h2 = {}, nil
                    local t2 = 30.0
                    local vc2 = velocity_mod.new({
                        enabled = true, slot = 'cockpit', pinned = {epoch = epoch, issued_count = 10},
                        own_index = 1, clock = function() return t2 end,
                        register = function(cb) h2 = cb; return true end,
                        issue = function(args) q2[#q2 + 1] = args; return true end,
                    })
                    assert(vc2:apply(bind1, {x = 0, y = 0, z = 60}, anchor_ok(0, 0, 1000), zone_a))
                    t2 = t2 + 0.1
                    assert(vc2:stop(anchor_ok(0, 0, 1006)))
                    h2(nil, stop_reply(q2[2].request, q2[2].lease, '0xca', 'sector_a', zone_a, 0, 0, 1006, 0, 0, 0))
                    assert(vc2:cleanup_uncertain() == false)
                    h2(nil, set_reply(q2[1].request, q2[1].lease, '0xca', 'sector_a', zone_a, 0, 0, 60))
                    local u2, r2 = vc2:cleanup_uncertain()
                    return {uncertain = u2, reason = r2, confirmed = vc2:stats().confirmed_stops}
                end
                local u, r = vc:cleanup_uncertain()
                return {uncertain = u, reason = r, confirmed = vc:stats().confirmed_stops}
            end

            -- 3. Bounded pending receipts: never exceeds max_pending and prunes on timeout.
            local tb = 40.0
            local qb = {}
            local vb = velocity_mod.new({
                enabled = true, slot = 'cockpit', pinned = {epoch = epoch, issued_count = 10},
                own_index = 1, clock = function() return tb end,
                max_pending = 8, receipt_timeout = 1.0,
                register = function() return true end,
                issue = function(args) qb[#qb + 1] = args; return true end,
            })
            local peak_pending = 0
            for k = 1, 25 do
                tb = tb + 0.06
                vb:apply(bind1, {x = 0, y = 0, z = 10 + k * 5}, anchor_ok(0, 0, 1000), zone_a)
                local pcount = vb:stats().pending_count
                if pcount > peak_pending then peak_pending = pcount end
            end
            tb = tb + 2.0
            vb:tick()
            local after_prune = vb:stats().pending_count

            return {
                fenced_ok = true,
                wrong_actor = test_bad_stop('wrong_actor'),
                wrong_zone = test_bad_stop('wrong_zone'),
                nonzero_speed = test_bad_stop('nonzero_speed'),
                refused = test_bad_stop('refused'),
                timeout = test_bad_stop('timeout'),
                late_set_after_stop = test_bad_stop('late_set_after_stop'),
                peak_pending = peak_pending,
                after_prune = after_prune,
            }
        """)
        self.assertTrue(summary['fenced_ok'])
        for mode, expected_reason in (
            ('wrong_actor', 'stop_target_mismatch'),
            ('wrong_zone', 'stop_zone_mismatch'),
            ('nonzero_speed', 'stop_speed_nonzero'),
            ('refused', 'stop_refused'),
            ('timeout', 'stop_receipt_timeout'),
            ('late_set_after_stop', 'late_set_after_stop'),
        ):
            r = summary[mode]
            self.assertTrue(r['uncertain'], f'{mode} must retain explicit uncertain outcome')
            self.assertEqual(r['reason'], expected_reason)
            if mode != 'late_set_after_stop':
                self.assertEqual(r['confirmed'], 0, f'{mode} must not acknowledge stop')
        self.assertLessEqual(summary['peak_pending'], 8)
        self.assertEqual(summary['after_prune'], 0)

    def test_stationary_captain_releases_md_slot_before_reacquiring_after_a_gap(self):
        self._run_lua(_VELOCITY_RECEIPT_FIXTURE + r"""
            local now, handler, slot_lease = 10, nil, nil
            local commands = {}
            bind1.idle_captain = 71
            local bridge = velocity_mod.new({
                enabled = true, slot = 'cockpit', pinned = {epoch = epoch, issued_count = 10},
                own_index = 1, clock = function() return now end,
                register = function(cb) handler = cb; return true end,
                issue = function(command)
                    assert(command.captain == '0x47')
                    assert(not slot_lease or slot_lease == command.lease, 'MD still owns the previous lease')
                    -- The MD cue retains its assignment after SET, even at zero.
                    if command.op == 'set' then slot_lease = command.lease end
                    commands[#commands + 1] = command
                    return true
                end,
            })
            local function apply(speed)
                return bridge:apply(bind1, {x=0, y=0, z=speed}, anchor_ok, zone_a, '0x47')
            end
            assert(apply(100))
            local first = commands[1]
            handler(nil, set_reply(first.request, first.lease, 0, 0, 100, now))
            now = now + .15
            assert(apply(0))
            handler(nil, set_reply(commands[2].request, first.lease, 0, 0, 0, now))
            assert(not bridge:stats().possible_motion and slot_lease == first.lease)
            now = now + 5.054
            assert(bridge:stop(anchor_ok, 'session_close'))
            local stop = commands[3]
            assert(stop and stop.op == 'stop' and stop.lease == first.lease, 'missing idle lease release')
            local applied, reason = apply(100)
            assert(not applied and reason == 'stop_pending' and #commands == 3)
            slot_lease = nil
            handler(nil, stop_reply(stop.request, stop.lease, now))
            assert(not bridge:cleanup_uncertain() and bridge:stats().confirmed_stops == 1)
            assert(apply(100))
            local next_set = commands[4]
            assert(next_set.lease > first.lease and next_set.lease == slot_lease)
            handler(nil, set_reply(next_set.request, next_set.lease, 0, 0, 100, now))
            -- Three SET receipts and the lease-closing STOP.
            assert(bridge:stats().receipts == 4 and not bridge:cleanup_uncertain())
        """)

    def test_possible_motion_preserved_across_refused_missing_and_delayed_zero_replies(self):
        summary = self._run_lua(_VELOCITY_RECEIPT_FIXTURE + r"""
            local function run_case(mode)
                local now = 10.0
                local issued, handler = {}, nil
                local engine_vel = 0
                local anchor_calls = 0
                local vc = velocity_mod.new({
                    enabled = true, slot = 'cockpit', pinned = {epoch = epoch, issued_count = 10},
                    own_index = 1, clock = function() return now end,
                    receipt_timeout = 1.0,
                    register = function(cb) handler = cb; return true end,
                    issue = function(args)
                        issued[#issued + 1] = args
                        if args.op == 'set' and args.vz == 100 then
                            -- Physical engine actually applied 100 m/s, even though its receipt will be lost!
                            engine_vel = 100
                        elseif args.op == 'set' and args.vz == 80 then
                            engine_vel = 80
                        elseif args.op == 'stop' then
                            engine_vel = 0
                        end
                        return true
                    end,
                })
                local function anchored()
                    anchor_calls = anchor_calls + 1
                    return anchor_ok()
                end

                -- 1. Dispatch 100 m/s; engine applies it, receipt is LOST (never delivered).
                assert(vc:apply(bind1, {x = 0, y = 0, z = 100}, anchored, zone_a))
                local req_100, lease1 = issued[1].request, issued[1].lease

                -- 2. Dispatch ordinary 0 m/s set (must NOT clear possible_motion before MD confirms!).
                now = now + 0.1
                assert(vc:apply(bind1, {x = 0, y = 0, z = 0}, anchored, zone_a))
                local req_0 = issued[2].request
                assert(vc:stats().possible_motion == true)

                if mode == 'refused_zero' then
                    -- Zero set is explicitly refused by MD.
                    handler(nil, ('%d|refused|%d|op'):format(req_0, lease1))
                    -- First 100 m/s receipt expires; pending_count drops to 0 and acked_velocity is nil!
                    now = now + 1.5
                    vc:tick()
                    assert(vc:stats().pending_count == 0 and vc:stats().acked_velocity == nil)
                    assert(vc:stats().possible_motion == true)
                    local ok_s, res_s = vc:stop(anchored, 'test_refused_zero')
                    assert(ok_s and res_s == 'stop_dispatched:test_refused_zero')
                    local stop_req = issued[#issued].request
                    handler(nil, stop_reply(stop_req, lease1, now))
                    return {
                        stop_res = res_s, engine_vel = engine_vel, anchor_calls = anchor_calls,
                        stops = vc:stats().stops, confirmed_stops = vc:stats().confirmed_stops,
                        uncertain = vc:cleanup_uncertain(),
                    }
                elseif mode == 'missing_zero' then
                    -- Neither 100 m/s nor 0 m/s receipt ever arrives; both expire!
                    now = now + 1.5
                    vc:tick()
                    assert(vc:stats().pending_count == 0 and vc:stats().acked_velocity == nil)
                    assert(vc:stats().possible_motion == true)
                    local ok_s, res_s = vc:stop(anchored, 'test_missing_zero')
                    assert(ok_s and res_s == 'stop_dispatched:test_missing_zero')
                    local stop_req = issued[#issued].request
                    handler(nil, stop_reply(stop_req, lease1, now))
                    return {
                        stop_res = res_s, engine_vel = engine_vel, anchor_calls = anchor_calls,
                        stops = vc:stats().stops, confirmed_stops = vc:stats().confirmed_stops,
                        uncertain = vc:cleanup_uncertain(),
                    }
                elseif mode == 'delayed_zero_stop_first' then
                    -- First 100 m/s receipt expires while 0 m/s receipt is still delayed; stop() runs first!
                    now = now + 0.95
                    vc:tick()
                    local ok_s, res_s = vc:stop(anchored, 'test_delayed_stop_first')
                    assert(ok_s and res_s == 'stop_dispatched:test_delayed_stop_first')
                    local stop_req = issued[#issued].request
                    handler(nil, stop_reply(stop_req, lease1, now))
                    -- Delayed zero reply arrives AFTER confirmed stop: must be fenced cleanly, NOT uncertain!
                    handler(nil, set_reply(req_0, lease1, 0, 0, 0, now))
                    return {
                        stop_res = res_s, engine_vel = engine_vel, anchor_calls = anchor_calls,
                        stops = vc:stats().stops, confirmed_stops = vc:stats().confirmed_stops,
                        fenced = vc:stats().fenced_receipts, uncertain = vc:cleanup_uncertain(),
                    }
                elseif mode == 'delayed_zero_confirmed_before_stop' then
                    -- First 100 m/s receipt expires; then delayed matching near-zero receipt arrives!
                    now = now + 0.95
                    vc:tick()
                    engine_vel = 0
                    handler(nil, set_reply(req_0, lease1, 0, 0, 0, now))
                    assert(vc:stats().possible_motion == false)
                    local ok_s, res_s = vc:stop(anchored, 'test_confirmed_zero')
                    return {
                        stop_res = res_s, engine_vel = engine_vel, anchor_calls = anchor_calls,
                        stops = vc:stats().stops, confirmed_stops = vc:stats().confirmed_stops,
                        uncertain = vc:cleanup_uncertain(),
                    }
                elseif mode == 'delayed_zero_superseded_by_newer_nonzero' then
                    -- Newer 80 m/s set is dispatched BEFORE delayed 0 m/s receipt arrives!
                    now = now + 0.1
                    assert(vc:apply(bind1, {x = 0, y = 0, z = 80}, anchored, zone_a))
                    -- Older delayed 0 m/s receipt arrives now: request < last_nonzero_request -> MUST NOT clear possible_motion!
                    handler(nil, set_reply(req_0, lease1, 0, 0, 0, now))
                    assert(vc:stats().possible_motion == true)
                    now = now + 1.5
                    vc:tick()
                    assert(vc:stats().possible_motion == true)
                    local ok_s, res_s = vc:stop(anchored, 'test_superseded_zero')
                    assert(ok_s and res_s == 'stop_dispatched:test_superseded_zero')
                    handler(nil, stop_reply(issued[#issued].request, lease1, now))
                    return {
                        stop_res = res_s, engine_vel = engine_vel, anchor_calls = anchor_calls,
                        stops = vc:stats().stops, confirmed_stops = vc:stats().confirmed_stops,
                        uncertain = vc:cleanup_uncertain(),
                    }
                elseif mode == 'zero_reply_reports_nonzero_speed' then
                    -- Zero set reply reports actual speed 100 m/s -> rejected, possible_motion stays true!
                    handler(nil, set_reply(req_0, lease1, 0, 0, 100, now))
                    now = now + 1.5
                    vc:tick()
                    assert(vc:stats().possible_motion == true)
                    local ok_s, res_s = vc:stop(anchored, 'test_bad_zero_speed')
                    assert(ok_s and res_s == 'stop_dispatched:test_bad_zero_speed')
                    handler(nil, stop_reply(issued[#issued].request, lease1, now))
                    return {
                        stop_res = res_s, engine_vel = engine_vel, anchor_calls = anchor_calls,
                        stops = vc:stats().stops, confirmed_stops = vc:stats().confirmed_stops,
                        uncertain = vc:cleanup_uncertain(),
                    }
                end
            end

            return {
                refused_zero = run_case('refused_zero'),
                missing_zero = run_case('missing_zero'),
                delayed_zero_stop_first = run_case('delayed_zero_stop_first'),
                delayed_zero_confirmed_before_stop = run_case('delayed_zero_confirmed_before_stop'),
                delayed_zero_superseded_by_newer_nonzero = run_case('delayed_zero_superseded_by_newer_nonzero'),
                zero_reply_reports_nonzero_speed = run_case('zero_reply_reports_nonzero_speed'),
            }
        """)
        for key in (
            'refused_zero',
            'missing_zero',
            'delayed_zero_stop_first',
            'delayed_zero_superseded_by_newer_nonzero',
            'zero_reply_reports_nonzero_speed',
        ):
            r = summary[key]
            self.assertTrue(r['stop_res'].startswith('stop_dispatched:'), f'{key}: {r}')
            self.assertEqual(r['engine_vel'], 0, f'{key} must zero engine velocity')
            self.assertEqual(r['anchor_calls'], 1, f'{key} must anchor before stop')
            self.assertEqual(r['stops'], 1)
            self.assertEqual(r['confirmed_stops'], 1)
            self.assertFalse(r['uncertain'])

        cz = summary['delayed_zero_confirmed_before_stop']
        self.assertEqual(cz['stop_res'], 'already_stopped')
        self.assertEqual(cz['anchor_calls'], 0)
        self.assertEqual(cz['stops'], 0)
        self.assertFalse(cz['uncertain'])
        self.assertEqual(summary['delayed_zero_stop_first']['fenced'], 1)

    def test_transition_interval_unconfirmed_when_physical_duration_unestablished(self):
        summary = self._run_lua(r"""
            local root = _ROOT .. '/src/authority/lua/'
            X4LAN_MOTION_BUFFER = dofile(root .. 'motion_buffer.lua')
            dofile(root .. 'motion_playback.lua')
            local hull = dofile(root .. 'company_hull_playback.lua')
            local velocity_mod = dofile(root .. 'company_cockpit_velocity.lua')

            local epoch = ('a'):rep(32)
            local gen1 = ('1'):rep(32)
            local zone_a = '0x194'
            local binding = {slot = 'cockpit', serial = 1, epoch = epoch,
                sector_macro = 'sector_a', index = 2, actor = '0xca', code = 'TGT-002', generation = gen1}

            local function set_reply(req, lease, vz, gt)
                return ('%d|set|%d|0xca|sector_a|%s|%.6f|0,0,1000|0,0,%.6f|1,0,0|0,1,0|0,0,1|0,0,%.6f'):format(
                    req, lease, zone_a, gt, vz, vz)
            end

            local function run_repro(continuous_mode)
                local now, gt = 10.0, 50.0
                local actual = {x = 0, y = 0, z = 1000, yaw = 0, pitch = 0, roll = 0}
                local issued, handler = {}, nil
                local records, faults = {}, {}
                local vbridge = velocity_mod.new({
                    enabled = true, slot = 'cockpit', pinned = {epoch = epoch, issued_count = 10},
                    own_index = 1, clock = function() return now end,
                    register = function(cb) handler = cb; return true end,
                    issue = function(args) issued[#issued + 1] = args; return true end,
                })
                local ctrl = hull.new({
                    enabled = true, own_index = 1, binding = binding, velocity_steps = true,
                    continuous_playback = continuous_mode, native_velocity = true, sample_version = 4,
                    acknowledged_velocity = function() return vbridge:acknowledged_velocity(binding, zone_a) end,
                    clock = function() return now end, game = function() return gt end,
                    paused = function() return false end, guard = function() return true end,
                    read = function() return {x = actual.x, y = actual.y, z = actual.z, yaw = 0, pitch = 0, roll = 0} end,
                    write = function(_, pose, _, _, _, vel)
                        actual = {x = pose.x, y = pose.y, z = pose.z, yaw = 0, pitch = 0, roll = 0}
                        if vel then vbridge:apply(binding, vel, nil, zone_a) end
                        return true
                    end,
                    record = function(ev)
                        if ev.kind == 'readback' or ev.kind == 'position_deviation' then
                            records[#records + 1] = ev
                        end
                        return true
                    end,
                    fault = function(reason) faults[#faults + 1] = reason end,
                })

                -- Push initial pair spanning INTERPOLATION_DELAY (0.15 s) so the first write at gt = 50.0
                -- renders interpolated 100 m/s motion and dispatches set(100) with no prior acked rate.
                assert(ctrl:push(binding, {
                    version = 4, epoch = epoch, index = 2, generation = gen1, sector_macro = 'sector_a',
                    sequence = 1, source_time = 49.80, capture_time = 10.00,
                    x = 0, y = 0, z = 1000, real_velocity = {x = 0, y = 0, z = 100},
                    attitude = {yaw = 0, pitch = 0, roll = 0},
                }, 10.00))
                if continuous_mode then
                    now, gt = 10.00, 49.80
                    assert(ctrl:tick())
                    assert(#issued == 0)
                end
                now, gt = 10.20, 50.00
                assert(ctrl:push(binding, {
                    version = 4, epoch = epoch, index = 2, generation = gen1, sector_macro = 'sector_a',
                    sequence = 2, source_time = 50.00, capture_time = 10.20,
                    x = 0, y = 0, z = 1020, real_velocity = {x = 0, y = 0, z = 100},
                    attitude = {yaw = 0, pitch = 0, roll = 0},
                }, 10.20))
                assert(ctrl:tick())
                assert(#issued == 1)
                assert(vbridge:acknowledged_velocity(binding, zone_a) == nil)

                -- Advance 0.2 game seconds to gt = 50.2, inject a 20 m offset, AND stamp the FIRST
                -- 100 m/s native receipt AT gt = 50.2 right before position readback!
                now, gt = 10.40, 50.20
                actual.z = actual.z + 20.0
                handler(nil, set_reply(issued[1].request, issued[1].lease, 100, 50.20))
                local ack1 = vbridge:acknowledged_velocity(binding, zone_a)
                assert(ack1 and ack1.z == 100 and ack1.game_time == 50.20 and ack1.request == issued[1].request)

                ctrl:tick()
                local first_ev = records[1]

                if not continuous_mode then
                    return {
                        records = #records,
                        first_kind = first_ev and first_ev.kind or nil,
                        fault = faults[1],
                        ack_game_time = ack1.game_time,
                    }
                end

                -- In continuous mode: first transition interval MUST be unconfirmed ('position_deviation',
                -- error == 20 m, applied_velocity == nil), and slot stays alive!
                -- Subsequent stable frame at gt = 50.40 MUST confirm cleanly because 100 m/s was already
                -- independently acknowledged at gt = 50.20 <= t_w!
                assert(ctrl:push(binding, {
                    version = 4, epoch = epoch, index = 2, generation = gen1, sector_macro = 'sector_a',
                    sequence = 3, source_time = 50.20, capture_time = 10.40,
                    x = 0, y = 0, z = 1040, real_velocity = {x = 0, y = 0, z = 100},
                    attitude = {yaw = 0, pitch = 0, roll = 0},
                }, 10.40))
                now, gt = 10.60, 50.40
                actual.z = actual.z + 20.0 -- Genuine 100 m/s * 0.2 s established physical motion!
                assert(ctrl:tick())
                local second_ev = records[2]

                -- Next, test an unproved large mid-interval jump (100 -> 250 m/s over 0.2 s -> 30 m span)
                -- MUST ALSO stay unconfirmed even if actual lands inside [20 m, 50 m]!
                assert(ctrl:push(binding, {
                    version = 4, epoch = epoch, index = 2, generation = gen1, sector_macro = 'sector_a',
                    sequence = 4, source_time = 50.40, capture_time = 10.60,
                    x = 0, y = 0, z = 1090, real_velocity = {x = 0, y = 0, z = 250},
                    attitude = {yaw = 0, pitch = 0, roll = 0},
                }, 10.60))
                now, gt = 10.65, 50.45
                actual.z = actual.z + 5.0 -- 100 m/s * 0.05 s (stable!)
                assert(ctrl:tick())
                -- That tick dispatched set(250). Now jump gt by 0.2 s, stamp set(250) AT 50.65,
                -- and inject an arbitrary 35 m offset (midpoint of [20 m, 50 m])!
                now, gt = 10.85, 50.65
                actual.z = actual.z + 35.0
                handler(nil, set_reply(issued[#issued].request, issued[#issued].lease, 250, 50.65))
                assert(ctrl:tick())
                local jump_ev = records[#records]

                -- Following stable 250 m/s frame (gt 50.65 -> 50.85, +50 m) MUST confirm cleanly!
                assert(ctrl:push(binding, {
                    version = 4, epoch = epoch, index = 2, generation = gen1, sector_macro = 'sector_a',
                    sequence = 5, source_time = 50.65, capture_time = 10.85,
                    x = 0, y = 0, z = 1140, real_velocity = {x = 0, y = 0, z = 250},
                    attitude = {yaw = 0, pitch = 0, roll = 0},
                }, 10.85))
                now, gt = 11.05, 50.85
                actual.z = actual.z + 50.0
                assert(ctrl:tick())
                local stable_after_jump = records[#records]

                return {
                    first_kind = first_ev.kind,
                    first_error = first_ev.error,
                    first_credited = first_ev.applied_velocity ~= nil,
                    second_kind = second_ev.kind,
                    second_error = second_ev.error,
                    second_credited_z = second_ev.applied_velocity and second_ev.applied_velocity.z or nil,
                    jump_kind = jump_ev.kind,
                    jump_credited = jump_ev.applied_velocity ~= nil,
                    stable_after_jump_kind = stable_after_jump.kind,
                    stable_after_jump_error = stable_after_jump.error,
                    stable_after_jump_z = stable_after_jump.applied_velocity and stable_after_jump.applied_velocity.z or nil,
                    faults = #faults,
                }
            end

            return {
                continuous = run_repro(true),
                standard = run_repro(false),
            }
        """)
        c = summary['continuous']
        self.assertEqual(c['first_kind'], 'position_deviation')
        self.assertAlmostEqual(c['first_error'], 20.0, delta=0.05)
        self.assertFalse(c['first_credited'])
        self.assertEqual(c['second_kind'], 'readback')
        self.assertAlmostEqual(c['second_error'], 0.0, delta=1e-6)
        self.assertAlmostEqual(c['second_credited_z'], 100.0, delta=1e-6)
        self.assertEqual(c['jump_kind'], 'position_deviation')
        self.assertFalse(c['jump_credited'])
        self.assertEqual(c['stable_after_jump_kind'], 'readback')
        self.assertAlmostEqual(c['stable_after_jump_error'], 0.0, delta=1e-6)
        self.assertAlmostEqual(c['stable_after_jump_z'], 250.0, delta=1e-6)
        self.assertEqual(c['faults'], 0)

        s = summary['standard']
        self.assertEqual(s['records'], 0)
        self.assertEqual(s['fault'], 'readback_out_of_bounds')
        self.assertAlmostEqual(s['ack_game_time'], 50.2, delta=1e-6)

    def test_control_loss_reuses_slot_and_cross_zone_write_is_not_dispatched(self):
        summary = self._run_lua(r"""
            local root = _ROOT .. '/src/authority/lua/'
            X4LAN_MOTION_BUFFER = dofile(root .. 'motion_buffer.lua')
            dofile(root .. 'motion_playback.lua')
            dofile(root .. 'company_hull_playback.lua')
            local native = dofile(root .. 'company_hull_playback_x4.lua')
            local velocity_mod = dofile(root .. 'company_cockpit_velocity.lua')
            local cockpit = dofile(root .. 'company_cockpit_playback.lua')
            local stream_mod = dofile(root .. 'company_observer_stream.lua')

            local epoch = ('a'):rep(32)
            local gen1, gen2 = ('1'):rep(32), ('2'):rep(32)
            local prefix = 'C|lease123|localgen|'
            local own_actor, target_actor, sector_id, zone_a, zone_b = 101, 202, 303, 404, 405
            local zone_a_hex, zone_b_hex = ('0x%x'):format(zone_a), ('0x%x'):format(zone_b)

            -- Part A: Actual control-loss roster (73174762 bundled roster + 9ced39e8 pre-dispatch refusal)
            -- while moving with active velocity -> clean guarded stop, confirmed zero, slot REUSABLE for gen2!
            local now, gt = 10.0, 50.0
            local rostered = false
            local pose = {x = 0, y = 0, z = 1000, yaw = 0, pitch = 0, roll = 0}
            local last_set = {x = 0, y = 0, z = 1000}
            local native_vel = {x = 0, y = 0, z = 0}
            local md_active, md_lease, md_stopped = nil, 0, 0
            local md_queue, md_handler = {}, nil
            local packets, events, faults = {}, {}, {}
            local observed = {epoch = epoch, index = 2, actor = '0xca', code = 'TGT-002', sector_macro = 'sector_a'}

            local reader = {
                tick = function() return observed end,
                matches = function(_, ep, sec, idx, act, code)
                    return ep == epoch and sec == 'sector_a' and idx == 2 and act == '0xca' and code == 'TGT-002'
                end,
                is_active_pilot = function(_, idx) return rostered and idx == 2 end,
                close = function() end,
            }
            local vel_ctrl = velocity_mod.new({
                enabled = true, slot = 'cockpit', pinned = {epoch = epoch, issued_count = 10},
                own_index = 1, clock = function() return now end,
                register = function(cb) md_handler = cb; return true end,
                issue = function(args) md_queue[#md_queue + 1] = args; return true end,
            })
            local adapter = native.new({
                enabled = true, pinned = {epoch = epoch, issued_count = 10}, own_index = 1,
                observer = reader, guard = function() return true end, velocity = vel_ctrl,
            }, {
                cockpit = function() return {actor = own_actor, sector = sector_id, zone = zone_a} end,
                target = function() return {actor = target_actor, sector = sector_id, zone = zone_a, sector_macro = 'sector_a', code = 'TGT-002'} end,
                read = function() return {x = pose.x, y = pose.y, z = pose.z, yaw = 0, pitch = 0, roll = 0} end,
                write = function(_, _, p)
                    pose = {x = p.x, y = p.y, z = p.z, yaw = p.yaw, pitch = p.pitch, roll = p.roll}
                    last_set = {x = p.x, y = p.y, z = p.z}
                    return true
                end,
                destination_zone = function() return zone_a end,
                within_radar = function() return true end,
            })
            local playback = cockpit.new({
                enabled = true, own_index = 1, adapter = adapter,
                continuous_playback = true, native_velocity = true, allow_reacquire_align = true,
                clock = function() return now end, game = function() return gt end,
                paused = function() return false end, record = function() return true end,
                fault = function(r) faults[#faults + 1] = r end,
                on_event = function(kind) events[kind] = (events[kind] or 0) + 1 end,
            })
            local stream = stream_mod.new({
                cockpit = reader, map = {tick = function() end, close = function() end},
            }, epoch, {
                send = function() return true end,
                receive = function() return table.remove(packets, 1) end,
            }, prefix, function() return now end, playback, {
                set_pilot_roster = function(_, indices) rostered = (indices[1] == 2); return true end,
            })

            local function step(dt)
                now, gt = now + dt, gt + dt
                pose.z = pose.z + native_vel.z * dt
                local q = md_queue
                md_queue = {}
                for _, args in ipairs(q) do
                    if args.op == 'set' and args.lease > md_stopped and (md_active == nil or md_lease == args.lease) then
                        native_vel = {x = args.vx, y = args.vy, z = args.vz}
                        md_active, md_lease = target_actor, args.lease
                        md_handler(nil, ('%d|set|%d|0xca|sector_a|%s|%.6f|%.6f,%.6f,%.6f|%.6f,%.6f,%.6f|1,0,0|0,1,0|0,0,1|%.6f,%.6f,%.6f'):format(
                            args.request, args.lease, zone_a_hex, gt, pose.x, pose.y, pose.z,
                            args.vx, args.vy, args.vz, args.vx, args.vy, args.vz))
                    elseif args.op == 'stop' and md_active == target_actor and md_lease == args.lease then
                        local b = {x = pose.x, y = pose.y, z = pose.z}
                        pose.x, pose.y, pose.z = last_set.x, last_set.y, last_set.z
                        native_vel = {x = 0, y = 0, z = 0}
                        md_active, md_stopped = nil, args.lease
                        md_handler(nil, ('%d|stopped|%d|0xca|sector_a|%s|%.6f|%.6f,%.6f,%.6f|0,0,0|1,0,0|0,1,0|0,0,1|%.6f,%.6f,%.6f|0,0,60'):format(
                            args.request, args.lease, zone_a_hex, gt, pose.x, pose.y, pose.z, b.x, b.y, b.z))
                    else
                        md_handler(nil, ('%d|refused|%d|op'):format(args.request, args.lease))
                    end
                end
                stream:tick(true)
            end

            -- Establish serial 1 view, then stream gen1 with bundled @roster|1|2 at 60 m/s!
            step(0.05)
            local z = 1000.0
            for seq = 1, 8 do
                z = z + 6.0
                packets[#packets + 1] = prefix .. table.concat({
                    'REMOTE4', 'cockpit', 1, epoch, 2, gen1, seq, 'sector_a',
                    0, 0, z, 0, 0, 60, gt, now, now, 0, 0, 0,
                }, '|') .. '|@roster|1|2'
                step(0.05); step(0.05)
            end
            assert(rostered == true and native_vel.z == 60)

            -- Control-loss roster update (drops pilot 2, NO END packet): must stop immediately via
            -- pre-dispatch refusal, anchor + zero native velocity, and leave slot REUSABLE!
            packets[#packets + 1] = prefix .. 'ROSTER|' .. epoch .. '|2'
            step(0.05)
            step(0.05)
            local closs_vel = native_vel.z
            local closs_stats = playback:stats()
            local closs_stops = vel_ctrl:stats().confirmed_stops
            local pos_stopped = pose.z
            for _ = 1, 6 do step(0.05) end
            local closs_drift = math.abs(pose.z - pos_stopped)

            -- Reacquire with gen2 on the SAME slot (proving slot reuse after control-loss roster)!
            local z2 = pose.z
            for seq = 1, 6 do
                z2 = z2 + 6.0
                packets[#packets + 1] = prefix .. table.concat({
                    'REMOTE4', 'cockpit', 1, epoch, 2, gen2, seq, 'sector_a',
                    0, 0, z2, 0, 0, 60, gt, now, now, 0, 0, 0,
                }, '|') .. '|@roster|3|2'
                step(0.05); step(0.05)
            end
            local gen2_vel = native_vel.z
            local gen2_disp = pose.z - pos_stopped

            -- Part B: A cross-zone continuous correction cannot reach the setter.
            local pz_now, pz_gt = 20.0, 60.0
            local pz_pose = {x = 0, y = 0, z = 1000, yaw = 0, pitch = 0, roll = 0}
            local pz_target_zone, pz_dest_zone = zone_a, zone_a
            local pz_readbacks, pz_cross_zone_writes = 0, 0
            local pz_handler, pz_queue = nil, {}
            local pz_vel = velocity_mod.new({
                enabled = true, slot = 'cockpit2', pinned = {epoch = epoch, issued_count = 10},
                own_index = 1, clock = function() return pz_now end,
                register = function(cb) pz_handler = cb; return true end,
                issue = function(args) pz_queue[#pz_queue + 1] = args; return true end,
            })
            local pz_obs = {
                matches = function() return true end,
                is_active_pilot = function() return true end,
                current_radar_range = function() return 40000 end,
            }
            local pz_adapter = native.new({
                enabled = true, pinned = {epoch = epoch, issued_count = 10}, own_index = 1,
                observer = pz_obs, guard = function() return true end, velocity = pz_vel,
            }, {
                cockpit = function() return {actor = own_actor, sector = sector_id, zone = zone_a} end,
                target = function() return {actor = target_actor, sector = sector_id, zone = pz_target_zone, sector_macro = 'sector_a', code = 'TGT-002'} end,
                read = function() return {x = pz_pose.x, y = pz_pose.y, z = pz_pose.z, yaw = 0, pitch = 0, roll = 0} end,
                write = function(_, _, p)
                    if pz_dest_zone ~= pz_target_zone then pz_cross_zone_writes = pz_cross_zone_writes + 1 end
                    pz_pose = {x = p.x, y = p.y, z = p.z, yaw = 0, pitch = 0, roll = 0}
                    return true
                end,
                destination_zone = function() return pz_dest_zone end,
                within_radar = function() return true end,
            })
            local pz_ctrl = cockpit.new({
                enabled = true, slot = 'cockpit2', own_index = 1, adapter = pz_adapter,
                continuous_playback = true, native_velocity = true,
                clock = function() return pz_now end, game = function() return pz_gt end,
                paused = function() return false end,
                record = function(ev)
                    if ev.kind == 'readback' then pz_readbacks = pz_readbacks + 1 end
                    return true
                end,
                fault = function() end,
            })
            local pz_crossing = false
            for f = 1, 14 do
                pz_now, pz_gt = pz_now + 0.05, pz_gt + 0.05
                if pz_readbacks >= 2 and not pz_crossing then
                    pz_dest_zone = zone_b
                    pz_crossing = true
                end
                pz_ctrl:sample(observed, 1, {
                    version = 4, epoch = epoch, index = 2, generation = gen1, sector_macro = 'sector_a',
                    sequence = f, source_time = pz_gt, capture_time = pz_now,
                    x = 0, y = 0, z = 1000 + f * 3, real_velocity = {x = 0, y = 0, z = 60},
                    attitude = {yaw = 0, pitch = 0, roll = 0},
                }, pz_now)
                pz_ctrl:tick(pz_now)
                if pz_ctrl:stats().closed then break end
            end

            return {
                closs_rostered = rostered,
                closs_vel = closs_vel,
                closs_closed = closs_stats.closed,
                closs_uncertain = closs_stats.velocity_cleanup_uncertain,
                closs_stops = closs_stops,
                closs_drift = closs_drift,
                closs_track_stopped = events.track_stopped or 0,
                closs_closed_uncertain = events.closed_uncertain or 0,
                gen2_vel = gen2_vel,
                gen2_disp = gen2_disp,
                pz_crossing = pz_crossing,
                pz_cross_zone_writes = pz_cross_zone_writes,
                pz_closed = pz_ctrl:stats().closed,
            }
        """)
        self.assertEqual(summary['closs_vel'], 0)
        self.assertFalse(summary['closs_closed'])
        self.assertFalse(summary['closs_uncertain'])
        self.assertEqual(summary['closs_stops'], 1)
        self.assertEqual(summary['closs_drift'], 0)
        self.assertGreaterEqual(summary['closs_track_stopped'], 1)
        self.assertEqual(summary['closs_closed_uncertain'], 0)
        self.assertAlmostEqual(summary['gen2_vel'], 60.0, delta=1.0)
        self.assertGreater(summary['gen2_disp'], 20.0)
        self.assertTrue(summary['pz_crossing'])
        self.assertEqual(summary['pz_cross_zone_writes'], 0)
        self.assertTrue(summary['pz_closed'])

    def test_valid_3000_mps_preserves_continuous_position_track_and_only_acked_velocity_is_credited(self):
        summary = self._run_lua(r"""
            local root = _ROOT .. '/src/authority/lua/'
            X4LAN_MOTION_BUFFER = dofile(root .. 'motion_buffer.lua')
            dofile(root .. 'motion_playback.lua')
            dofile(root .. 'company_hull_playback.lua')
            local native = dofile(root .. 'company_hull_playback_x4.lua')
            local velocity_mod = dofile(root .. 'company_cockpit_velocity.lua')
            local cockpit = dofile(root .. 'company_cockpit_playback.lua')

            local epoch = ('a'):rep(32)
            local gen1 = ('1'):rep(32)
            local own_actor, target_actor, sector_id, zone_id = 101, 202, 303, 404
            local zone_hex = ('0x%x'):format(zone_id)

            local function build_harness(opts)
                local st = {
                    now = 10.0, gt = 50.0,
                    pose = {x = 0, y = 0, z = 1000, yaw = 0, pitch = 0, roll = 0},
                    last_set_pos = {x = 0, y = 0, z = 1000},
                    native_vel = {x = 0, y = 0, z = 0},
                    md_queue = {}, md_handler = nil,
                    md_active = nil, md_lease = 0, md_stopped = 0,
                    readbacks = {}, deviations = 0, faults = {},
                    arrivals = {}, readback_latest = {}, timed_reads = {},
                    hold_set_receipts = opts.hold_set_receipts == true,
                    refuse_sets = opts.refuse_sets == true,
                    refuse_above = opts.refuse_above or nil,
                }
                local view = {epoch = epoch, index = 2, actor = '0xca', code = 'TGT-002', sector_macro = 'sector_a'}
                local obs = {
                    matches = function(_, ep, frame, idx, act, code)
                        return ep == epoch and frame == 'sector_a' and idx == 2 and act == '0xca' and code == 'TGT-002'
                    end,
                    is_active_pilot = function(_, idx) return idx == 2 and not st.roster_lost end,
                    current_radar_range = function() return 40000 end,
                }
                local vel_ctrl = velocity_mod.new({
                    enabled = true, slot = 'cockpit', pinned = {epoch = epoch, issued_count = 10},
                    own_index = 1, clock = function() return st.now end,
                    receipt_timeout = opts.receipt_timeout,
                    trial_5000 = opts.trial_5000,
                    trial_cap_positive_slew = opts.trial_cap_positive_slew,
                    register = function(cb) st.md_handler = cb; return true end,
                    issue = function(args) st.md_queue[#st.md_queue + 1] = args; return true end,
                })
                local adapter = native.new({
                    enabled = true, pinned = {epoch = epoch, issued_count = 10}, own_index = 1,
                    observer = obs, guard = function() return true end, velocity = vel_ctrl,
                }, {
                    cockpit = function() return {actor = own_actor, sector = sector_id, zone = zone_id} end,
                    target = function() return {actor = target_actor, sector = sector_id, zone = zone_id, sector_macro = 'sector_a', code = 'TGT-002'} end,
                    read = function(actor, timed)
                        assert(actor == target_actor)
                        if st.read_unavailable then return nil end
                        local actual = {x = st.pose.x, y = st.pose.y, z = st.pose.z, yaw = 0, pitch = 0, roll = 0}
                        if timed and opts.trace_readback then
                            local first, last = st.now + .001, st.now + .002
                            st.timed_reads[first] = {finish = last, z = actual.z}
                            return actual, first, last
                        end
                        return actual
                    end,
                    write = function(_, _, p)
                        st.pose = {x = p.x, y = p.y, z = p.z, yaw = p.yaw, pitch = p.pitch, roll = p.roll}
                        st.last_set_pos = {x = p.x, y = p.y, z = p.z}
                        return true
                    end,
                    destination_zone = function() return zone_id end,
                    within_radar = function() return true end,
                })
                local ctrl = cockpit.new_multi({
                    enabled = true, continuous_playback = opts.continuous ~= false, native_velocity = true,
                    trial_first_contact = opts.trial_first_contact == true,
                    allow_reacquire_align = true, own_index = 1, slot_names = {'cockpit'},
                    adapters = {cockpit = adapter},
                    clock = function() return st.now end, game = function() return st.gt end,
                    paused = function() return false end,
                    record = function(ev)
                        if ev.kind == 'readback' then
                            st.readbacks[#st.readbacks + 1] = ev
                            st.readback_latest[ev] = st.sequence
                        elseif ev.kind == 'position_deviation' then
                            st.deviations = st.deviations + 1
                        end
                        return true
                    end,
                    fault = function(reason) st.faults[#st.faults + 1] = reason end,
                })

                local function drain_md()
                    local q = st.md_queue
                    st.md_queue = {}
                    for _, args in ipairs(q) do
                        if args.op == 'stop' and st.hold_stop_receipt then
                            st.md_queue[#st.md_queue + 1] = args
                        elseif args.op == 'stop' and st.refuse_stop_receipt then
                            st.md_handler(nil, ('%d|refused|%d'):format(args.request, args.lease))
                        elseif args.op == 'set' then
                            local spd = math.sqrt(args.vx^2 + args.vy^2 + args.vz^2)
                            if st.hold_set_receipts then
                                -- Hold receipt (queued/unacknowledged), do not reply!
                            elseif st.refuse_sets or (st.refuse_above and spd > st.refuse_above) then
                                st.md_handler(nil, ('%d|refused|%d'):format(args.request, args.lease))
                            elseif args.lease > st.md_stopped and (st.md_active == nil or st.md_lease == args.lease) then
                                st.native_vel = {x = args.vx, y = args.vy, z = args.vz}
                                st.md_active = target_actor
                                st.md_lease = args.lease
                                st.md_handler(nil, ('%d|set|%d|%s|sector_a|%s|%.6f|%.6f,%.6f,%.6f|%.6f,%.6f,%.6f|1,0,0|0,1,0|0,0,1|%.6f,%.6f,%.6f'):format(
                                    args.request, args.lease, args.actor, zone_hex, st.gt,
                                    st.pose.x, st.pose.y, st.pose.z,
                                    args.vx, args.vy, args.vz, args.vx, args.vy, args.vz))
                            else
                                st.md_handler(nil, ('%d|refused|%d'):format(args.request, args.lease))
                            end
                        elseif args.op == 'stop' then
                            if st.md_active == target_actor and st.md_lease == args.lease and args.zone == zone_hex then
                                local before_p = {x = st.pose.x, y = st.pose.y, z = st.pose.z}
                                st.pose.x, st.pose.y, st.pose.z = st.last_set_pos.x, st.last_set_pos.y, st.last_set_pos.z
                                st.native_vel = {x = 0, y = 0, z = 0}
                                st.md_active = nil
                                st.md_stopped = args.lease
                                st.md_handler(nil, ('%d|stopped|%d|%s|sector_a|%s|%.6f|%.6f,%.6f,%.6f|0,0,0|1,0,0|0,1,0|0,0,1|%.6f,%.6f,%.6f|0,0,600'):format(
                                    args.request, args.lease, args.actor, zone_hex, st.gt,
                                    st.pose.x, st.pose.y, st.pose.z, before_p.x, before_p.y, before_p.z))
                            else
                                st.md_handler(nil, ('%d|refused|%d'):format(args.request, args.lease))
                            end
                        end
                    end
                end

                local seq = 0
                local function step(dt)
                    st.now = st.now + dt
                    st.gt = st.gt + dt
                    st.pose.x = st.pose.x + st.native_vel.x * dt
                    st.pose.y = st.pose.y + st.native_vel.y * dt
                    st.pose.z = st.pose.z + st.native_vel.z * dt
                    drain_md()
                    ctrl:tick(st.now)
                end

                local function push(z, vz, capture, x, vx)
                    seq = seq + 1
                    local ok, reason = ctrl:sample(view, 1, {
                        version = 4, epoch = epoch, index = 2, generation = st.generation or gen1, sector_macro = 'sector_a',
                        sequence = seq, source_time = capture and capture+40 or st.gt, capture_time = capture or st.now, x = x or 0, y = 0, z = z,
                        real_velocity = vz and {x = vx or 0, y = 0, z = vz} or nil,
                        attitude = {yaw = 0, pitch = 0, roll = 0},
                    }, st.now, 'cockpit')
                    if ok then st.last_arrival, st.sequence, st.arrivals[seq] = st.now, seq, st.now end
                    return ok, reason
                end

                return st, ctrl, vel_ctrl, step, push
            end

            local function boundary_replay(rate, cap, enabled)
                local st, ctrl, velocity, step, push = build_harness({
                    trial_5000 = cap == 5000, trial_cap_positive_slew = enabled,
                })
                local function advance(when)
                    while st.now + .005 < when - 1e-8 do step(.005) end
                    if when > st.now then step(when - st.now) end
                end
                for index = 0, 13 do
                    local capture = 10 + index * .1
                    advance(capture + .03)
                    assert(push(1000 + index * .1 * rate, rate, capture))
                end
                advance(11.426)
                assert(math.abs(st.native_vel.z - rate) < .001)
                local lease = st.md_lease
                st.hold_stop_receipt = true
                -- Equal source intervals and constant source rate. Only this
                -- arrival is 4 ms earlier, briefly applying positive clock slew.
                assert(push(1000 + 1.4 * rate, rate, 11.4))
                advance(11.437)
                local trigger_speed = st.native_vel.z
                local start_pose, writes = st.pose.z, ctrl:slot_stats('cockpit').writes
                local waiting = velocity:has_pending_stop()
                advance(11.476)
                local new_sample_accepted = push(1000 + 1.45 * rate, rate, 11.45)
                assert(new_sample_accepted)
                advance(11.482)
                local delta = ctrl:slot_stats('cockpit').writes - writes
                local drift = st.pose.z - start_pose
                st.hold_stop_receipt = false
                advance(11.487)
                local after_receipt = st.native_vel.z
                for index = 15, 18 do
                    local capture = 10 + index * .1
                    advance(capture + .03)
                    assert(push(1000 + index * .1 * rate, rate, capture))
                end
                advance(11.9)
                assert(math.abs(st.native_vel.z-rate) < .001)
                local lease_changed = lease ~= st.md_lease
                local slew_stops = velocity:stats().confirmed_stops
                local unsupported
                if enabled then
                    -- A source chord itself above the cap must still stop.
                    -- After a sustained unsupported interval, position keeps
                    -- moving while the native velocity remains zero.
                    local function above(index)
                        local capture = 10 + index * .1
                        advance(capture + .03)
                        local distance = (index-18)*.1*(cap+100)
                        assert(push(1000 + 1.8 * rate + .8*distance, .8*(cap+100), capture,
                            .6*distance, .6*(cap+100)))
                    end
                    for index = 19, 26 do above(index) end
                    local prior = ctrl:slot_stats('cockpit').writes
                    local prior_pose = st.pose.z
                    for index = 27, 35 do above(index) end
                    unsupported = {speed=st.native_vel.z, stops=velocity:stats().confirmed_stops,
                        writes=ctrl:slot_stats('cockpit').writes-prior, position=st.pose.z-prior_pose}
                    -- Return below the cap, then lose the stream with a live lease.
                    for index = 36, 44 do
                        local capture = 10 + index * .1
                        advance(capture + .03)
                        assert(push(1000 + 1.8 * rate + .8*1.7*(cap+100) + (index-35)*.1*rate, rate, capture,
                            .6*1.7*(cap+100), 0))
                    end
                    advance(14.51)
                    assert(math.abs(st.native_vel.z-rate) < .001)
                    local distance = 1000 + 2.7 * rate + .8*1.7*(cap+100)
                    local previous_rate = rate
                    local x = .6*1.7*(cap+100)
                    -- Integrate the decelerating source trapezoids and keep
                    -- sending zero-rate samples before creating the loss.
                    local function next_sample(index, speed)
                        local capture = 10 + index * .1
                        distance = distance + .05*(previous_rate+speed)
                        advance(capture + .03)
                        assert(push(distance, speed, capture, x, 0))
                        previous_rate = speed
                    end
                    for index = 45, 54 do next_sample(index, rate*(54-index)/10) end
                    for index = 55, 59 do next_sample(index, 0) end
                    advance(15.96)
                    assert(st.native_vel.z == 0 and velocity:stats().confirmed_stops == 1
                        and ctrl:slot_stats('cockpit').active)
                    for index = 60, 67 do next_sample(index, rate) end
                    advance(16.85)
                    assert(math.abs(st.native_vel.z-rate) < .001)
                    local last = st.last_arrival
                    advance(last + 4.999)
                    assert(ctrl:slot_stats('cockpit').active)
                    advance(last + 5.0001)
                    assert(not ctrl:slot_stats('cockpit').active)
                    advance(last + 5.02)
                    assert(st.native_vel.z == 0 and not velocity:has_pending_stop())
                    assert(velocity:stats().confirmed_stops == 2)
                end
                return {trigger_speed=trigger_speed, waiting=waiting, drift=drift, writes=delta,
                    after_receipt=after_receipt, lease_changed=lease_changed, slew_stops=slew_stops,
                    accepted_during_window=new_sample_accepted, trigger_pose=start_pose,
                    unsupported=unsupported}
            end

            -- Case A: Valid 3,000 m/s source sample from start (cleanly stopped auxiliary velocity path).
            local stA, ctrlA, velA, stepA, pushA = build_harness({continuous = true})
            local zA = 1000.0
            assert(pushA(zA, 3000))
            for k = 1, 15 do
                stepA(0.05)
                zA = zA + 300.0
                stepA(0.05)
                assert(pushA(zA, 3000))
            end
            stepA(0.05)
            local stA_c = ctrlA:slot_stats('cockpit')
            local vA_st = velA:stats()
            local any_credited_A = false
            for _, rb in ipairs(stA.readbacks) do
                if rb.applied_velocity ~= nil then any_credited_A = true end
            end

            -- Case B: Start moving at 600 m/s (acked), accelerate to 3,000 m/s (clean auxiliary stop),
            -- keep tracking continuous position at 3,000 m/s, then drop back to 400 m/s (velocity resumes)!
            local stB, ctrlB, velB, stepB, pushB = build_harness({continuous = true})
            local zB = 1000.0
            assert(pushB(zB, 600))
            for k = 1, 8 do
                stepB(0.05); zB = zB + 60.0; stepB(0.05)
                assert(pushB(zB, 600))
            end
            assert(stB.native_vel.z == 600)
            for k = 1, 10 do
                stepB(0.05); zB = zB + 300.0; stepB(0.05)
                assert(pushB(zB, 3000))
            end
            stepB(0.05)
            local vel_during_3000 = stB.native_vel.z
            local stops_during_3000 = velB:stats().confirmed_stops
            local z_after_3000 = stB.pose.z
            for k = 1, 8 do
                stepB(0.05); zB = zB + 40.0; stepB(0.05)
                assert(pushB(zB, 400))
            end
            stepB(0.05)
            local vel_resumed = stB.native_vel.z
            local stB_c = ctrlB:slot_stats('cockpit')

            -- Case C: Queued (unacknowledged) or refused set MUST NOT credit displacement compensation!
            local function check_unacked_not_credited(mode)
                local stC, ctrlC, velC, stepC, pushC = build_harness({
                    continuous = true,
                    hold_set_receipts = (mode == 'queued'),
                    refuse_sets = (mode == 'refused'),
                })
                local zC = 1000.0
                assert(pushC(zC, nil))
                for k = 1, 6 do
                    stepC(0.05); zC = zC + 10.0; stepC(0.05)
                    stC.pose.z = stC.pose.z + 10.0
                    assert(pushC(zC, 100))
                end
                stepC(0.05)
                local credited = 0
                for _, rb in ipairs(stC.readbacks) do
                    if rb.applied_velocity ~= nil then credited = credited + 1 end
                end
                return {deviations = stC.deviations, credited = credited, sets = velC:stats().sets}
            end

            -- Case D: Acked at 60 m/s, then 180 m/s refused -> ONLY 60 m/s credited, 180 m/s drift triggers deviation!
            local stD, ctrlD, velD, stepD, pushD = build_harness({continuous = true, refuse_above = 100})
            local zD = 1000.0
            assert(pushD(zD, nil))
            for k = 1, 6 do
                stepD(0.05); zD = zD + 6.0; stepD(0.05)
                assert(pushD(zD, 60))
            end
            assert(stD.deviations == 0 and stD.native_vel.z == 60)
            for k = 1, 6 do
                stepD(0.05); zD = zD + 18.0; stepD(0.05)
                stD.pose.z = stD.pose.z + 12.0
                assert(pushD(zD, 180))
            end
            stepD(0.05)

            -- Case E: Native velocity can start only after verified, bounded first contact.
            local stE, ctrlE, velE, stepE, pushE = build_harness({trial_first_contact = true, trace_readback = true})
            local interval, distance = .11247869301587343, 531.717952265
            local zE = 1000
            assert(pushE(zE, nil))
            stepE(interval)
            zE = zE + distance
            local accepted, contact = pushE(zE, distance / interval)
            assert(accepted and contact == 'anchored_pair')
            local verified_endpoint = false
            for _ = 1, 8 do
                local before = stE.pose.z
                stepE(.035)
                assert(velE:stats().sets == 0 and stE.native_vel.z == 0)
                if not verified_endpoint then
                    assert(stE.pose.z >= before and stE.pose.z - before <= 250)
                end
                for _, rb in ipairs(stE.readbacks) do
                    if math.abs(rb.target.z - zE) < .02 then
                        assert(rb.applied_velocity == nil and rb.error <= 3)
                        verified_endpoint = true
                        break
                    end
                end
            end
            assert(verified_endpoint and velE:stats().unsupported_speed_skips > 0)

            local function fly(speed, count)
                for _ = 1, count do
                    stepE(.05); zE = zE + speed * .1; stepE(.05)
                    assert(pushE(zE, speed))
                end
            end

            fly(600, 10)
            assert(math.abs(stE.native_vel.z - 600) < .001)
            local credited, readback_after_new_input = false, false
            for _, rb in ipairs(stE.readbacks) do
                if rb.applied_velocity and math.abs(rb.applied_velocity.z - 600) < .001 and rb.raw_error > 3 then
                    local getter = assert(stE.timed_reads[rb.native_read_start])
                    assert(getter.finish == rb.native_read_end and getter.z == rb.actual.z)
                    assert(rb.native_read_start == rb.local_time + .001 and rb.error < .001)
                    assert(rb.epoch == epoch and rb.source_arrival == stE.arrivals[rb.source_sequence])
                    if stE.readback_latest[rb] > rb.source_sequence then readback_after_new_input = true end
                    credited = true
                end
            end
            assert(credited and readback_after_new_input,
                   'missing compensated timed readback for a write whose source was superseded')

            local before_fast = stE.pose.z
            fly(3000, 10)
            assert(stE.native_vel.z == 0 and velE:stats().confirmed_stops == 1)
            assert(stE.pose.z - before_fast > 2000 and ctrlE:slot_stats('cockpit').active)

            fly(400, 10)
            local deadline = stE.now + 5
            stepE(4.90)
            assert(math.abs(stE.native_vel.z - 400) < .001 and ctrlE:slot_stats('cockpit').active)
            stepE(deadline - stE.now)
            assert(stE.now >= deadline and not ctrlE:slot_stats('cockpit').active)
            assert(ctrlE:slot_stats('cockpit').stale_cutoffs == 1 and #stE.md_queue == 1)
            assert(stE.md_queue[1].op == 'stop')
            local stop_anchor = stE.last_set_pos.z
            local before_stop = ctrlE:slot_stats('cockpit').writes
            local blocked, reason = pushE(stE.pose.z, 400)
            assert(not blocked and reason == 'stop_pending')
            assert(ctrlE:slot_stats('cockpit').writes == before_stop and #stE.md_queue == 1)
            stepE(.01)
            assert(stE.native_vel.z == 0 and velE:stats().confirmed_stops == 2)
            assert(math.abs(stE.pose.z - stop_anchor) < .01)
            assert(ctrlE:slot_stats('cockpit').alignments == 0)
            assert(#stE.faults == 1 and stE.faults[1] == 'stale')

            -- Case F: Hold the fallback STOP past a render tick and cover receipt/track expiry separately.
            local function start_pending_fallback(receipt_timeout)
                local st, ctrl, vel, step, push = build_harness({
                    trial_first_contact = true, receipt_timeout = receipt_timeout,
                })
                local z = 1000
                assert(push(z, nil))
                step(interval)
                z = z + distance
                local ok, contact = push(z, distance / interval)
                assert(ok and contact == 'anchored_pair')
                for _ = 1, 8 do step(.035) end
                for _ = 1, 10 do
                    step(.05); z = z + 60; step(.05); assert(push(z, 600))
                end
                assert(math.abs(st.native_vel.z - 600) < .001)
                st.hold_stop_receipt = true
                for _ = 1, 30 do
                    step(.05)
                    if vel:has_pending_stop() then break end
                    z = z + 150
                    assert(push(z, 3000))
                end
                assert(vel:has_pending_stop() and ctrl:slot_stats('cockpit').active)
                return st, ctrl, vel, step, push, z
            end

            for _, frames in ipairs({1, 20}) do
                local st, ctrl, vel, step, push, z = start_pending_fallback()
                local writes = ctrl:slot_stats('cockpit').writes
                local readbacks = #st.readbacks
                st.generation = ('2'):rep(32)
                local ok, reason = push(z, 3000)
                assert(not ok and reason == 'generation_mismatch')
                st.generation = nil
                for _ = 1, frames do
                    step(.05)
                    assert(ctrl:slot_stats('cockpit').active, 'valid fallback STOP wait retired the track')
                    assert(ctrl:slot_stats('cockpit').writes == writes)
                    z = z + 150
                    assert(push(z, 3000), 'fresh sample rejected while fallback STOP queued')
                end
                assert(#st.readbacks <= readbacks + 1, 'a deferred write produced a fictitious readback')
                st.hold_stop_receipt = false
                step(.05)
                assert(vel:stats().confirmed_stops == 1 and st.native_vel.z == 0)
                assert(ctrl:slot_stats('cockpit').writes == writes, 'resumed without reading the stopped pose first')
                step(.05)
                step(.05)
                assert(ctrl:slot_stats('cockpit').writes > writes and ctrl:slot_stats('cockpit').active)
                assert(st.readbacks[#st.readbacks].input_sequence == st.sequence)
                assert(#st.faults == 0 and ctrl:slot_stats('cockpit').alignments == 0)
            end

            for _, mode in ipairs({'expired', 'refused', 'stale', 'roster_lost', 'withdrawn', 'read_failed'}) do
                -- A longer synthetic receipt window isolates the independent 5 s tracking cutoff.
                local st, ctrl, vel, step, push, z = start_pending_fallback(mode == 'stale' and 8 or nil)
                local writes = ctrl:slot_stats('cockpit').writes
                if mode == 'expired' then
                    for _ = 1, 30 do
                        step(.05)
                        if ctrl:slot_stats('cockpit').velocity_cleanup_uncertain then break end
                        z = z + 150
                        assert(push(z, 3000))
                    end
                    step(.05)
                    assert(ctrl:slot_stats('cockpit').velocity_cleanup_uncertain)
                elseif mode == 'refused' then
                    st.hold_stop_receipt, st.refuse_stop_receipt = false, true
                    step(.05)
                    assert(ctrl:slot_stats('cockpit').velocity_cleanup_uncertain)
                elseif mode == 'stale' then
                    local deadline = st.last_arrival + 5
                    step(deadline - st.now - .01)
                    assert(ctrl:slot_stats('cockpit').active)
                    step(deadline - st.now)
                    assert(ctrl:slot_stats('cockpit').stale_cutoffs == 1 and vel:has_pending_stop())
                elseif mode == 'roster_lost' then
                    st.roster_lost = true
                    step(.05)
                elseif mode == 'withdrawn' then
                    ctrl:view(nil, 1, 'cockpit')
                else
                    st.hold_stop_receipt, st.read_unavailable = false, true
                    step(.05)
                    assert(vel:stats().confirmed_stops == 1 and st.faults[#st.faults] == 'playback_failed')
                    st.read_unavailable = false
                end
                assert(not ctrl:slot_stats('cockpit').active and ctrl:slot_stats('cockpit').writes == writes)
                st.hold_stop_receipt = false
                step(.05)
                step(.05)
                assert(not ctrl:slot_stats('cockpit').active and ctrl:slot_stats('cockpit').writes == writes,
                       'late STOP revived a retired binding')
                if mode ~= 'expired' and mode ~= 'refused' then
                    assert(vel:stats().confirmed_stops == 1)
                else
                    assert(vel:stats().confirmed_stops == 0)
                    local ok, why = push(z + 300, 3000)
                    assert(not ok and why == 'velocity_cleanup_uncertain')
                end
            end

            return {
                boundary2500_off = boundary_replay(2400,2500,false),
                boundary2500_on = boundary_replay(2400,2500,true),
                boundary5000_off = boundary_replay(4700,5000,false),
                boundary5000_on = boundary_replay(4700,5000,true),
                caseA = {
                    closed = stA_c.closed,
                    uncertain = stA_c.velocity_cleanup_uncertain,
                    writes = stA_c.writes,
                    readbacks = #stA.readbacks,
                    deviations = stA.deviations,
                    disp = stA.pose.z - 1000.0,
                    sets = vA_st.sets,
                    skips = vA_st.unsupported_speed_skips,
                    any_credited = any_credited_A,
                },
                caseB = {
                    closed = stB_c.closed,
                    uncertain = stB_c.velocity_cleanup_uncertain,
                    readbacks = #stB.readbacks,
                    deviations = stB.deviations,
                    vel_during_3000 = vel_during_3000,
                    stops_during_3000 = stops_during_3000,
                    z_after_3000 = z_after_3000,
                    vel_resumed = vel_resumed,
                },
                caseC_queued = check_unacked_not_credited('queued'),
                caseC_refused = check_unacked_not_credited('refused'),
                caseD = {deviations = stD.deviations, refusals = velD:stats().refusals},
            }
        """)
        for cap in (2500, 5000):
            old = summary[f'boundary{cap}_off']
            candidate = summary[f'boundary{cap}_on']
            self.assertTrue(old['waiting'])
            self.assertTrue(old['accepted_during_window'])
            self.assertTrue(candidate['accepted_during_window'])
            self.assertEqual(old['writes'], 0)
            self.assertEqual(old['after_receipt'], 0)
            self.assertEqual(old['slew_stops'], 1)
            self.assertTrue(old['lease_changed'])
            self.assertFalse(candidate['waiting'])
            self.assertGreater(candidate['writes'], 0)
            self.assertAlmostEqual(candidate['trigger_speed'], cap, delta=.001)
            self.assertEqual(candidate['slew_stops'], 0)
            self.assertFalse(candidate['lease_changed'])
            unsupported = candidate['unsupported']
            self.assertEqual(unsupported['speed'], 0)
            self.assertEqual(unsupported['stops'], 1)
            self.assertGreater(unsupported['writes'], 0)
            self.assertGreater(unsupported['position'], 0)

        a = summary['caseA']
        self.assertFalse(a['closed'])
        self.assertFalse(a['uncertain'])
        self.assertGreater(a['writes'], 15)
        self.assertGreater(a['readbacks'], 15)
        self.assertEqual(a['deviations'], 0)
        self.assertGreater(a['disp'], 3500.0)
        self.assertEqual(a['sets'], 0)
        self.assertGreater(a['skips'], 10)
        self.assertFalse(a['any_credited'])

        b = summary['caseB']
        self.assertFalse(b['closed'])
        self.assertFalse(b['uncertain'])
        self.assertGreater(b['readbacks'], 40)
        # Transition frames when MD switches 600 -> 0 -> 400 remain honestly unconfirmed if unestablished,
        # while all subsequent stable frames confirm cleanly without closing the slot.
        self.assertLessEqual(b['deviations'], 2)
        self.assertEqual(b['vel_during_3000'], 0)
        self.assertEqual(b['stops_during_3000'], 1)
        self.assertGreater(b['z_after_3000'], 3500.0)
        self.assertAlmostEqual(b['vel_resumed'], 400.0, delta=5.0)

        for key in ('caseC_queued', 'caseC_refused'):
            c = summary[key]
            self.assertGreater(c['sets'], 0)
            self.assertEqual(c['credited'], 0, f'{key} must never credit unacknowledged velocity')
            self.assertGreater(c['deviations'], 0, f'{key} unacknowledged drift must trigger position_deviation')

        d = summary['caseD']
        self.assertGreater(d['refusals'], 0)
        self.assertGreater(d['deviations'], 0)

    def test_unequal_real_and_game_clocks_measurement_without_policy_change(self):
        """Measure the real-seconds vs. game-seconds handoff under unequal clocks (dt_game = k * dt_real)
        without altering clock policy."""
        results = self._run_lua(r"""
            local root = _ROOT .. '/src/authority/lua/'
            X4LAN_MOTION_BUFFER = dofile(root .. 'motion_buffer.lua')
            dofile(root .. 'motion_playback.lua')
            dofile(root .. 'company_hull_playback.lua')
            local native = dofile(root .. 'company_hull_playback_x4.lua')
            local velocity_mod = dofile(root .. 'company_cockpit_velocity.lua')
            local cockpit = dofile(root .. 'company_cockpit_playback.lua')

            local epoch = ('a'):rep(32)
            local gen1 = ('1'):rep(32)
            local own_actor, target_actor, sector_id, zone_id = 101, 202, 303, 404
            local zone_hex = ('0x%x'):format(zone_id)

            local function measure(clock_scale)
                local now, gt = 10.0, 50.0
                local pose = {x = 0, y = 0, z = 1000, yaw = 0, pitch = 0, roll = 0}
                local last_set = {x = 0, y = 0, z = 1000}
                local native_vel = {x = 0, y = 0, z = 0}
                local md_active, md_lease, md_stopped = nil, 0, 0
                local md_queue, md_handler = {}, nil
                local readbacks, deviations = {}, 0
                local handoff_deltas = {}
                local view = {epoch = epoch, index = 2, actor = '0xca', code = 'TGT-002', sector_macro = 'sector_a'}
                local obs = {
                    matches = function() return true end,
                    is_active_pilot = function() return true end,
                    current_radar_range = function() return 40000 end,
                }
                local vel_ctrl = velocity_mod.new({
                    enabled = true, slot = 'cockpit', pinned = {epoch = epoch, issued_count = 10},
                    own_index = 1, clock = function() return now end,
                    register = function(cb) md_handler = cb; return true end,
                    issue = function(args) md_queue[#md_queue + 1] = args; return true end,
                })
                local adapter = native.new({
                    enabled = true, pinned = {epoch = epoch, issued_count = 10}, own_index = 1,
                    observer = obs, guard = function() return true end, velocity = vel_ctrl,
                }, {
                    cockpit = function() return {actor = own_actor, sector = sector_id, zone = zone_id} end,
                    target = function() return {actor = target_actor, sector = sector_id, zone = zone_id, sector_macro = 'sector_a', code = 'TGT-002'} end,
                    read = function() return {x = pose.x, y = pose.y, z = pose.z, yaw = 0, pitch = 0, roll = 0} end,
                    write = function(_, _, p)
                        if native_vel.z > 50 then
                            handoff_deltas[#handoff_deltas + 1] = math.abs(p.z - pose.z)
                        end
                        pose = {x = p.x, y = p.y, z = p.z, yaw = 0, pitch = 0, roll = 0}
                        last_set = {x = p.x, y = p.y, z = p.z}
                        return true
                    end,
                    destination_zone = function() return zone_id end,
                    within_radar = function() return true end,
                })
                local ctrl = cockpit.new_multi({
                    enabled = true, continuous_playback = true, native_velocity = true,
                    own_index = 1, slot_names = {'cockpit'}, adapters = {cockpit = adapter},
                    clock = function() return now end, game = function() return gt end,
                    paused = function() return false end,
                    record = function(ev)
                        if ev.kind == 'readback' then readbacks[#readbacks + 1] = ev end
                        if ev.kind == 'position_deviation' then deviations = deviations + 1 end
                        return true
                    end,
                    fault = function() end,
                })

                local function step(dt_real)
                    local dt_game = dt_real * clock_scale
                    now = now + dt_real
                    gt = gt + dt_game
                    -- Native X4 physics integrates in game seconds!
                    pose.z = pose.z + native_vel.z * dt_game
                    local q = md_queue
                    md_queue = {}
                    for _, args in ipairs(q) do
                        if args.op == 'set' and args.lease > md_stopped and (md_active == nil or md_lease == args.lease) then
                            native_vel = {x = args.vx, y = args.vy, z = args.vz}
                            md_active, md_lease = target_actor, args.lease
                            md_handler(nil, ('%d|set|%d|0xca|sector_a|%s|%.6f|%.6f,%.6f,%.6f|%.6f,%.6f,%.6f|1,0,0|0,1,0|0,0,1|%.6f,%.6f,%.6f'):format(
                                args.request, args.lease, zone_hex, gt, pose.x, pose.y, pose.z,
                                args.vx, args.vy, args.vz, args.vx, args.vy, args.vz))
                        elseif args.op == 'stop' and md_active == target_actor and md_lease == args.lease then
                            local b = {x = pose.x, y = pose.y, z = pose.z}
                            pose.x, pose.y, pose.z = last_set.x, last_set.y, last_set.z
                            native_vel = {x = 0, y = 0, z = 0}
                            md_active, md_stopped = nil, args.lease
                            md_handler(nil, ('%d|stopped|%d|0xca|sector_a|%s|%.6f|%.6f,%.6f,%.6f|0,0,0|1,0,0|0,1,0|0,0,1|%.6f,%.6f,%.6f|0,0,100'):format(
                                args.request, args.lease, zone_hex, gt, pose.x, pose.y, pose.z, b.x, b.y, b.z))
                        end
                    end
                    ctrl:tick(now)
                end

                local seq, z = 0, 1000.0
                local function push()
                    seq = seq + 1
                    return ctrl:sample(view, 1, {
                        version = 4, epoch = epoch, index = 2, generation = gen1, sector_macro = 'sector_a',
                        sequence = seq, source_time = gt, capture_time = now, x = 0, y = 0, z = z,
                        real_velocity = {x = 0, y = 0, z = 100},
                        attitude = {yaw = 0, pitch = 0, roll = 0},
                    }, now, 'cockpit')
                end

                -- 2.0 real seconds of steady 100 m/s samples (dt_real = 0.05 s, 10 Hz sample cadence).
                assert(push())
                for k = 1, 20 do
                    step(0.05)
                    z = z + 10.0
                    step(0.05)
                    assert(push())
                end
                step(0.05)
                local net_disp_2s_real = pose.z - 1000.0

                -- Measure steady-state readback error and per-frame physics->setter handoff sawtooth delta.
                local max_rb_err = 0
                for _, rb in ipairs(readbacks) do
                    if rb.error > max_rb_err then max_rb_err = rb.error end
                end
                local steady_sum, steady_n = 0, 0
                for i = math.max(1, #handoff_deltas - 15), #handoff_deltas do
                    steady_sum = steady_sum + handoff_deltas[i]
                    steady_n = steady_n + 1
                end
                local mean_handoff_m = steady_n > 0 and (steady_sum / steady_n) or 0

                -- Now trigger 5-second packet loss and verify stale_5s fires at 5.0 s real time!
                local loss_real_0, loss_game_0 = now, gt
                local cutoff_real, cutoff_game = nil, nil
                for _ = 1, 120 do
                    step(0.05)
                    if not cutoff_real and ctrl:slot_stats('cockpit').stale_cutoffs == 1 then
                        cutoff_real = now - loss_real_0
                        cutoff_game = gt - loss_game_0
                    end
                end
                return {
                    scale = clock_scale,
                    readbacks = #readbacks,
                    deviations = deviations,
                    max_rb_err = max_rb_err,
                    mean_handoff_m = mean_handoff_m,
                    expected_handoff_m = 100.0 * math.abs(clock_scale - 1.0) * 0.05,
                    net_disp_2s_real = net_disp_2s_real,
                    cutoff_real_s = cutoff_real,
                    cutoff_game_s = cutoff_game,
                    stopped_vel = native_vel.z,
                    confirmed_stops = vel_ctrl:stats().confirmed_stops,
                    closed = ctrl:slot_stats('cockpit').closed,
                }
            end

            return {
                k0 = measure(0.0),
                k05 = measure(0.5),
                k1 = measure(1.0),
                k2 = measure(2.0),
                k6 = measure(6.0),
            }
        """)
        for key, scale in (('k0', 0.0), ('k05', 0.5), ('k1', 1.0), ('k2', 2.0), ('k6', 6.0)):
            r = results[key]
            self.assertEqual(r['deviations'], 0, f'{key} should have zero steady deviations')
            self.assertAlmostEqual(r['max_rb_err'], 0.0, delta=1e-5, msg=f'{key} readback matches target + v * dt_game')
            self.assertAlmostEqual(
                r['mean_handoff_m'],
                100.0 * abs(scale - 1.0) * 0.05,
                delta=0.25,
                msg=f'{key} sawtooth handoff jump must match |v|*|k-1|*dt_real',
            )
            self.assertGreater(r['net_disp_2s_real'], 175.0)
            self.assertLess(r['net_disp_2s_real'], 235.0)
            self.assertAlmostEqual(r['cutoff_real_s'], 5.0, delta=0.1)
            self.assertAlmostEqual(r['cutoff_game_s'], 5.0 * scale, delta=0.1 * max(1.0, scale))
            self.assertEqual(r['stopped_vel'], 0)
            self.assertEqual(r['confirmed_stops'], 1)
            self.assertFalse(r['closed'])

    def test_cap_stop_diagnostic_matches_dispatched_request_and_source_rate(self):
        self._run_lua(_VELOCITY_RECEIPT_FIXTURE + r"""
            local cases = {
                {{x = 0, y = 0, z = 2640, uses_source_rate = true, source_sequence = 41}, '2640.000000', '41'},
                {{x = 0, y = 0, z = 2640, positive_slew_factor = 1.1, source_sequence = 42}, '2400.000000', '42'},
                {{x = 0, y = 0, z = 2640}, 'unavailable', 'unavailable'},
            }
            for _, case in ipairs(cases) do
                local commands, diagnostics, receive = {}, {}, nil
                DebugError = function(row)
                    if row:find('VELOCITY_CAP_STOP ', 1, true) or row:find('VELOCITY_STOP ', 1, true) then
                        diagnostics[#diagnostics + 1] = row
                    end
                end
                local v = velocity_mod.new_x4({
                    enabled = true, slot = 'cockpit', pinned = {epoch = epoch, issued_count = 10},
                    own_index = 1, clock = function() return 20 end,
                    register = function(cb) receive = cb; return true end,
                    issue = function(args) commands[#commands + 1] = args; return true end,
                })
                local ok, status = v:apply(bind1, case[1], anchor_ok, zone_a)
                assert(ok and status == 'speed_unsupported_stopped')
                assert(#commands == 0 and #diagnostics == 0)
                assert(v:apply(bind1, {x = 0, y = 0, z = 100}, anchor_ok, zone_a))
                ok, status = v:apply(bind1, case[1], anchor_ok, zone_a)
                assert(ok and status == 'speed_unsupported_stopping')
                assert(#commands == 2 and #diagnostics == 1)
                local stop = commands[2]
                local identity = ('slot=cockpit index=2 generation=%s lease=%d request=%d'):format(gen1, stop.lease, stop.request)
                assert(diagnostics[1]:find(identity, 1, true))
                local rates = 'reason=speed_unsupported cap_mps=2500 selected_mps=2640.000000 output_mps=2640.000000'
                assert(diagnostics[1]:find(rates .. ' source_clock_mps=' .. case[2] .. ' source_sequence=' .. case[3], 1, true))
                v:apply(bind1, case[1], anchor_ok, zone_a)
                assert(#commands == 2 and #diagnostics == 1)
                receive(nil, stop_reply(stop.request, stop.lease, 20))
                assert(#diagnostics == 2 and diagnostics[2]:find('request=' .. stop.request, 1, true))
            end
        """)

    def test_callback_expiry_for_set_stop_zero_and_out_of_order_without_housekeeping(self):
        """Replies arriving past RECEIPT_TIMEOUT (+2.0 s) BEFORE any housekeeping (tick/apply/stop)
        must be rejected inside the MD callback for SET, STOP, ordinary zero SET, and out-of-order replies."""
        summary = self._run_lua(_VELOCITY_RECEIPT_FIXTURE + r"""
            local function make_v(clock_ref)
                local issued, events, handler = {}, {}, nil
                local v = velocity_mod.new({
                    enabled = true, slot = 'cockpit', pinned = {epoch = epoch, issued_count = 10},
                    own_index = 1, clock = function() return clock_ref.now end,
                    register = function(cb) handler = cb; return true end,
                    issue = function(args) issued[#issued + 1] = args; return true end,
                    on_event = function(row) events[#events + 1] = row end,
                })
                return v, issued, events, function(text) handler(nil, text) end
            end

            -- (a) Expired nonzero SET at +2.0 s BEFORE housekeeping: rejected, never updates acked_velocity,
            --     preserves possible_motion so stop() still anchors & dispatches STOP.
            local c_set = {now = 10.0}
            local v_set, q_set, ev_set, deliver_set = make_v(c_set)
            assert(v_set:apply(bind1, {x = 0, y = 0, z = 100}, anchor_ok, zone_a))
            local r1, l1 = q_set[1].request, q_set[1].lease
            c_set.now = 12.0 -- +2.0 s (> 1.5 s RECEIPT_TIMEOUT), NO tick()/housekeeping!
            deliver_set(set_reply(r1, l1, 0, 0, 100, 12.0))
            local ev_a = ev_set[#ev_set]
            local ack_a = v_set:acknowledged_velocity(bind1, zone_a)
            local pm_a = v_set:stats().possible_motion
            local anchor_a = 0
            local ok_sa, res_sa = v_set:stop(function() anchor_a = anchor_a + 1; return anchor_ok() end, 'after_exp_set')

            -- (b) Expired STOP at +2.0 s BEFORE housekeeping: rejected, marks stop_receipt_timeout uncertain,
            --     never increments confirmed_stops or reports clean cleanup!
            local c_stop = {now = 20.0}
            local v_stop, q_stop, ev_stop, deliver_stop = make_v(c_stop)
            assert(v_stop:apply(bind1, {x = 0, y = 0, z = 100}, anchor_ok, zone_a))
            deliver_stop(set_reply(q_stop[1].request, q_stop[1].lease, 0, 0, 100, 20.0))
            c_stop.now = 20.1
            assert(v_stop:stop(anchor_ok, 'test_exp_stop'))
            local sr, sl = q_stop[2].request, q_stop[2].lease
            c_stop.now = 22.1 -- +2.0 s (> 1.5 s), NO tick()/housekeeping!
            deliver_stop(stop_reply(sr, sl, 22.1))
            local ev_b = ev_stop[#ev_stop]
            local unc_b, why_b = v_stop:cleanup_uncertain()

            -- (c) Expired ordinary 0 m/s SET at +2.0 s BEFORE housekeeping: rejected, MUST NOT clear
            --     possible_motion, so subsequent stop() still anchors & dispatches MD STOP!
            local c_zero = {now = 30.0}
            local v_zero, q_zero, ev_zero, deliver_zero = make_v(c_zero)
            assert(v_zero:apply(bind1, {x = 0, y = 0, z = 100}, anchor_ok, zone_a)) -- lost receipt
            c_zero.now = 30.1
            assert(v_zero:apply(bind1, {x = 0, y = 0, z = 0}, anchor_ok, zone_a))
            local zr, zl = q_zero[2].request, q_zero[2].lease
            c_zero.now = 32.1 -- +2.0 s (> 1.5 s), NO tick()/housekeeping!
            deliver_zero(set_reply(zr, zl, 0, 0, 0, 32.1))
            local ev_c = ev_zero[#ev_zero]
            local pm_c = v_zero:stats().possible_motion
            local ack_c = v_zero:acknowledged_velocity(bind1, zone_a)
            local anchor_c = 0
            local ok_sc, res_sc = v_zero:stop(function() anchor_c = anchor_c + 1; return anchor_ok() end, 'after_exp_zero')
            assert(ok_sc and res_sc == 'stop_dispatched:after_exp_zero')
            deliver_zero(stop_reply(q_zero[#q_zero].request, zl, 32.1))

            -- (d) Out-of-order delayed reply: (d1) in-window fenced without overwriting acked_velocity;
            --     (d2) expired at +2.0 s before housekeeping rejected as set_receipt_timeout!
            local c_ooo = {now = 40.0}
            local v_ooo, q_ooo, ev_ooo, deliver_ooo = make_v(c_ooo)
            assert(v_ooo:apply(bind1, {x = 0, y = 0, z = 100}, anchor_ok, zone_a))
            local ooo_r1, ooo_l1 = q_ooo[1].request, q_ooo[1].lease
            c_ooo.now = 40.1
            assert(v_ooo:apply(bind1, {x = 0, y = 0, z = 60}, anchor_ok, zone_a))
            local ooo_r2 = q_ooo[2].request
            c_ooo.now = 40.2
            deliver_ooo(set_reply(ooo_r2, ooo_l1, 0, 0, 60, 40.2))
            c_ooo.now = 40.3 -- in-window out-of-order
            deliver_ooo(set_reply(ooo_r1, ooo_l1, 0, 0, 100, 40.0))
            local ev_d1 = ev_ooo[#ev_ooo]
            local ack_d1 = v_ooo:acknowledged_velocity(bind1, zone_a)

            local c_ooo_exp = {now = 50.0}
            local v_ooo_exp, q_ooo_exp, ev_ooo_exp, deliver_ooo_exp = make_v(c_ooo_exp)
            assert(v_ooo_exp:apply(bind1, {x = 0, y = 0, z = 100}, anchor_ok, zone_a))
            local oe_r1, oe_l1 = q_ooo_exp[1].request, q_ooo_exp[1].lease
            c_ooo_exp.now = 50.1
            assert(v_ooo_exp:apply(bind1, {x = 0, y = 0, z = 60}, anchor_ok, zone_a))
            local oe_r2 = q_ooo_exp[2].request
            c_ooo_exp.now = 50.2
            deliver_ooo_exp(set_reply(oe_r2, oe_l1, 0, 0, 60, 50.2))
            c_ooo_exp.now = 52.1 -- +2.1 s (> 1.5 s), NO tick()/housekeeping!
            deliver_ooo_exp(set_reply(oe_r1, oe_l1, 0, 0, 100, 50.0))
            local ev_d2 = ev_ooo_exp[#ev_ooo_exp]
            local ack_d2 = v_ooo_exp:acknowledged_velocity(bind1, zone_a)

            -- (e) Expired late nonzero SET arriving after confirmed STOP (active == nil) at +2.0 s
            --     WITHOUT housekeeping MUST still surface late_set_after_stop uncertainty!
            local c_late = {now = 60.0}
            local v_late, q_late, ev_late, deliver_late = make_v(c_late)
            assert(v_late:apply(bind1, {x = 0, y = 0, z = 100}, anchor_ok, zone_a))
            local lr1, ll1 = q_late[1].request, q_late[1].lease
            c_late.now = 60.1
            assert(v_late:stop(anchor_ok, 'clean_first'))
            deliver_late(stop_reply(q_late[2].request, ll1, 60.1))
            assert(v_late:cleanup_uncertain() == false)
            c_late.now = 62.1 -- +2.1 s (> 1.5 s), NO tick()/housekeeping!
            deliver_late(set_reply(lr1, ll1, 0, 0, 100, 62.1))
            local ev_e = ev_late[#ev_late]
            local unc_e, why_e = v_late:cleanup_uncertain()

            return {
                set_case = {
                    ok = ev_a.ok, expired = ev_a.expired, fenced = ev_a.fenced, fail = ev_a.fail_reason,
                    acked = ack_a ~= nil, possible_motion = pm_a,
                    timeouts = v_set:stats().timeouts, receipts = v_set:stats().receipts,
                    stop_ok = ok_sa, stop_res = res_sa, anchor_calls = anchor_a,
                },
                stop_case = {
                    ok = ev_b.ok, expired = ev_b.expired, fenced = ev_b.fenced,
                    confirmed_zero = ev_b.confirmed_zero, fail = ev_b.fail_reason,
                    confirmed_stops = v_stop:stats().confirmed_stops,
                    pending_stops = v_stop:stats().pending_stops,
                    timeouts = v_stop:stats().timeouts,
                    uncertain = unc_b, why = why_b,
                },
                zero_case = {
                    ok = ev_c.ok, expired = ev_c.expired, fenced = ev_c.fenced, fail = ev_c.fail_reason,
                    possible_motion = pm_c, acked = ack_c ~= nil,
                    anchor_calls = anchor_c, stop_res = res_sc,
                    confirmed_stops = v_zero:stats().confirmed_stops,
                    uncertain = v_zero:cleanup_uncertain(),
                },
                ooo_in_window = {
                    fenced = ev_d1.fenced, expired = ev_d1.expired == true,
                    acked_z = ack_d1 and ack_d1.z or nil,
                    fenced_count = v_ooo:stats().fenced_receipts,
                },
                ooo_expired = {
                    ok = ev_d2.ok, expired = ev_d2.expired, fenced = ev_d2.fenced, fail = ev_d2.fail_reason,
                    acked_z = ack_d2 and ack_d2.z or nil,
                    timeouts = v_ooo_exp:stats().timeouts,
                },
                late_after_stop = {
                    ok = ev_e.ok, expired = ev_e.expired, fenced = ev_e.fenced,
                    uncertain = unc_e, why = why_e,
                    timeouts = v_late:stats().timeouts,
                },
            }
        """)
        a = summary['set_case']
        self.assertFalse(a['ok'])
        self.assertTrue(a['expired'])
        self.assertTrue(a['fenced'])
        self.assertEqual(a['fail'], 'set_receipt_timeout')
        self.assertFalse(a['acked'])
        self.assertTrue(a['possible_motion'])
        self.assertEqual(a['timeouts'], 1)
        self.assertEqual(a['receipts'], 0)
        self.assertTrue(a['stop_ok'])
        self.assertEqual(a['stop_res'], 'stop_dispatched:after_exp_set')
        self.assertEqual(a['anchor_calls'], 1)

        b = summary['stop_case']
        self.assertFalse(b['ok'])
        self.assertTrue(b['expired'])
        self.assertTrue(b['fenced'])
        self.assertFalse(b['confirmed_zero'])
        self.assertEqual(b['fail'], 'stop_receipt_timeout')
        self.assertEqual(b['confirmed_stops'], 0)
        self.assertEqual(b['pending_stops'], 0)
        self.assertEqual(b['timeouts'], 1)
        self.assertTrue(b['uncertain'])
        self.assertEqual(b['why'], 'stop_receipt_timeout')

        c = summary['zero_case']
        self.assertFalse(c['ok'])
        self.assertTrue(c['expired'])
        self.assertTrue(c['fenced'])
        self.assertEqual(c['fail'], 'set_receipt_timeout')
        self.assertTrue(c['possible_motion'])
        self.assertFalse(c['acked'])
        self.assertEqual(c['anchor_calls'], 1)
        self.assertEqual(c['stop_res'], 'stop_dispatched:after_exp_zero')
        self.assertEqual(c['confirmed_stops'], 1)
        self.assertFalse(c['uncertain'])

        d1 = summary['ooo_in_window']
        self.assertTrue(d1['fenced'])
        self.assertFalse(d1['expired'])
        self.assertEqual(d1['acked_z'], 60)
        self.assertEqual(d1['fenced_count'], 1)

        d2 = summary['ooo_expired']
        self.assertFalse(d2['ok'])
        self.assertTrue(d2['expired'])
        self.assertTrue(d2['fenced'])
        self.assertEqual(d2['fail'], 'set_receipt_timeout')
        self.assertEqual(d2['acked_z'], 60)
        self.assertEqual(d2['timeouts'], 1)

        e = summary['late_after_stop']
        self.assertFalse(e['ok'])
        self.assertTrue(e['expired'])
        self.assertTrue(e['fenced'])
        self.assertTrue(e['uncertain'])
        self.assertEqual(e['why'], 'late_set_after_stop')
        self.assertEqual(e['timeouts'], 1)

    def test_pending_stop_serializes_same_actor_handoff_and_fences_ambiguous_actor(self):
        """After a guarded STOP is dispatched, a new generation of the same actor MUST NOT dispatch
        either pose or velocity before the old STOP is confirmed; if the STOP fails/expires or view
        loss blocks anchoring, the ambiguous actor must remain fenced across all slots."""
        summary = self._run_lua(r"""
            local root = _ROOT .. '/src/authority/lua/'
            X4LAN_MOTION_BUFFER = dofile(root .. 'motion_buffer.lua')
            dofile(root .. 'motion_playback.lua')
            dofile(root .. 'company_hull_playback.lua')
            local native = dofile(root .. 'company_hull_playback_x4.lua')
            local velocity_mod = dofile(root .. 'company_cockpit_velocity.lua')
            local cockpit = dofile(root .. 'company_cockpit_playback.lua')

            local epoch = ('a'):rep(32)
            local gen1, gen2 = ('1'):rep(32), ('2'):rep(32)
            local own_actor, target_actor, sector_id, zone_id = 101, 202, 303, 404
            local zone_hex = ('0x%x'):format(zone_id)

            local function build_rig()
                local st = {
                    now = 10.0, gt = 50.0,
                    obs_matches = true,
                    pose = {x = 0, y = 0, z = 1000, yaw = 0, pitch = 0, roll = 0},
                    last_set = {x = 0, y = 0, z = 1000},
                    native_vel = {x = 0, y = 0, z = 0},
                    writes = 0, md_sets = 0, md_stops = 0,
                    hold_stops = false,
                    held_stops = {},
                    md_queue = {},
                    md_handler = nil,
                    md_active = {}, md_lease = {}, md_stopped = {},
                    faults = {}, events = {},
                }
                local view = {epoch = epoch, index = 2, actor = '0xca', code = 'TGT-002', sector_macro = 'sector_a'}
                local obs = {
                    matches = function(_, ep, frame, idx, act, code)
                        return st.obs_matches and ep == epoch and frame == 'sector_a'
                            and idx == 2 and act == '0xca' and code == 'TGT-002'
                    end,
                    is_active_pilot = function(_, idx) return st.obs_matches and idx == 2 end,
                    current_radar_range = function() return 40000 end,
                }
                local claims = {by_actor = {}, by_slot = {}, fenced_actors = {}}
                local vels, adapters = {}, {}
                for _, slot in ipairs({'cockpit', 'cockpit2'}) do
                    vels[slot] = velocity_mod.new({
                        enabled = true, slot = slot, pinned = {epoch = epoch, issued_count = 10},
                        own_index = 1, clock = function() return st.now end,
                        register = function(cb) st.md_handler = cb; return true end,
                        issue = function(args)
                            if args.op == 'set' then st.md_sets = st.md_sets + 1 end
                            if args.op == 'stop' then st.md_stops = st.md_stops + 1 end
                            if args.op == 'stop' and st.hold_stops then
                                st.held_stops[#st.held_stops + 1] = args
                            else
                                st.md_queue[#st.md_queue + 1] = args
                            end
                            return true
                        end,
                    })
                    adapters[slot] = native.new({
                        enabled = true, pinned = {epoch = epoch, issued_count = 10}, own_index = 1,
                        observer = obs, guard = function() return true end,
                        velocity = vels[slot], exclusive_claims = claims,
                    }, {
                        cockpit = function() return {actor = own_actor, sector = sector_id, zone = zone_id} end,
                        target = function() return {actor = target_actor, sector = sector_id, zone = zone_id, sector_macro = 'sector_a', code = 'TGT-002'} end,
                        read = function() return {x = st.pose.x, y = st.pose.y, z = st.pose.z, yaw = 0, pitch = 0, roll = 0} end,
                        write = function(_, _, p)
                            st.writes = st.writes + 1
                            st.pose = {x = p.x, y = p.y, z = p.z, yaw = p.yaw, pitch = p.pitch, roll = p.roll}
                            st.last_set = {x = p.x, y = p.y, z = p.z}
                            return true
                        end,
                        destination_zone = function() return zone_id end,
                        within_radar = function() return true end,
                    })
                end
                local ctrl = cockpit.new_multi({
                    enabled = true, continuous_playback = true, native_velocity = true,
                    allow_reacquire_align = true, own_index = 1,
                    slot_names = {'cockpit', 'cockpit2'}, adapters = adapters,
                    clock = function() return st.now end, game = function() return st.gt end,
                    paused = function() return false end, record = function() return true end,
                    fault = function(reason, unc, stage, slot)
                        st.faults[#st.faults + 1] = {reason = reason, unc = unc, stage = stage, slot = slot}
                    end,
                    on_event = function(kind, detail)
                        st.events[#st.events + 1] = {kind = kind, detail = detail}
                    end,
                })

                local function exec_md(args)
                    local stopped = st.md_stopped[args.slot] or 0
                    local active_ship = st.md_active[args.slot]
                    local active_lease = st.md_lease[args.slot] or 0
                    if args.op == 'set' and args.lease > stopped
                            and (active_ship == nil or (active_ship == target_actor and active_lease == args.lease)) then
                        st.native_vel = {x = args.vx, y = args.vy, z = args.vz}
                        st.md_active[args.slot] = target_actor
                        st.md_lease[args.slot] = args.lease
                        st.md_handler(nil, ('%d|set|%d|0xca|sector_a|%s|%.6f|%.6f,%.6f,%.6f|%.6f,%.6f,%.6f|1,0,0|0,1,0|0,0,1|%.6f,%.6f,%.6f'):format(
                            args.request, args.lease, zone_hex, st.gt, st.pose.x, st.pose.y, st.pose.z,
                            args.vx, args.vy, args.vz, args.vx, args.vy, args.vz))
                    elseif args.op == 'stop' and active_ship == target_actor and active_lease == args.lease then
                        local b = {x = st.pose.x, y = st.pose.y, z = st.pose.z}
                        st.pose.x, st.pose.y, st.pose.z = st.last_set.x, st.last_set.y, st.last_set.z
                        st.native_vel = {x = 0, y = 0, z = 0}
                        st.md_active[args.slot] = nil
                        st.md_stopped[args.slot] = args.lease
                        st.md_handler(nil, ('%d|stopped|%d|0xca|sector_a|%s|%.6f|%.6f,%.6f,%.6f|0,0,0|1,0,0|0,1,0|0,0,1|%.6f,%.6f,%.6f|0,0,60'):format(
                            args.request, args.lease, zone_hex, st.gt, st.pose.x, st.pose.y, st.pose.z, b.x, b.y, b.z))
                    else
                        st.md_handler(nil, ('%d|refused|%d|op'):format(args.request, args.lease))
                    end
                end

                local function drain_md()
                    local q = st.md_queue
                    st.md_queue = {}
                    for _, args in ipairs(q) do exec_md(args) end
                end

                local function step(dt)
                    st.now, st.gt = st.now + dt, st.gt + dt
                    st.pose.z = st.pose.z + st.native_vel.z * dt
                    drain_md()
                    ctrl:tick(st.now)
                end

                local seq = 0
                local function push(slot, gen, z, vz)
                    seq = seq + 1
                    return ctrl:sample(view, 1, {
                        version = 4, epoch = epoch, index = 2, generation = gen, sector_macro = 'sector_a',
                        sequence = seq, source_time = st.gt, capture_time = st.now, x = 0, y = 0, z = z,
                        real_velocity = vz and {x = 0, y = 0, z = vz} or nil,
                        attitude = {yaw = 0, pitch = 0, roll = 0},
                    }, st.now, slot)
                end

                -- Establish moving gen1 at 60 m/s on cockpit.
                local z = 1000.0
                assert(push('cockpit', gen1, z, nil))
                for _ = 1, 6 do
                    step(0.05); z = z + 6.0; step(0.05)
                    assert(push('cockpit', gen1, z, 60))
                end
                step(0.05)
                assert(st.native_vel.z == 60)

                return st, view, claims, vels, adapters, ctrl, exec_md, step, push, z
            end

            -- Path A: Pending STOP blocks gen2 pose & velocity on BOTH same slot and second slot,
            --         then confirmed STOP releases claim so gen2 cleanly binds and flies!
            local stA, viewA, claimsA, velsA, adaptersA, ctrlA, execA, stepA, pushA, zA = build_rig()
            stA.hold_stops = true
            ctrlA:end_track(viewA, 1, gen1, 'cockpit')
            assert(#stA.held_stops == 1)
            local writes_at_stop, sets_at_stop = stA.writes, stA.md_sets

            -- Advance 0.05 s (within timeout) and try gen2 on BOTH cockpit and cockpit2 BEFORE STOP confirms!
            stA.now, stA.gt = stA.now + 0.05, stA.gt + 0.05
            local ok_same, why_same = pushA('cockpit', gen2, stA.pose.z + 3, 50)
            local ok_other, why_other = pushA('cockpit2', gen2, stA.pose.z + 3, 50)
            local a_bind_same, a_bind_same_why = adaptersA.cockpit:bind({
                slot = 'cockpit', serial = 1, epoch = epoch, index = 2,
                actor = '0xca', code = 'TGT-002', sector_macro = 'sector_a', generation = gen2,
            })
            local a_bind_other, a_bind_other_why = adaptersA.cockpit2:bind({
                slot = 'cockpit2', serial = 1, epoch = epoch, index = 2,
                actor = '0xca', code = 'TGT-002', sector_macro = 'sector_a', generation = gen2,
            })
            local writes_while_pending = stA.writes - writes_at_stop
            local sets_while_pending = stA.md_sets - sets_at_stop
            local faults_while_pending = #stA.faults

            -- Now confirm the held gen1 STOP within timeout!
            execA(stA.held_stops[1])
            stA.held_stops = {}
            stA.hold_stops = false
            assert(velsA.cockpit:stats().confirmed_stops == 1)
            assert(claimsA.by_actor['0xca'] == nil and claimsA.by_slot.cockpit == nil)

            -- gen2 now cleanly binds, writes pose, and applies native velocity (50 m/s)!
            local zA2 = stA.pose.z
            assert(pushA('cockpit', gen2, zA2, nil))
            for _ = 1, 6 do
                stepA(0.05); zA2 = zA2 + 5.0; stepA(0.05)
                assert(pushA('cockpit', gen2, zA2, 50))
            end
            stepA(0.05)

            -- Path B: Held STOP expires (+2.0 s) inside callback BEFORE housekeeping ->
            --         fences BOTH original slot (closed_uncertain) AND ambiguous actor across ALL slots!
            local stB, viewB, claimsB, velsB, adaptersB, ctrlB, execB, _, pushB = build_rig()
            stB.hold_stops = true
            ctrlB:end_track(viewB, 1, gen1, 'cockpit')
            assert(#stB.held_stops == 1)
            local writes_B0, sets_B0 = stB.writes, stB.md_sets
            stB.now, stB.gt = stB.now + 2.0, stB.gt + 2.0 -- +2.0 s (> 1.5 s), NO tick()!
            execB(stB.held_stops[1]) -- Late STOP reply arrives in callback past timeout!
            local b_same_ok, b_same_why = pushB('cockpit', gen2, stB.pose.z + 3, 50)
            local b2_sess, b2_why = adaptersB.cockpit2:bind({
                slot = 'cockpit2', serial = 1, epoch = epoch, index = 2,
                actor = '0xca', code = 'TGT-002', sector_macro = 'sector_a', generation = gen2,
            })
            local b2_sample_ok, b2_sample_why = pushB('cockpit2', gen2, stB.pose.z + 3, 50)

            -- Path C1: Held STOP times out silently (+2.0 s) and slot 2 tries to bind BEFORE slot 1 ticks ->
            --          cross-slot claim tick expires slot 1 stop and fences actor immediately!
            local stC1, viewC1, claimsC1, velsC1, adaptersC1, ctrlC1 = build_rig()
            stC1.hold_stops = true
            ctrlC1:end_track(viewC1, 1, gen1, 'cockpit')
            local writes_C1, sets_C1 = stC1.writes, stC1.md_sets
            stC1.now, stC1.gt = stC1.now + 2.0, stC1.gt + 2.0 -- NO slot 1 tick!
            local c1_sess, c1_why = adaptersC1.cockpit2:bind({
                slot = 'cockpit2', serial = 1, epoch = epoch, index = 2,
                actor = '0xca', code = 'TGT-002', sector_macro = 'sector_a', generation = gen2,
            })

            -- Path C2: View-loss unanchored stop failure fences ambiguous actor across ALL slots!
            local stC2, _, claimsC2, _, adaptersC2, ctrlC2 = build_rig()
            local writes_C2, sets_C2 = stC2.writes, stC2.md_sets
            stC2.obs_matches = false
            ctrlC2:view(nil, 1, 'cockpit')
            stC2.obs_matches = true -- Even if observer reappears on slot 2, ambiguous actor stays fenced!
            local c2_sess, c2_why = adaptersC2.cockpit2:bind({
                slot = 'cockpit2', serial = 1, epoch = epoch, index = 2,
                actor = '0xca', code = 'TGT-002', sector_macro = 'sector_a', generation = gen2,
            })

            return {
                pathA = {
                    ok_same = ok_same, why_same = why_same,
                    ok_other = ok_other, why_other = why_other,
                    b_same_nil = a_bind_same == nil, b_same_why = a_bind_same_why,
                    b_other_nil = a_bind_other == nil, b_other_why = a_bind_other_why,
                    writes_while_pending = writes_while_pending,
                    sets_while_pending = sets_while_pending,
                    faults_while_pending = faults_while_pending,
                    writes_after_confirm = stA.writes - writes_at_stop,
                    sets_after_confirm = stA.md_sets - sets_at_stop,
                    gen2_vel = stA.native_vel.z,
                    closed = ctrlA:slot_stats('cockpit').closed,
                    uncertain = ctrlA:slot_stats('cockpit').velocity_cleanup_uncertain,
                },
                pathB = {
                    vel_unc = velsB.cockpit:cleanup_uncertain(),
                    confirmed_stops = velsB.cockpit:stats().confirmed_stops,
                    fenced_reason = claimsB.fenced_actors['0xca'],
                    same_ok = b_same_ok, same_why = b_same_why,
                    same_closed = ctrlB:slot_stats('cockpit').closed,
                    same_unc = ctrlB:slot_stats('cockpit').velocity_cleanup_uncertain,
                    other_bind_nil = b2_sess == nil, other_bind_why = b2_why,
                    other_sample_ok = b2_sample_ok, other_sample_why = b2_sample_why,
                    writes_after = stB.writes - writes_B0,
                    sets_after = stB.md_sets - sets_B0,
                },
                pathC1 = {
                    bind_nil = c1_sess == nil, bind_why = c1_why,
                    vel1_unc = velsC1.cockpit:cleanup_uncertain(),
                    fenced_reason = claimsC1.fenced_actors['0xca'],
                    writes_after = stC1.writes - writes_C1,
                    sets_after = stC1.md_sets - sets_C1,
                },
                pathC2 = {
                    bind_nil = c2_sess == nil, bind_why = c2_why,
                    fenced_reason = claimsC2.fenced_actors['0xca'],
                    writes_after = stC2.writes - writes_C2,
                    sets_after = stC2.md_sets - sets_C2,
                },
            }
        """)
        a = summary['pathA']
        self.assertFalse(a['ok_same'])
        self.assertEqual(a['why_same'], 'stop_pending')
        self.assertFalse(a['ok_other'])
        self.assertEqual(a['why_other'], 'stop_pending')
        self.assertTrue(a['b_same_nil'])
        self.assertEqual(a['b_same_why'], 'stop_pending')
        self.assertTrue(a['b_other_nil'])
        self.assertEqual(a['b_other_why'], 'stop_pending')
        self.assertEqual(a['writes_while_pending'], 0)
        self.assertEqual(a['sets_while_pending'], 0)
        self.assertEqual(a['faults_while_pending'], 0)
        self.assertGreater(a['writes_after_confirm'], 5)
        self.assertGreater(a['sets_after_confirm'], 0)
        self.assertAlmostEqual(a['gen2_vel'], 50.0, delta=1.0)
        self.assertFalse(a['closed'])
        self.assertFalse(a['uncertain'])

        b = summary['pathB']
        self.assertTrue(b['vel_unc'])
        self.assertEqual(b['confirmed_stops'], 0)
        self.assertEqual(b['fenced_reason'], 'stop_receipt_timeout')
        self.assertFalse(b['same_ok'])
        self.assertEqual(b['same_why'], 'velocity_cleanup_uncertain')
        self.assertTrue(b['same_closed'])
        self.assertTrue(b['same_unc'])
        self.assertTrue(b['other_bind_nil'])
        self.assertEqual(b['other_bind_why'], 'actor_fenced')
        self.assertFalse(b['other_sample_ok'])
        self.assertEqual(b['other_sample_why'], 'native_binding')
        self.assertEqual(b['writes_after'], 0)
        self.assertEqual(b['sets_after'], 0)

        c1 = summary['pathC1']
        self.assertTrue(c1['bind_nil'])
        self.assertEqual(c1['bind_why'], 'actor_fenced')
        self.assertTrue(c1['vel1_unc'])
        self.assertEqual(c1['fenced_reason'], 'stop_receipt_timeout')
        self.assertEqual(c1['writes_after'], 0)
        self.assertEqual(c1['sets_after'], 0)

        c2 = summary['pathC2']
        self.assertTrue(c2['bind_nil'])
        self.assertEqual(c2['bind_why'], 'actor_fenced')
        self.assertEqual(c2['fenced_reason'], 'anchor_observer_mismatch')
        self.assertEqual(c2['writes_after'], 0)
        self.assertEqual(c2['sets_after'], 0)


if __name__ == '__main__':
    unittest.main()
