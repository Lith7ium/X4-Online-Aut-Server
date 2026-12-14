"""Offline ordering and cleanup check for the Windows stock sector-warp fixture.

The fixture (tools/dev/authority_windows_warp_crossing.lua) drives one isolated ship:
zone lookup, a dev MD launch at the retained velocity, a stock MD sector warp capped
at 5 m of actual displacement, two MD+FFI confirmation updates in the new zone, one
production destination SET and the production STOP. Here a fake world, fake MD and the
real company_cockpit_velocity.lua run it frame by frame. Not game evidence.
"""
import contextlib
import io
import os
from pathlib import Path
import unittest
from xml.etree import ElementTree

try:
    from lupa import luajit21
except Exception:  # pragma: no cover
    luajit21 = None

ROOT = Path(__file__).resolve().parents[1]

LUA = r"""
local kind = ...
local root = _ROOT .. '/'
local velocity_mod = dofile(root .. 'src/authority/lua/company_cockpit_velocity.lua')
local fixture_mod = dofile(root .. 'tools/dev/authority_windows_warp_crossing.lua')

local A, B, C = 404, 405, 406
local S_B = 905.844                              -- boundary distance along the heading (Windows run 2)
local DIR = {x = 0.8192, y = 0, z = 0.5735}
local n = math.sqrt(DIR.x * DIR.x + DIR.z * DIR.z)
DIR.x, DIR.z = DIR.x / n, DIR.z / n
local V = {x = 268.719, y = 0, z = 188.170}
local DT = 0.0095
local w = {now = 0, gt = 0, frame = 0, p = {x = 0, y = 0, z = 0}, v = {x = 0, y = 0, z = 0},
           zone = A, md_queue = {}, ops = {}, log = {}, md_lag = 1,
           ffi_zone_override = 0, active_lease = nil, stopped_lease = 0}
local function s_of(p) return (p.x * DIR.x + p.y * DIR.y + p.z * DIR.z) end
local function zone_at(p) return s_of(p) < S_B and A or B end
local function hex(z) return ('0x%x'):format(z) end
local function op(t) w.ops[#w.ops + 1] = t end
-- X4 reports $ship.velocity in the ship's own axes (yaw-only basis). Without a turned ship the
-- fake keeps the identity basis, where both frames are equal.
local rotated = kind:sub(1, 7) == 'rotated'
if rotated then w.yaw = 0 end
local function basis()
    local s, c = math.sin(w.yaw or 0), math.cos(w.yaw or 0)
    return {x = c, y = 0, z = -s}, {x = 0, y = 1, z = 0}, {x = s, y = 0, z = c}
end
local function local_vel(v)
    local r, u, f = basis()
    local function d(a) return v.x * a.x + v.y * a.y + v.z * a.z end
    return {x = d(r), y = d(u), z = d(f)}
end
local function basis_text(sep)
    local r, u, f = basis()
    local function t(a) return ('%.9f,%.9f,%.9f'):format(a.x, a.y, a.z) end
    return t(r) .. sep .. t(u) .. sep .. t(f)
end

local handler
local vel = velocity_mod.new({
    enabled = true, slot = 'cockpit', pinned = {epoch = 'e', issued_count = 2}, own_index = 1,
    clock = function() return w.now end,
    register = function(cb) handler = cb; return true end,
    issue = function(args) w.md_queue[#w.md_queue + 1] = {at = w.frame, vel = args}; return true end,
    on_event = function(row) if w.fx then w.fx:on_velocity_row(row) end end,
})

local function reply_velocity(args)
    local status = 'refused'
    local before_p, before_v = {x = w.p.x, y = w.p.y, z = w.p.z}, local_vel(w.v)
    if args.op == 'set' and args.zone == hex(w.zone) and kind ~= 'set_refused'
            and args.lease > w.stopped_lease and (w.active_lease == nil or w.active_lease == args.lease) then
        w.v = {x = args.vx, y = args.vy, z = args.vz}
        w.active_lease, status = args.lease, 'set'
        op('vel_set zone=' .. args.zone)
    elseif args.op == 'stop' and w.active_lease == args.lease and args.zone == hex(w.zone) then
        -- Windows runs 6/7: zeroing the velocity returns the ship to its last explicit placement.
        if w.placed then w.p = {x = w.placed.x, y = w.placed.y, z = w.placed.z} end
        w.v = {x = 0, y = 0, z = 0}
        w.active_lease, w.stopped_lease, status = nil, args.lease, 'stopped'
        op('vel_stop zone=' .. args.zone)
    else
        op('vel_refused op=' .. args.op .. ' zone=' .. tostring(args.zone))
    end
    local r = ('%s|%s|%s'):format(args.request, status, args.lease)
    if status ~= 'refused' then
        local lv = local_vel(w.v)
        r = r .. ('|%s|sector_a|%s|%.6f|%.6f,%.6f,%.6f|%.6f,%.6f,%.6f|'):format(
            args.actor, hex(w.zone), w.gt, w.p.x, w.p.y, w.p.z, lv.x, lv.y, lv.z) .. basis_text('|')
        if status == 'set' then
            r = r .. ('|%.6f,%.6f,%.6f'):format(args.vx, args.vy, args.vz)
        else
            r = r .. ('|%.6f,%.6f,%.6f|%.6f,%.6f,%.6f'):format(before_p.x, before_p.y, before_p.z, before_v.x, before_v.y, before_v.z)
        end
    end
    handler(nil, r)
end

local function v3(v) return ('%.6f,%.6f,%.6f'):format(v.x, v.y, v.z) end
-- 'stale_md': MD keeps reporting the spawn position while the ship moves (Windows run 2).
local function md_pos() return kind == 'stale_md' and {x = 0, y = 0, z = 0} or w.p end
local function reply_fixture(control, r)
    local f
    if control == 'Launch' then
        -- 'no_motion': MD acknowledges the launch but the ship does not move (Windows run 1).
        if kind ~= 'no_motion' then w.v = {x = r.vx, y = r.vy, z = r.vz} end
        op(('launch gt=%.2f'):format(w.gt))
        f = {r.request_id, 'Launched', hex(w.zone), v3(md_pos())}
    elseif control == 'Stage' then
        -- A stock same-zone warp at rest; 'stage_off' lands 2 m beside the target.
        local before = md_pos()
        local zb = hex(w.zone)
        local t = {x = r.x, y = r.y, z = r.z}
        if kind == 'stage_off' then t.x = t.x + 2 end
        -- Runs 4/5: the warp takes effect after this update; reads until then are pre-warp.
        w.pending = {p = t, zone = zone_at(t), yaw = r.yaw and kind ~= 'rotated_stage_ignored' and math.rad(r.yaw) or nil}
        w.stage_yaw = r.yaw
        op('stage')
        -- Run 4: reads in the same cue after the warp still return the pre-warp pose.
        f = {r.request_id, 'Staged', zb, zb, v3(before), v3(before), v3(w.v)}
    elseif control == 'Halt' then
        w.v = {x = 0, y = 0, z = 0}
        w.halted_once = true
        op('halt')
        f = {r.request_id, 'Halted', hex(w.zone), v3(md_pos())}
    elseif control == 'Readback' then
        op('readback zone=' .. hex(w.zone))
        f = {r.request_id, 'Readback', '2', 'ship', 'sec', hex(w.zone), 'sector_a', 'TGT', ('%.6f'):format(w.gt),
             v3(md_pos()), v3(local_vel(w.v)), basis_text('|'):match('^([^|]+)|([^|]+)|([^|]+)$')}
        f[#f + 1] = '0,0,0'
        f[#f + 1] = (('%.3f'):format(math.sqrt(w.p.x ^ 2 + w.p.y ^ 2 + w.p.z ^ 2)))
    elseif control == 'Warp' then
        local before = md_pos()
        before = {x = before.x, y = before.y, z = before.z}
        local sm = (before.x - r.p0x) * r.dx + (before.y - r.p0y) * r.dy + (before.z - r.p0z) * r.dz
        local lead = r.sb + r.margin - sm
        if hex(w.zone) ~= r.zone_a then
            f = {r.request_id, 'Refused', 'zone_not_a', hex(w.zone), ('%.4f'):format(sm)}
        elseif sm >= r.sb then
            f = {r.request_id, 'Refused', 'already_past', hex(w.zone), ('%.4f'):format(sm)}
        elseif lead > r.cap then
            f = {r.request_id, 'Refused', 'too_far', hex(w.zone), ('%.4f'):format(lead)}
        else
            local t = {x = before.x + r.dx * lead, y = before.y + r.dy * lead, z = before.z + r.dz * lead}
            local zb = hex(w.zone)
            local zt = (kind == 'tempzone' or kind == 'retry_hard') and C or zone_at(t)
            -- Windows run 9: a warp without a rotation turned the ship from 55 to 0 degrees.
            w.pending = {p = t, zone = zt, yaw = rotated and (r.keep_rotation and w.yaw or 0) or nil}
            w.warp_keep = r.keep_rotation
            if kind == 'disagree' then w.ffi_zone_override = 3 end
            op(('warp lead=%.3f zone=%s'):format(lead, hex(zt)))
            -- Run 4: the same cue still reads the pre-warp pose and parent after the warp.
            f = {r.request_id, 'Warped', r.zone_a, zb, v3(before), v3(before), v3(local_vel(w.v)), v3(local_vel(w.v)),
                 ('%.4f'):format(lead), ('%.6f'):format(w.gt)}
        end
    end
    w.fx:on_md(f)
end

local function process_md()
    local keep = {}
    for _, q in ipairs(w.md_queue) do
        -- 'late': MD is too busy to act on a warp before the ship flies across on its own.
        local lag = (kind == 'late' and q.control == 'Warp') and 60 or w.md_lag
        if w.frame - q.at >= lag then
            if q.vel then reply_velocity(q.vel) else reply_fixture(q.control, q.args) end
        else
            keep[#keep + 1] = q
        end
    end
    w.md_queue = keep
end

local logs = {}
local make = fixture_mod.new
if kind == 'retry_slow' or kind == 'retry_hard' then
    -- Several attempts in one launch: re-stage 45 m out after a setup failure.
    make = function(deps) return fixture_mod.attempts(deps, {{}, {stage_before_m = 45}, {stage_before_m = 45}}) end
end
-- The production engine functions the real anchor_live_pose() uses (company_hull_playback_x4.lua).
local engine
if kind == 'anchored' or kind == 'anchor_refused' or rotated then
    engine = {
        cockpit = function() return {actor = 1, sector = 9, zone = B} end,
        target = function(actor)
            if actor ~= '0xca' then return end
            return {actor = 0xca, sector = 9, zone = w.zone, code = 'TGT', sector_macro = 'sector_a'}
        end,
        zone_text = function(z) return hex(z) end,
        read = function() return {x = w.p.x, y = w.p.y, z = w.p.z, yaw = w.yaw or 0.9599, pitch = 0, roll = 0} end,
        destination_zone = function(_, p) return kind == 'anchor_refused' and A or zone_at(p) end,
        write = function(actor, sector, pose)
            assert(actor == 0xca and sector == 9 and pose.yaw == (w.yaw or 0.9599))
            w.p, w.placed = {x = pose.x, y = pose.y, z = pose.z}, {x = pose.x, y = pose.y, z = pose.z}
            op('anchor_write')
            return true
        end,
    }
end
w.fx = make({
    stage_yaw_deg = rotated and 55 or nil, warp_keep_heading = kind == 'rotated_keep' or nil,
    anchor_engine = engine,
    clock = function() return w.now end,
    game_time = function() return w.gt end,
    read_pose = function() return {x = w.p.x, y = w.p.y, z = w.p.z, yaw = w.yaw or 0.9599, pitch = 0, roll = 0} end,
    read_zone = function()
        if w.ffi_zone_override > 0 then w.ffi_zone_override = w.ffi_zone_override - 1; return A end
        return w.zone
    end,
    zone_at = zone_at,
    zone_text = function(z) return z and z ~= 0 and hex(z) or nil end,
    md = function(control, args) w.md_queue[#w.md_queue + 1] = {at = w.frame, control = control, args = args}; return true end,
    velocity = vel,
    binding = {epoch = 'e', index = 2, actor = '0xca', sector_macro = 'sector_a', code = 'TGT', generation = string.rep('2', 32)},
    log = function(k, kv)
        local parts = {k}
        local keys = {}
        for key in pairs(kv or {}) do keys[#keys + 1] = key end
        table.sort(keys)
        for _, key in ipairs(keys) do parts[#parts + 1] = key .. '=' .. tostring(kv[key]) end
        logs[#logs + 1] = table.concat(parts, ' ')
    end,
    velocity_vec = V, index = 2, hold_s = 0.1,
    -- Stage 60 m before the boundary: at the measured ~65 m/s^2 the ship still crosses near
    -- 316 m/s, inside 95-102 % of the retained 328.05 m/s.
    stage_before_m = 60, brake_mps2 = 65, speed_min_mps = 311.65, speed_max_mps = 334.6,
})

for _ = 1, 3000 do
    w.frame, w.now, w.gt = w.frame + 1, w.now + DT, w.gt + DT
    if w.pending then
        w.yaw = w.pending.yaw or w.yaw
        w.p, w.zone, w.placed, w.pending = w.pending.p, w.pending.zone, w.pending.p, nil
    end
    w.p = {x = w.p.x + w.v.x * DT, y = w.p.y + w.v.y * DT, z = w.p.z + w.v.z * DT}
    -- The pilotless ship brakes any set velocity at about 66 m/s^2 (Windows run 2).
    local sp = math.sqrt(w.v.x ^ 2 + w.v.y ^ 2 + w.v.z ^ 2)
    if sp > 0 then
        local hard = kind == 'slow' or (kind == 'retry_slow' and not w.halted_once)
        local k = math.max(0, sp - (hard and 400 or 66) * DT) / sp
        w.v = {x = w.v.x * k, y = w.v.y * k, z = w.v.z * k}
    end
    -- Stock physics re-zones a ship that flies across the boundary on its own.
    if w.zone == A and s_of(w.p) >= S_B then w.zone = B; op('physics_rezone') end
    process_md()
    w.fx:tick()
    if w.fx:done() and #w.md_queue == 0 then break end
end

local summary = w.fx:summary()
local keys = {}
for k in pairs(summary) do keys[#keys + 1] = k end
table.sort(keys)
local flat = {}
for _, k in ipairs(keys) do flat[#flat + 1] = k .. '=' .. tostring(summary[k]) end
return {
    ops = table.concat(w.ops, '\n'), logs = table.concat(logs, '\n'), summary = table.concat(flat, '\n'),
    stage_yaw = w.stage_yaw or 'none', warp_keep = tostring(w.warp_keep), done = w.fx:done(), speed = math.sqrt(w.v.x ^ 2 + w.v.y ^ 2 + w.v.z ^ 2), zone = hex(w.zone),
}
"""


@unittest.skipIf(luajit21 is None, 'lupa.luajit21 required')
class WarpCrossingFixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = {}
        for kind in ('ok', 'tempzone', 'late', 'set_refused', 'disagree', 'no_motion', 'stale_md', 'stage_off', 'slow',
                     'retry_slow', 'retry_hard', 'anchored', 'anchor_refused', 'rotated', 'rotated_keep',
                     'rotated_stage_ignored'):
            lua = luajit21.LuaRuntime(unpack_returned_tuples=True)
            lua.globals()._ROOT = str(ROOT).replace('\\', '/')
            res = lua.execute(LUA, kind)
            cls.r[kind] = {k: res[k] for k in res.keys()}
            cls.r[kind]['summary_map'] = dict(
                line.split('=', 1) for line in cls.r[kind]['summary'].splitlines() if '=' in line)

    def ops(self, kind):
        return self.r[kind]['ops'].splitlines()

    def test_happy_path_runs_in_order_and_ends_stopped_in_the_new_zone(self):
        res, s = self.r['ok'], self.r['ok']['summary_map']
        self.assertTrue(res['done'])
        self.assertEqual(s['outcome'], 'endpoint', res['logs'])
        ops = [o.split(' ')[0] for o in self.ops('ok')]
        # Stage at rest, one verifying readback, one launch, one warp, two confirmation
        # readbacks, one SET, the hold readback and one STOP.
        # Two later readbacks after the STOP tell a stale receipt position from a snap-back.
        self.assertEqual(ops, ['stage', 'readback', 'launch', 'warp', 'readback', 'readback', 'vel_set',
                               'readback', 'vel_stop', 'readback', 'readback'], res['ops'])
        for n in (1, 2):
            self.assertEqual(s[f'post_stop{n}_md_zone'], '0x195')
            self.assertLessEqual(float(s[f'post_stop{n}_md_ffi_m']), 0.01)
            self.assertEqual(float(s[f'post_stop{n}_md_speed']), 0.0)
            self.assertAlmostEqual(float(s[f'post_stop{n}_from_receipt_m']), 0.0, delta=0.01)
        self.assertGreaterEqual(float(s['post_stop2_after_s']), 0.5)
        # The launch waits until game time has advanced (run 1 launched at 0.00 and never moved).
        self.assertGreaterEqual(float(self.ops('ok')[2].split('gt=')[1]), 2.0)
        self.assertLessEqual(float(self.ops('ok')[3].split('lead=')[1].split(' ')[0]), 5.0)
        # Staged 60 m before the boundary in zone A, verified by MD and FFI at rest.
        self.assertAlmostEqual(float(s['stage_s']), 905.844 - 60, delta=0.05)
        self.assertEqual((s['stage_md_zone'], s['stage_ffi_zone']), ('0x194', '0x194'))
        self.assertLessEqual(float(s['stage_md_ffi_m']), 0.01)
        self.assertLessEqual(float(s['stage_target_m']), 0.01)
        self.assertLess(float(s['stage_md_speed']), 1.0)
        # The braked ship still enters the crossing speed window; MD reports both sides of the warp.
        self.assertTrue(311.65 <= float(s['window_ffi_mps']) <= 334.6, s['window_ffi_mps'])
        self.assertTrue(311.65 <= float(s['warp_speed_before']) <= 328.1, s['warp_speed_before'])
        self.assertEqual(s['warp_speed_before'], s['warp_speed_after'])
        # The warp is judged from later updates: the requested displacement is the lead, the
        # first confirmation sees zone B within one frame of travel of the warp target.
        self.assertLessEqual(float(s['warp_displacement_m']), 5.0)
        self.assertEqual(s['warp_displacement_m'], s['warp_lead'])
        self.assertEqual(s['warp_zone_before'], '0x194')
        self.assertEqual(s['confirm1_md_zone'], '0x195')
        self.assertLess(float(s['confirm1_from_target_m']), 2 * 328.1 * 0.0095)
        self.assertEqual(s['stage_md_after'], '0.000000,0.000000,0.000000')
        self.assertIn('vel_set zone=0x195', res['ops'])
        self.assertIn('vel_stop zone=0x195', res['ops'])
        self.assertNotIn('physics_rezone', res['ops'])
        self.assertEqual(res['speed'], 0)
        self.assertEqual(res['zone'], '0x195')
        for key in ('zone_a', 'zone_b', 'boundary_s', 'warp_lead', 'confirm1_md_ffi_m', 'confirm2_md_ffi_m',
                    'proposed', 'set_outcome', 'acked', 'pre_stop_local', 'pre_stop_speed', 'stop_pos', 'stop_zone'):
            self.assertIn(key, s, key)
        self.assertEqual((s['zone_a'], s['zone_b'], s['stop_zone']), ('0x194', '0x195', '0x195'))
        self.assertEqual(s['set_outcome'], 'dispatched')
        self.assertAlmostEqual(float(s['boundary_s']), 905.844, delta=0.05)
        self.assertEqual(s['proposed'], '268.719,0.000,188.170')
        self.assertEqual(float(s['confirm1_md_ffi_m']), 0.0)
        self.assertTrue(300.0 < float(s['pre_stop_speed']) < 328.1, s['pre_stop_speed'])
        # Without an anchor write the STOP returns the ship to the warp target (runs 6/7).
        self.assertEqual(s['anchor_mode'], 'read_only')
        self.assertEqual(s['stop_verdict'], 'stop_anchor_drift')
        self.assertEqual(s['stop_pos'], s['warp_target'])
        self.assertGreater(float(s['anchor_drift_m']), 25.0)

    def test_the_production_anchor_write_before_the_stop_keeps_the_ship_where_it_was(self):
        res, s = self.r['anchored'], self.r['anchored']['summary_map']
        self.assertEqual((s['outcome'], s['anchor_mode']), ('endpoint', 'production_write'), res['logs'])
        ops = [o.split(' ')[0] for o in self.ops('anchored')]
        # Same order and measurements as before, with one position write right before the STOP.
        self.assertEqual(ops, ['stage', 'readback', 'launch', 'warp', 'readback', 'readback', 'vel_set',
                               'readback', 'anchor_write', 'vel_stop', 'readback', 'readback'], res['ops'])
        self.assertEqual((s['stop_verdict'], s['stop_pos']), ('accepted', s['anchor_pos']))
        self.assertLessEqual(float(s['anchor_drift_m']), 0.001)
        # MD acts one update after the write; the ship returns only that one frame of travel.
        self.assertAlmostEqual(float(s['snapback_m']), float(s['pre_stop_speed']) * 0.0095, delta=0.05)
        self.assertGreater(float(s['anchor_from_warp_target_m']), 25.0)
        for n in (1, 2):
            self.assertEqual(s[f'post_stop{n}_md_pos'], s['anchor_pos'])
            self.assertEqual(s[f'post_stop{n}_md_zone'], '0x195')
            self.assertEqual(float(s[f'post_stop{n}_from_anchor_m']), 0.0)
            self.assertEqual(float(s[f'post_stop{n}_md_speed']), 0.0)
        self.assertEqual(res['speed'], 0)

    def test_a_plain_warp_resets_the_heading_but_not_the_direction_of_travel(self):
        res, s = self.r['rotated'], self.r['rotated']['summary_map']
        self.assertEqual((s['outcome'], s['stop_verdict']), ('endpoint', 'accepted'), res['logs'])
        self.assertEqual((res['stage_yaw'], res['warp_keep'], s['warp_heading_mode']), (55, 'nil', 'none'))
        self.assertAlmostEqual(float(s['stage_nose_deg']), 55.0, delta=0.01)
        for key in ('confirm1', 'confirm2', 'hold', 'post_stop1', 'post_stop2'):
            self.assertAlmostEqual(float(s[f'{key}_nose_deg']), 0.0, delta=0.01, msg=key)
        for key in ('confirm1_vel_deg', 'confirm2_vel_deg', 'hold_vel_deg', 'cross_move_deg'):
            self.assertAlmostEqual(float(s[key]), 55.0, delta=0.02, msg=key)
        self.assertEqual(res['speed'], 0)

    def test_a_warp_that_keeps_the_heading_records_each_velocity_frame(self):
        res, s = self.r['rotated_keep'], self.r['rotated_keep']['summary_map']
        self.assertEqual((s['outcome'], s['stop_verdict']), ('endpoint', 'accepted'), res['logs'])
        self.assertEqual((res['warp_keep'], s['warp_heading_mode']), ('1', 'keep'))
        for key in ('stage', 'confirm1', 'confirm2', 'hold', 'post_stop1', 'post_stop2'):
            self.assertAlmostEqual(float(s[f'{key}_nose_deg']), 55.0, delta=0.01, msg=key)
        for key in ('confirm1', 'confirm2', 'hold'):
            self.assertAlmostEqual(float(s[f'{key}_vel_deg']), 55.0, delta=0.02, msg=key)
            # The raw value is along the ship's nose, so read as sector axes it points at 0 degrees.
            self.assertAlmostEqual(float(s[f'{key}_raw_vel_deg']), 0.0, delta=0.02, msg=key)
        # Measured from two MD positions, so independent of every velocity read.
        self.assertAlmostEqual(float(s['cross_move_deg']), 55.0, delta=0.02)

    def test_a_ship_that_was_not_turned_by_the_stage_is_not_launched(self):
        res, s = self.r['rotated_stage_ignored'], self.r['rotated_stage_ignored']['summary_map']
        self.assertEqual((s['outcome'], s['first_failed'], s['failed_by']), ('failed', 'stage_verify', 'heading'), res['logs'])
        self.assertNotIn('launch', res['ops'])
        self.assertEqual(res['ops'].count('halt'), 1)

    def test_the_stage_is_sent_without_a_heading_by_default(self):
        self.assertEqual(self.r['anchored']['stage_yaw'], 'none')

    def test_the_md_turns_the_ship_only_on_request(self):
        source = (ROOT / 'tools/dev/authority_windows_cockpit_velocity_probe.xml').read_text(encoding='utf-8')
        cues = {c.get('name'): c for c in ElementTree.fromstring(source).iter('cue')}
        for cue, argument, rotation in (
                ('Stage', '$r.$yaw?', {'yaw': '($r.$yaw)deg', 'pitch': '0deg', 'roll': '0deg'}),
                # The ship's own sector rotation, read right before the warp. Without the request X4
                # gets no rotation, like production ApplyPose.
                ('Warp', '$r.$keep_rotation?', {'value': '$rotBefore'})):
            branch, = [b for b in cues[cue].iter('do_if') if b.get('value') == argument]
            self.assertEqual([w.find('rotation').attrib for w in branch.iter('warp')], [rotation])
            warps = list(cues[cue].iter('warp'))
            self.assertEqual([w.find('rotation') is not None for w in warps], [True, False], cue)
            self.assertEqual(warps[0].find('position').attrib, warps[1].find('position').attrib)

    def test_a_refused_anchor_never_sends_an_unanchored_stop(self):
        res, s = self.r['anchor_refused'], self.r['anchor_refused']['summary_map']
        self.assertEqual((s['outcome'], s['first_failed']), ('failed', 'stop_not_dispatched'), res['logs'])
        self.assertEqual(s['anchor_refusal'], 'anchor_destination_zone_mismatch')
        self.assertNotIn('anchor_write', res['ops'])
        self.assertNotIn('vel_stop', res['ops'])
        self.assertEqual(res['ops'].count('halt'), 1)
        self.assertEqual(res['speed'], 0)

    def test_the_production_engine_is_captured_without_changing_the_module(self):
        lua = luajit21.LuaRuntime(unpack_returned_tuples=True)
        lua.globals()._ROOT = str(ROOT).replace('\\', '/')
        same, write, enabled, failed = lua.execute(r'''
            local fx = dofile(_ROOT .. '/tools/dev/authority_windows_warp_crossing.lua')
            local hull = {}
            hull.new = function() error('must not start a playback session') end
            hull.new_x4 = function(o) hull.seen = o.enabled; return hull.new(o, {write = 'production write'}) end
            local real = hull.new
            local engine = fx.production_engine(hull)
            local broken = {new = real, new_x4 = function() error('no ffi') end}
            local none = fx.production_engine(broken)
            return hull.new == real and broken.new == real, engine.write, hull.seen, none == nil
        ''')
        self.assertEqual((same, write, enabled, failed), (True, 'production write', True, True))
        # The capture relies on the production constructor handing its engine to M.new.
        source = (ROOT / 'src/authority/lua/company_hull_playback_x4.lua').read_text(encoding='utf-8')
        self.assertIn('return M.new(options, {', source)

    def test_warp_into_an_unexpected_zone_halts_without_a_set(self):
        res, s = self.r['tempzone'], self.r['tempzone']['summary_map']
        self.assertEqual((s['outcome'], s['first_failed']), ('failed', 'warp_zone'), res['logs'])
        self.assertNotIn('vel_set', res['ops'])
        self.assertEqual(self.ops('tempzone')[-1], 'halt')
        self.assertEqual(res['ops'].count('halt'), 1)
        self.assertEqual(res['speed'], 0)

    def test_a_late_md_misses_the_window_and_halts(self):
        res, s = self.r['late'], self.r['late']['summary_map']
        self.assertEqual((s['outcome'], s['first_failed']), ('failed', 'missed_warp_window'), res['logs'])
        self.assertEqual(s['failed_by'], 'ffi_zone')
        self.assertIn('physics_rezone', res['ops'])
        self.assertNotIn('warp lead', res['ops'])
        self.assertNotIn('vel_set', res['ops'])
        self.assertEqual(res['ops'].count('halt'), 1)
        self.assertEqual(res['speed'], 0)

    def test_a_refused_destination_set_still_ends_halted(self):
        res, s = self.r['set_refused'], self.r['set_refused']['summary_map']
        self.assertEqual((s['outcome'], s['first_failed']), ('failed', 'destination_set_refused'), res['logs'])
        self.assertEqual(res['ops'].count('halt'), 1)
        self.assertEqual(res['speed'], 0)

    def test_md_and_ffi_zone_disagreement_stops_before_the_set(self):
        res, s = self.r['disagree'], self.r['disagree']['summary_map']
        self.assertEqual((s['outcome'], s['first_failed']), ('failed', 'confirm_update'), res['logs'])
        self.assertNotIn('vel_set', res['ops'])
        self.assertEqual(res['ops'].count('halt'), 1)
        self.assertEqual(res['speed'], 0)

    def test_a_launch_without_motion_fails_fast_and_halts(self):
        res, s = self.r['no_motion'], self.r['no_motion']['summary_map']
        self.assertEqual((s['outcome'], s['first_failed']), ('failed', 'launch_no_motion'), res['logs'])
        self.assertLess(float(s['failed_elapsed_s']), 1.0)
        self.assertNotIn('warp lead', res['ops'])
        self.assertEqual(res['ops'].count('halt'), 1)

    def test_a_stale_md_position_fails_the_stage_check_before_the_launch(self):
        res, s = self.r['stale_md'], self.r['stale_md']['summary_map']
        self.assertEqual((s['outcome'], s['first_failed']), ('failed', 'stage_verify'), res['logs'])
        self.assertNotIn('launch', res['ops'])
        self.assertNotIn('warp lead', res['ops'])
        self.assertEqual(res['ops'].count('halt'), 1)
        self.assertEqual(res['speed'], 0)

    def test_a_stage_off_target_is_not_launched(self):
        res, s = self.r['stage_off'], self.r['stage_off']['summary_map']
        self.assertEqual((s['outcome'], s['first_failed']), ('failed', 'stage_verify'), res['logs'])
        self.assertAlmostEqual(float(s['failed_target_m']), 2.0, delta=0.01)
        self.assertNotIn('launch', res['ops'])
        self.assertEqual(res['ops'].count('halt'), 1)
        self.assertEqual(res['speed'], 0)

    def test_a_ship_below_the_speed_window_is_not_warped(self):
        res, s = self.r['slow'], self.r['slow']['summary_map']
        self.assertEqual((s['outcome'], s['first_failed']), ('failed', 'speed_window'), res['logs'])
        self.assertLess(float(s['failed_ffi_mps']), 311.65)
        self.assertNotIn('warp lead', res['ops'])
        self.assertEqual(res['ops'].count('halt'), 1)
        self.assertEqual(res['speed'], 0)

    def test_a_setup_failure_is_retried_from_a_re_staged_start_in_the_same_launch(self):
        res, s = self.r['retry_slow'], self.r['retry_slow']['summary_map']
        # Attempt 1 keeps its own first failure; attempt 2 re-stages 45 m out and crosses.
        self.assertEqual((s['outcome'], s['first_failed']), ('failed', 'speed_window'), res['logs'])
        self.assertEqual((s['attempts'], s['final_outcome']), ('2', 'endpoint'))
        self.assertEqual(s['a2_outcome'], 'endpoint')
        self.assertAlmostEqual(float(s['a2_boundary_s']) - float(s['a2_stage_s']), 45.0, delta=0.05)
        self.assertEqual(s['a2_confirm1_md_zone'], '0x195')
        ops = [o.split(' ')[0] for o in self.ops('retry_slow')]
        self.assertEqual(ops, ['stage', 'readback', 'launch', 'halt', 'stage', 'readback', 'launch', 'warp',
                               'readback', 'readback', 'vel_set', 'readback', 'vel_stop', 'readback', 'readback'],
                         res['ops'])
        self.assertIn('attempt=2', res['logs'])
        self.assertEqual(res['speed'], 0)

    def test_a_failure_after_the_crossing_warp_is_not_retried(self):
        res, s = self.r['retry_hard'], self.r['retry_hard']['summary_map']
        self.assertEqual((s['first_failed'], s['attempts'], s['final_outcome']), ('warp_zone', '1', 'failed'))
        self.assertEqual(res['ops'].count('stage'), 1)
        self.assertEqual(res['ops'].count('halt'), 1)

    def test_the_ship_heading_reaches_the_lua_config_only_when_given(self):
        import authority_windows_cockpit_velocity_trial as trial
        lua = luajit21.LuaRuntime(unpack_returned_tuples=True)
        for yaw, keep in ((None, False), (55.0, False), (-90.0, True)):
            cfg = lua.execute('return {\n' + trial.warp_config_lines(True, yaw, keep) + '}')
            self.assertEqual((cfg['warp_crossing'], cfg['warp_stage_yaw_deg'], cfg['warp_keep_heading']),
                             (True, yaw, keep))
            self.assertEqual(cfg['warp_velocity'], trial.WARP_VELOCITY)
        wiring = (ROOT / 'tools/dev/authority_windows_cockpit_velocity_x4.lua').read_text(encoding='utf-8')
        self.assertIn('stage_yaw_deg = cfg.warp_stage_yaw_deg,', wiring)
        self.assertIn('warp_keep_heading = cfg.warp_keep_heading,', wiring)

    def test_the_ship_heading_option_is_checked_before_anything_starts(self):
        import authority_windows_cockpit_velocity_trial as trial
        base = ['--out', 'unused', '--network-dll', 'missing.dll', '--recorded-flight', 'missing.json', '--snapshot', 'missing.gz']
        for extra, message in ((['--warp-keep-heading'], '--warp-keep-heading needs --warp-crossing'),
                               (['--warp-ship-yaw', '55'], '--warp-ship-yaw needs --warp-crossing'),
                               (['--warp-crossing', '--warp-ship-yaw', '181'], 'between -180 and 180'),
                               (['--warp-crossing', '--warp-ship-yaw', 'nan'], 'between -180 and 180')):
            err = io.StringIO()
            with contextlib.redirect_stderr(err), self.assertRaises(SystemExit):
                trial.main(base + extra)
            self.assertIn(message, err.getvalue())

    @unittest.skipUnless(os.environ.get('COBALT_WARP_VERBOSE'), 'set COBALT_WARP_VERBOSE=1 for the dump')
    def test_print(self):
        for kind, res in self.r.items():
            print(f'\n=== {kind}\n{res["ops"]}\n--\n{res["logs"]}\n--\n{res["summary"]}')


if __name__ == '__main__':
    unittest.main()
