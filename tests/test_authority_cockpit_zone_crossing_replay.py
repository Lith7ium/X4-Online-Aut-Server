"""Targeted replay of a continuous native-velocity cockpit flight across a zone boundary.

Diagnostic evidence for the one Windows recorded-flight failure at the first
zone crossing (playback_failed at stage write_state, closed_uncertain). The
real hull adapter, native velocity controller and cockpit playback run against
a fake engine with two zones split at a fixed z. Each scenario spans pending
transfer -> confirmation, or pending transfer -> loss or timeout, and reports
whether the failing tick had dispatched a native position write.
"""
import os
import re
from pathlib import Path
import unittest

try:
    from lupa import luajit21
except ImportError:  # pragma: no cover
    luajit21 = None

ROOT = Path(__file__).resolve().parents[1]

LUA = r"""
local root = _ROOT .. '/src/authority/lua/'
X4LAN_MOTION_BUFFER = dofile(root .. 'motion_buffer.lua')
dofile(root .. 'motion_playback.lua')
dofile(root .. 'company_hull_playback.lua')
local native = dofile(root .. 'company_hull_playback_x4.lua')
local velocity_mod = dofile(root .. 'company_cockpit_velocity.lua')
local cockpit = dofile(root .. 'company_cockpit_playback.lua')

local epoch, gen = ('a'):rep(32), ('1'):rep(32)
local own_index, target_index = 1, 2
local own_actor, target_actor = 101, 202
local sector_id, zone_a, zone_b, zone_c = 303, 404, 405, 406
return function(kind)
    -- At 300 m/s one 50 ms frame moves the ship 15 m; at 50 m/s only 2.5 m (tolerance 3 m).
    local speed = kind == 'slow' and 50 or 300
    local boundary_z = 1000 + 1.5 * speed + 0.5 * speed * 0.1
    local diag = {}
    DebugError = function(text) diag[#diag + 1] = text end
    local st = {
        now = 10.0, gt = 50.0, tick = 0,
        poses = {[own_actor] = {x = 0, y = 0, z = 0, yaw = 0, pitch = 0, roll = 0},
                 [target_actor] = {x = 0, y = 0, z = 1000, yaw = 0, pitch = 0, roll = 0}},
        last_set_pos = {[target_actor] = {x = 0, y = 0, z = 1000}},
        native_vel = {[target_actor] = {x = 0, y = 0, z = 0}},
        md_active = nil, md_lease = 0, md_stopped = 0, md_queue = {}, md_handler = nil,
        writes = {}, events = {}, faults = {}, md_rows = {}, end_zones = {},
        landed_zone = nil, kinds = {},
    }
    local function zone_of(p) return p.z < boundary_z and zone_a or zone_b end
    -- Zone the engine reports for the target during the current tick.
    -- By default the engine assigns the zone where SetObjectSectorPos put the ship;
    -- 'physics' re-zones from the moving native position at once.
    local function reported_zone()
        if kind == 'physics' then return zone_of(st.poses[target_actor]) end
        if kind == 'lag' then
            -- The engine still reports the zone from before the previous tick's write.
            return st.end_zones[st.tick - 2] or zone_a
        end
        if kind == 'wrong_zone' and st.landed_zone then return st.landed_zone end
        return zone_of(st.last_set_pos[target_actor])
    end
    local view = {epoch = epoch, index = target_index, actor = '0xca', code = 'TGT-002', sector_macro = 'sector_a'}
    local observer = {
        matches = function(_, ep, frame, idx, act, code)
            return ep == epoch and frame == 'sector_a' and idx == target_index and act == '0xca' and code == 'TGT-002'
        end,
        is_active_pilot = function(_, idx) return idx == target_index end,
        current_radar_range = function() return 40000 end,
    }
    -- Capture the in-game receipt logger that new_x4 installs, so its lines are formatted here too.
    local real_new, game_logger = velocity_mod.new, nil
    velocity_mod.new = function(cfg) game_logger = cfg.on_event; return {} end
    velocity_mod.new_x4({})
    velocity_mod.new = real_new
    local vel = velocity_mod.new({
        enabled = true, slot = 'cockpit', pinned = {epoch = epoch, issued_count = 10}, own_index = own_index,
        clock = function() return st.now end,
        register = function(cb) st.md_handler = cb; return true end,
        issue = function(args) st.md_queue[#st.md_queue + 1] = args; return true end,
        on_event = function(row) st.md_rows[#st.md_rows + 1] = {op = row.op, ok = row.ok, zone = row.zone,
            fail = row.fail_reason, tick = st.tick}; game_logger(row) end,
    })
    local adapter = native.new({
        enabled = true, pinned = {epoch = epoch, issued_count = 10}, own_index = own_index,
        observer = observer, guard = function() return true end, velocity = vel,
        exclusive_claims = {by_actor = {}, by_slot = {}},
    }, {
        cockpit = function() return {actor = own_actor, sector = sector_id, zone = zone_a} end,
        target = function(actor_hex)
            if actor_hex ~= '0xca' then return nil end
            return {actor = target_actor, sector = sector_id, zone = reported_zone(),
                    sector_macro = 'sector_a', code = 'TGT-002'}
        end,
        read = function(aid)
            local p = st.poses[aid]
            return {x = p.x, y = p.y, z = p.z, yaw = p.yaw, pitch = p.pitch, roll = p.roll}
        end,
        write = function(aid, sec, pose)
            assert(aid == target_actor and sec == sector_id)
            local cur = st.poses[aid]
            local anchor = cur.x == pose.x and cur.y == pose.y and cur.z == pose.z
            st.poses[aid] = {x = pose.x, y = pose.y, z = pose.z, yaw = pose.yaw, pitch = pose.pitch, roll = pose.roll}
            st.last_set_pos[aid] = {x = pose.x, y = pose.y, z = pose.z}
            st.writes[#st.writes + 1] = {tick = st.tick, z = pose.z, zone = zone_of(pose), anchor = anchor}
            if kind == 'wrong_zone' and zone_of(pose) == zone_b and not st.landed_zone then st.landed_zone = zone_c end
            return true
        end,
        destination_zone = function(_, pose) return zone_of(pose) end,
        within_radar = function() return true end,
    })
    local ctrl = cockpit.new_multi({
        enabled = true, continuous_playback = true, native_velocity = true, allow_reacquire_align = true,
        own_index = own_index, slot_names = {'cockpit'}, adapters = {cockpit = adapter},
        clock = function() return st.now end, game = function() return st.gt end,
        paused = function() return false end,
        record = function(ev)
            if ev.kind ~= 'observation' then
                st.kinds[#st.kinds + 1] = ('%s tick=%d error=%.3f raw=%s'):format(ev.kind, st.tick, tonumber(ev.error) or -1, tostring(ev.raw_error))
            end
            return true
        end,
        fault = function(reason) st.faults[#st.faults + 1] = {reason = reason, tick = st.tick} end,
        on_event = function(k, payload)
            st.events[#st.events + 1] = {kind = k, stage = payload.stage, reason = payload.reason, tick = st.tick}
        end,
    })

    local function process_md()
        local q = st.md_queue
        st.md_queue = {}
        for _, args in ipairs(q) do
            local zone_hex = ('0x%x'):format(reported_zone())
            local status = 'refused'
            local p = st.poses[target_actor]
            local before_pos, before_vel = {x = p.x, y = p.y, z = p.z}, st.native_vel[target_actor]
            if args.op == 'set' and args.zone == zone_hex and args.lease > st.md_stopped
                    and (st.md_active == nil or st.md_lease == args.lease) then
                st.native_vel[target_actor] = {x = args.vx, y = args.vy, z = args.vz}
                st.md_active, st.md_lease, status = target_actor, args.lease, 'set'
            elseif args.op == 'stop' and st.md_active and st.md_lease == args.lease and args.zone == zone_hex then
                local anchor = st.last_set_pos[target_actor]
                p.x, p.y, p.z = anchor.x, anchor.y, anchor.z
                st.native_vel[target_actor] = {x = 0, y = 0, z = 0}
                st.md_active, st.md_stopped, status = nil, args.lease, 'stopped'
            end
            local reply = ('%s|%s|%s'):format(tostring(args.request), status, tostring(args.lease))
            if status ~= 'refused' then
                local v = st.native_vel[target_actor]
                reply = reply .. ('|%s|sector_a|%s|%.6f|%.6f,%.6f,%.6f|%.6f,%.6f,%.6f|1,0,0|0,1,0|0,0,1'):format(
                    args.actor, zone_hex, st.gt, p.x, p.y, p.z, v.x, v.y, v.z)
                if status == 'set' then
                    reply = reply .. ('|%.6f,%.6f,%.6f'):format(args.vx, args.vy, args.vz)
                else
                    reply = reply .. ('|%.6f,%.6f,%.6f|%.6f,%.6f,%.6f'):format(
                        before_pos.x, before_pos.y, before_pos.z, before_vel.x, before_vel.y, before_vel.z)
                end
            end
            st.md_handler(nil, reply)
        end
    end

    local first_fault_tick, crossing_tick, confirm_tick
    local function step(dt)
        st.now, st.gt, st.tick = st.now + dt, st.gt + dt, st.tick + 1
        local v, p = st.native_vel[target_actor], st.poses[target_actor]
        p.x, p.y, p.z = p.x + v.x * dt, p.y + v.y * dt, p.z + v.z * dt
        process_md()
        ctrl:view(view, 1, 'cockpit')
        local n_diag = #diag
        ctrl:tick(st.now)
        -- 'fast_ack': MD answers within the same frame, before the next readback.
        if kind == 'fast_ack' then process_md() end
        for k = n_diag + 1, #diag do
            if not crossing_tick and diag[k]:find('event=crossing_started', 1, true) then crossing_tick = st.tick end
            if not confirm_tick and diag[k]:find('event=crossing_confirmed', 1, true) then confirm_tick = st.tick end
        end
        if not first_fault_tick and #st.faults > 0 then first_fault_tick = st.tick end
        st.end_zones[st.tick] = zone_of(st.last_set_pos[target_actor])
    end

    local seq = 0
    local function push(z, vz)
        seq = seq + 1
        return ctrl:sample(view, 1, {
            version = 4, epoch = epoch, index = target_index, generation = gen, sector_macro = 'sector_a',
            sequence = seq, source_time = st.gt, capture_time = st.now, x = 0, y = 0, z = z,
            real_velocity = vz and {x = 0, y = 0, z = vz} or nil, attitude = {yaw = 0, pitch = 0, roll = 0},
        }, st.now, 'cockpit')
    end

    local z = 1000
    assert(push(z))
    local silent_after
    for _ = 1, 60 do
        step(0.05); step(0.05)
        z = z + speed * 0.1
        if kind == 'timeout' and crossing_tick and not silent_after then silent_after = st.tick end
        if not silent_after then push(z, speed) end
        if first_fault_tick then break end
    end
    if silent_after then for _ = 1, 140 do step(0.05) end end

    local function writes_in(tick)
        local n = 0
        for _, w in ipairs(st.writes) do if w.tick == tick and not w.anchor then n = n + 1 end end
        return n
    end
    local cobalt, stops = {}, {}
    for _, line in ipairs(diag) do
        local text = line:match('COBALT_DIAG (.*)')
        if text then cobalt[#cobalt + 1] = text end
    end
    for _, row in ipairs(st.md_rows) do
        if row.op == 'stop' then stops[#stops + 1] = ('%s ok=%s zone=%s tick=%d'):format(
            row.op, tostring(row.ok), tostring(row.zone), row.tick) end
    end
    local events = {}
    for _, e in ipairs(st.events) do
        events[#events + 1] = ('%s stage=%s reason=%s tick=%d'):format(e.kind, tostring(e.stage), tostring(e.reason), e.tick)
    end
    local faults = {}
    for _, f in ipairs(st.faults) do faults[#faults + 1] = ('%s tick=%d'):format(f.reason, f.tick) end
    local refusals = 0
    for _, row in ipairs(st.md_rows) do if row.op == 'set' and row.ok == false then refusals = refusals + 1 end end
    local kinds = {}
    for _, k in ipairs(st.kinds) do
        local t = tonumber(k:match('tick=(%d+)'))
        if crossing_tick and t >= crossing_tick - 1 and t <= crossing_tick + 3 then kinds[#kinds + 1] = k end
    end
    return {
        kinds = table.concat(kinds, '\n'),
        crossing_tick = crossing_tick or -1, confirm_tick = confirm_tick or -1,
        first_fault_tick = first_fault_tick or -1,
        writes_in_fault_tick = first_fault_tick and writes_in(first_fault_tick) or -1,
        writes_in_crossing_tick = crossing_tick and writes_in(crossing_tick) or -1,
        final_z = st.poses[target_actor].z, total_writes = #st.writes, set_refusals = refusals,
        cobalt = table.concat(cobalt, '\n'), events = table.concat(events, '\n'),
        faults = table.concat(faults, '\n'), stops = table.concat(stops, '\n'),
    }
end
"""


@unittest.skipIf(luajit21 is None, 'lupa.luajit21 required')
class CockpitZoneCrossingReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = {}
        for kind in ('confirm', 'slow', 'fast_ack', 'lag', 'wrong_zone', 'timeout', 'physics'):
            lua = luajit21.LuaRuntime(unpack_returned_tuples=True)
            lua.globals()._ROOT = str(ROOT).replace('\\', '/')
            res = lua.execute(LUA)(kind)
            cls.results[kind] = {key: res[key] for key in res.keys()}

    def test_fast_crossing_reproduces_the_windows_write_state_failure(self):
        res = self.results['confirm']
        # The crossing tick dispatches exactly one playback position write into the new zone.
        self.assertEqual(res['writes_in_crossing_tick'], 1)
        self.assertIn('event=crossing_started pending=405 confirmed=404', res['cobalt'])
        # Its readback gets no acknowledged velocity (the only ack is for the old zone), so the
        # 15 m frame step exceeds the 3 m tolerance and is recorded as a position deviation.
        self.assertIn(f"position_deviation tick={res['crossing_tick'] + 1} error=15.000 raw=nil", res['kinds'])
        self.assertNotIn('crossing_confirmed', res['cobalt'])
        # The failing tick refuses before dispatch and writes no playback position (only the
        # STOP anchor), yet closes as uncertain at stage write_state, as on Windows.
        self.assertEqual(res['first_fault_tick'], res['crossing_tick'] + 1)
        self.assertEqual(res['writes_in_fault_tick'], 0)
        self.assertIn('event=refused_pending_zone_before_dispatch', res['cobalt'])
        self.assertNotIn('after_dispatch', res['cobalt'])
        self.assertIn('playback event=write_state_failed written=false dispatch=nil state=active', res['cobalt'])
        self.assertIn('closed_uncertain stage=write_state reason=playback_failed', res['events'])

    def test_stop_after_the_failed_crossing_lands_in_the_new_zone(self):
        for kind in ('confirm', 'timeout'):
            self.assertIn('stop ok=true zone=0x195', self.results[kind]['stops'], kind)

    def test_crossing_confirms_when_one_frame_stays_inside_the_tolerance(self):
        res = self.results['slow']
        self.assertIn('event=crossing_confirmed pending=nil confirmed=405', res['cobalt'])
        self.assertEqual(res['first_fault_tick'], -1)
        self.assertIn(f"readback tick={res['crossing_tick'] + 1} error=2.500 raw=nil", res['kinds'])

    def test_an_earlier_md_acknowledgement_does_not_change_the_outcome(self):
        self.assertEqual(self.results['fast_ack']['events'].splitlines()[0],
                         self.results['confirm']['events'].splitlines()[0])

    def test_other_crossing_losses_have_different_signatures(self):
        # None of these close with stage=write_state and a STOP in the new zone.
        for kind in ('lag', 'wrong_zone', 'physics'):
            res = self.results[kind]
            self.assertNotIn('stage=write_state', res['events'], kind)
            self.assertNotIn('zone=0x195', res['stops'], kind)

    def _diag(self, kind, event):
        lines = [l for l in self.results[kind]['cobalt'].splitlines() if f'event={event} ' in l]
        self.assertTrue(lines, f'{kind}: no {event} line')
        return dict(re.findall(r'(\w+)=(\S+)', lines[0]))

    @staticmethod
    def _vec(text):
        return tuple(float(v) for v in text.split(','))

    def test_crossing_logs_the_proposed_velocity_and_set_outcome(self):
        for kind in ('confirm', 'slow'):
            row = self._diag(kind, 'crossing_velocity_set')
            self.assertEqual(row['zone'], '0x195', kind)
            self.assertEqual(row['applied'], 'true', kind)
            self.assertIn(row['outcome'], ('dispatched', 'throttled_eps', 'throttled_interval'), kind)
            speed = 300.0 if kind == 'confirm' else 50.0
            x, y, z = self._vec(row['proposed'])
            self.assertAlmostEqual(z, speed, delta=1.0, msg=kind)
            self.assertEqual((x, y), (0.0, 0.0), kind)

    def test_first_readback_after_the_dropped_ack_logs_game_dt_and_vector(self):
        for kind, outcome, step in (('confirm', 'position_deviation', 15.0), ('slow', 'readback', 2.5)):
            row = self._diag(kind, 'readback_after_dropped_ack')
            self.assertEqual(row['kind'], outcome, kind)
            self.assertAlmostEqual(float(row['dt_game']), 0.05, places=4, msg=kind)
            dx, dy, dz = self._vec(row['delta'])
            self.assertAlmostEqual(dz, step, places=3, msg=kind)
            self.assertEqual((dx, dy), (0.0, 0.0), kind)
            self.assertAlmostEqual(self._vec(row['proposed'])[2], step / 0.05, delta=1.0, msg=kind)
            self.assertEqual(row['valid_now'], 'none', kind)

    def test_stop_receipt_logs_the_pre_stop_vector(self):
        row = self._diag('confirm', 'stop_receipt')
        self.assertEqual(row['zone'], '0x195')
        self.assertEqual(row['ship'], 'TGT-002')
        self.assertAlmostEqual(self._vec(row['before_vel'])[2], 300.0, delta=1.0)
        self.assertAlmostEqual(float(row['before_speed']), 300.0, delta=1.0)
        self.assertEqual(len(self._vec(row['before_pos'])), 3)

    @unittest.skipUnless(os.environ.get('COBALT_ZONE_REPLAY_VERBOSE'), 'set COBALT_ZONE_REPLAY_VERBOSE=1 for the evidence dump')
    def test_print_evidence(self):
        for kind, res in self.results.items():
            print(f'\n=== {kind}')
            for key in ('crossing_tick', 'confirm_tick', 'first_fault_tick', 'writes_in_crossing_tick',
                        'writes_in_fault_tick', 'final_z', 'total_writes', 'set_refusals'):
                print(f'{key}: {res[key]}')
            for key in ('kinds', 'cobalt', 'events', 'faults', 'stops'):
                print(f'{key}:\n  ' + (res[key] or '-').replace('\n', '\n  '))

if __name__ == '__main__':
    unittest.main()
