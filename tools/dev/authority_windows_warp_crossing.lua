-- Dev-only Windows fixture for the stock sector-warp zone-crossing experiment.
-- One isolated remote ship; no playback, receiver or raw cross-zone position writer.
-- 1. Zones by lookup only: A is the ship's zone, B the first other zone along the
--    retained heading (GetZoneAt), with the boundary bisected to 2 cm.
-- 2. A dev MD action launches the ship at the retained velocity inside A.
-- 3. A stock MD sector warp moves it just past the boundary. MD computes the target
--    from the ship's position at warp time and refuses when the actual displacement
--    would exceed cap_m, when the ship is no longer in A, or when it is already past.
-- 4. Two later updates read MD and FFI independently; both must report B at the same
--    position (within cap_m) before one destination SET goes through the production
--    velocity module. The proposed, acknowledged and pre-STOP vectors are kept, and the
--    production STOP ends the run. Every failure after the launch ends with a dev halt.
local M = {}

local function dot(a, b) return a.x * b.x + a.y * b.y + a.z * b.z end
local function sub(a, b) return {x = a.x - b.x, y = a.y - b.y, z = a.z - b.z} end
local function along(p, d, s) return {x = p.x + d.x * s, y = p.y + d.y * s, z = p.z + d.z * s} end
local function norm(a) return math.sqrt(dot(a, a)) end
local function v3(v, fmt)
    fmt = fmt or '%.3f'
    return v and (fmt .. ',' .. fmt .. ',' .. fmt):format(v.x, v.y, v.z) or 'none'
end
local function parse_vec(s)
    local x, y, z = (s or ''):match('^([^,]+),([^,]+),([^,]+)$')
    x, y, z = tonumber(x), tonumber(y), tonumber(z)
    if x and y and z then return {x = x, y = y, z = z} end
end
local function to_sector(lv, right, up, fwd)
    if not (lv and right and up and fwd) then return nil end
    return {
        x = lv.x * right.x + lv.y * up.x + lv.z * fwd.x,
        y = lv.x * right.y + lv.y * up.y + lv.z * fwd.y,
        z = lv.x * right.z + lv.y * up.z + lv.z * fwd.z,
    }
end

-- Compass heading in sector axes (0 = +z, 90 = +x); none when the vector is too short to have one.
local function heading(a)
    if not a or a.x * a.x + a.z * a.z < 1e-4 then return nil end
    return math.deg(math.atan2(a.x, a.z))
end
local function deg(h) return h and ('%.4f'):format(h) or 'none' end

function M.new(d)
    local cap = d.cap_m or 5.0
    local margin = d.margin_m or 0.25
    local scan_m = d.scan_m or 4000
    local hold_s = d.hold_s or 0.3
    local min_approach = d.min_approach_m or 40
    -- Windows run 1 launched at game time 0.00, right after the load, and the ship never
    -- moved. Wait for the game clock to advance, then require motion within motion_check_s.
    local settle_s = d.settle_s or 2.0
    local motion_check_s = d.motion_check_s or 0.5
    -- Windows runs 2 and 3: the pilotless ship braked the launch at about 65 m/s^2 and stopped
    -- 85.7 m short of the boundary; re-sending the same launch had no effect. Optionally stage
    -- the ship at rest stage_before_m before the boundary (stock same-zone warp, verified by
    -- MD and FFI) and require the crossing speed window before the warp.
    local stage_before_m = d.stage_before_m
    local brake = d.brake_mps2
    local speed_min, speed_max = d.speed_min_mps, d.speed_max_mps
    local stage_tol = d.stage_tol_m or 0.5
    local post_stage_settle_s = d.post_stage_settle_s or 0.5
    -- Run 2 also had MD read 0,0,1200 after 820 m of FFI progress, and the Warp cue measures
    -- progress from that MD position. Compare MD and FFI every md_check_s during the approach.
    local md_check_s = d.md_check_s or 0.5
    -- Runs 1 to 8 crossed with an unturned ship, where X4's ship-axes $ship.velocity equals the
    -- sector velocity. Optionally turn the staged ship. Run 9: the crossing warp, which like
    -- production ApplyPose gives no rotation, then turned the ship from 55 back to 0 degrees.
    -- warp_keep_heading passes the ship's own rotation at warp time instead.
    local stage_yaw = d.stage_yaw_deg
    local keep_rotation = d.warp_keep_heading and 1 or nil
    local v = d.velocity_vec
    local speed = norm(v)
    local dir = {x = v.x / speed, y = v.y / speed, z = v.z / speed}
    local fx = {stage = 'scan'}
    local out = {outcome = 'running', proposed = v3(v), speed_mps = ('%.3f'):format(speed)}
    local rid_n, pending, basis = 0, {}, nil
    local p0, zone_a, zone_b, at, bt, s_b
    local stage_started, halted, stop_requested = d.clock(), false, false
    local confirm, set_row, stop_row, hold_start
    local settle_from, approach_t0, approach_s0, last_progress_log, last_progress_s
    local last_md_check, md_check_pending, stage_pt, staged, prev_s, prev_t, warp_target

    local function log(kind, kv) d.log('warp_' .. kind, kv or {}) end
    -- Game time is constant within one update; the real-time clock is not (run 5).
    local function frame() return d.game_time and d.game_time() or d.clock() end
    -- Nose, converted velocity and raw velocity read as if it were in sector axes, each as a heading.
    local function record_headings(key, f)
        local raw, right, up, fwd = parse_vec(f[11]), parse_vec(f[12]), parse_vec(f[13]), parse_vec(f[14])
        local nose = heading(fwd)
        out[key .. '_nose_deg'] = deg(nose)
        out[key .. '_vel_deg'] = deg(heading(to_sector(raw, right, up, fwd)))
        out[key .. '_raw_vel_deg'] = deg(heading(raw))
        log('headings', {at = key, nose = out[key .. '_nose_deg'], vel = out[key .. '_vel_deg'],
                         raw_vel = out[key .. '_raw_vel_deg']})
        return nose
    end
    local function goto_stage(name)
        fx.stage, stage_started = name, d.clock()
        log('stage', {stage = name})
    end
    local function request(control, args, purpose)
        rid_n = rid_n + 1
        args.request_id = (d.rid_prefix or 'wx-') .. rid_n
        args.index = d.index
        pending[args.request_id] = {purpose = purpose, control = control, pose = args._pose, zone = args._zone}
        args._pose, args._zone = nil, nil
        d.md(control, args)
        return args.request_id
    end
    -- The position write production's anchor_live_pose() does just before a STOP, through the
    -- same production engine functions (company_hull_playback_x4.lua). Runs 6/7 only read the
    -- position here and X4 returned the ship 104 m to the warp target. The observer, guard and
    -- exclusive-slot checks are left out: this fixture has no playback session.
    local function production_anchor()
        local e = d.anchor_engine
        local ok_c, c = pcall(e.cockpit)
        local ok_t, t = pcall(e.target, d.binding.actor)
        if not (ok_c and c and ok_t and t) then return false, 'anchor_cockpit_or_target_unavailable' end
        if t.actor == c.actor or t.sector ~= c.sector then return false, 'anchor_target_changed' end
        if t.sector_macro ~= d.binding.sector_macro or t.code ~= d.binding.code then
            return false, 'anchor_target_identity_changed'
        end
        local zt = e.zone_text(t.zone)
        if not zt or zt ~= bt then return false, 'anchor_target_zone_changed' end
        local ok_r, live = pcall(e.read, t.actor)
        if not (ok_r and live) then return false, 'anchor_read_failed' end
        for _, k in ipairs({'x', 'y', 'z', 'yaw', 'pitch', 'roll'}) do
            local n = live[k]
            if type(n) ~= 'number' or n ~= n or math.abs(n) == math.huge then return false, 'anchor_read_failed' end
        end
        local ok_z, zone = pcall(e.destination_zone, t.sector, live)
        if not ok_z or zone ~= t.zone then return false, 'anchor_destination_zone_mismatch' end
        local ok_w, written = pcall(e.write, t.actor, t.sector, live)
        if not ok_w or written ~= true then return false, 'anchor_write_failed' end
        fx.anchor = live
        out.anchor_pos, out.anchor_zone = v3(live), zt
        out.anchor_game_time = ('%.5f'):format(frame())
        out.anchor_from_warp_target_m = warp_target and ('%.4f'):format(norm(sub(live, warp_target))) or 'none'
        log('anchor_write', {pos = out.anchor_pos, zone = zt, game_time = out.anchor_game_time,
                             from_warp_target_m = out.anchor_from_warp_target_m})
        return {x = live.x, y = live.y, z = live.z, yaw = live.yaw, pitch = live.pitch, roll = live.roll,
                zone = zt, actor = d.binding.actor, sector_macro = d.binding.sector_macro}
    end
    out.warp_heading_mode = keep_rotation and 'keep' or 'none'
    out.anchor_mode = d.anchor_engine and 'production_write' or 'read_only'
    local function live_anchor()
        if d.anchor_engine then
            local pose, why = production_anchor()
            if not pose then
                out.anchor_refusal = out.anchor_refusal or why
                log('anchor_refused', {why = why})
            end
            return pose, why
        end
        local p = d.read_pose()
        local zt = d.zone_text(d.read_zone())
        if not (p and zt) then return false, 'anchor_unavailable' end
        return {x = p.x, y = p.y, z = p.z, yaw = p.yaw, pitch = p.pitch, roll = p.roll,
                zone = zt, actor = d.binding.actor, sector_macro = d.binding.sector_macro}
    end

    local function fail(check, kv)
        if out.first_failed then return end
        out.outcome, out.first_failed = 'failed', check
        kv = kv or {}
        kv.check = check
        for k, val in pairs(kv) do out['failed_' .. k] = tostring(val) end
        log('failed', kv)
        if fx.stage ~= 'scan' and fx.stage ~= 'launch_pending' or fx.launch_sent then
            if set_row and not stop_requested then
                stop_requested = true
                pcall(d.velocity.stop, d.velocity, live_anchor, 'fixture_failed')
            end
            if not halted then
                halted = true
                request('Halt', {}, 'halt')
            end
        end
        goto_stage(halted and 'halting' or 'done')
    end

    local function scan()
        p0 = d.read_pose()
        zone_a = d.read_zone()
        at = zone_a and d.zone_text(zone_a)
        if not (p0 and at) then return fail('start_pose_or_zone') end
        local looked = d.zone_at(p0)
        if looked ~= zone_a then return fail('start_zone_lookup', {lookup = tostring(d.zone_text(looked))}) end
        local hi
        for s = 1, scan_m do
            if d.zone_at(along(p0, dir, s)) ~= zone_a then hi = s; break end
        end
        if not hi then return fail('no_boundary_within_scan', {scan_m = scan_m}) end
        local lo = hi - 1
        while hi - lo > 0.02 do
            local mid = (lo + hi) / 2
            if d.zone_at(along(p0, dir, mid)) == zone_a then lo = mid else hi = mid end
        end
        s_b = hi
        zone_b = d.zone_at(along(p0, dir, s_b))
        bt = zone_b and zone_b ~= 0 and d.zone_text(zone_b)
        if not bt then return fail('no_zone_beyond_boundary', {boundary_s = ('%.3f'):format(s_b)}) end
        local hold_m = speed * (hold_s + 0.5) + 50
        for s = s_b + margin, s_b + hold_m, 5 do
            if d.zone_at(along(p0, dir, s)) ~= zone_b then
                return fail('zone_b_too_short', {at_s = ('%.1f'):format(s)})
            end
        end
        -- With staging the approach is stage_before_m; the stage point may lie behind the start.
        if not stage_before_m and s_b < min_approach then
            return fail('boundary_too_close', {boundary_s = ('%.3f'):format(s_b)})
        end
        out.zone_a, out.zone_b, out.boundary_s = at, bt, ('%.3f'):format(s_b)
        out.start_pos, out.boundary_pos = v3(p0), v3(along(p0, dir, s_b))
        if stage_before_m then
            if stage_before_m < min_approach then
                return fail('stage_distance', {stage_before_m = stage_before_m, boundary_s = out.boundary_s})
            end
            stage_pt = along(p0, dir, s_b - stage_before_m)
            if d.zone_at(stage_pt) ~= zone_a then return fail('stage_zone_lookup') end
            out.stage_s, out.stage_pos = ('%.3f'):format(s_b - stage_before_m), v3(stage_pt)
            if brake then
                local vb2 = speed * speed - 2 * brake * stage_before_m
                out.predicted_boundary_mps = ('%.3f'):format(vb2 > 0 and math.sqrt(vb2) or 0)
            end
        end
        log('zones', {zone_a = at, zone_b = bt, boundary_s = out.boundary_s, start = out.start_pos,
                      boundary = out.boundary_pos, heading = v3(dir, '%.6f')})
        settle_from = d.game_time and d.game_time() or nil
        goto_stage('settle')
    end

    local function settle()
        if d.clock() - stage_started > 30 then return fail('settle_timeout') end
        if settle_from and d.game_time() - settle_from < (staged and post_stage_settle_s or settle_s) then return end
        if stage_pt and not staged then
            fx.launch_sent = true
            request('Stage', {x = stage_pt.x, y = stage_pt.y, z = stage_pt.z, zone_a = at, yaw = stage_yaw}, 'stage')
            goto_stage('staging')
            return
        end
        out.launch_game_time = d.game_time and ('%.3f'):format(d.game_time()) or 'none'
        fx.launch_sent = true
        request('Launch', {vx = v.x, vy = v.y, vz = v.z}, 'launch')
        goto_stage('launching')
    end

    local function approach()
        local p = d.read_pose()
        if not p then return fail('approach_read') end
        local s = dot(sub(p, p0), dir)
        if d.read_zone() ~= zone_a then return fail('missed_warp_window', {s = ('%.3f'):format(s), by = 'ffi_zone'}) end
        if s >= s_b then return fail('missed_warp_window', {s = ('%.3f'):format(s), by = 'ffi'}) end
        local now = d.clock()
        if not approach_t0 then
            approach_t0, approach_s0, last_progress_log, last_progress_s = now, s, now, s
            last_md_check = now
        end
        local t = d.game_time and d.game_time() or now
        local frame_mps = (prev_t and t > prev_t) and (s - prev_s) / (t - prev_t) or nil
        if frame_mps then prev_s, prev_t = s, t elseif not prev_t then prev_s, prev_t = s, t end
        local elapsed = now - approach_t0
        if now - last_progress_log >= 0.25 then
            local inst = (s - last_progress_s) / (now - last_progress_log)
            last_progress_log, last_progress_s = now, s
            out.approach_last_mps = ('%.3f'):format(inst)
            log('approach', {s = ('%.3f'):format(s), elapsed_s = ('%.3f'):format(elapsed),
                             game_time = d.game_time and ('%.3f'):format(d.game_time()) or 'none',
                             ffi_mps = ('%.3f'):format((s - approach_s0) / math.max(1e-6, elapsed)),
                             inst_mps = out.approach_last_mps})
        end
        if elapsed >= motion_check_s and s - approach_s0 < 0.25 * speed * elapsed then
            return fail('launch_no_motion', {moved_m = ('%.3f'):format(s - approach_s0),
                                             elapsed_s = ('%.3f'):format(elapsed)})
        end
        if d.clock() - stage_started > s_b / speed + 5 then return fail('approach_timeout') end
        if not md_check_pending and now - last_md_check >= md_check_s then
            last_md_check, md_check_pending = now, true
            request('Readback', {}, 'approach_md')
        end
        -- From a few frames out, ask MD every frame; MD itself enforces the cap at warp time.
        if s >= s_b - cap - 4 * speed * 0.02 then
            if speed_min and not out.window_ffi_mps then
                if not frame_mps then return end
                out.window_ffi_mps, out.window_s = ('%.3f'):format(frame_mps), ('%.3f'):format(s)
                log('speed_window', {ffi_mps = out.window_ffi_mps, s = out.window_s, min = speed_min, max = speed_max})
                if frame_mps < speed_min or (speed_max and frame_mps > speed_max) then
                    return fail('speed_window', {ffi_mps = out.window_ffi_mps, s = out.window_s})
                end
            end
            request('Warp', {p0x = p0.x, p0y = p0.y, p0z = p0.z, dx = dir.x, dy = dir.y, dz = dir.z,
                             sb = s_b, margin = margin, cap = cap, zone_a = at,
                             keep_rotation = keep_rotation}, 'warp')
        end
    end

    local function confirm_update()
        local n = #confirm + 1
        if n > 2 then return end
        if confirm[n - 1] and not confirm[n - 1].done then return end
        -- Windows run 5: an FFI read in the update of the Warped reply is still pre-warp, so
        -- each confirmation starts in a later update than the warp.
        if frame() <= (confirm.last_frame or fx.warp_reply_frame or -math.huge) then return end
        confirm.last_frame = frame()
        local p = d.read_pose()
        local z = d.zone_text(d.read_zone())
        confirm[n] = {ffi = p, ffi_zone = z}
        request('Readback', {_pose = p, _zone = z}, 'confirm' .. n)
    end

    local function md_p_target_check(md_pos)
        local m = (md_pos and warp_target) and norm(sub(md_pos, warp_target)) or nil
        out.confirm1_from_target_m = m and ('%.4f'):format(m) or 'none'
    end

    local function on_confirm(n, f)
        local c = confirm[n]
        local md_pos, md_zone = parse_vec(f[10]), f[6]
        basis = {parse_vec(f[12]), parse_vec(f[13]), parse_vec(f[14])}
        local md_vel = to_sector(parse_vec(f[11]), basis[1], basis[2], basis[3])
        c.done = true
        record_headings('confirm' .. n, f)
        c.md_pos = md_pos
        if n == 2 and md_pos and confirm[1].md_pos then
            -- The ship's own travel over one update, independent of every velocity read.
            out.cross_move_deg = deg(heading(sub(md_pos, confirm[1].md_pos)))
            out.cross_move_m = ('%.4f'):format(norm(sub(md_pos, confirm[1].md_pos)))
            log('cross_move', {deg = out.cross_move_deg, m = out.cross_move_m})
        end
        -- Read FFI again in the reply handler, the same update in which MD answered.
        local ffi_now = d.read_pose()
        local ffi_now_zone = d.zone_text(d.read_zone())
        local dist = (md_pos and ffi_now) and norm(sub(md_pos, ffi_now)) or nil
        local dist_req = (md_pos and c.ffi) and norm(sub(md_pos, c.ffi)) or nil
        out['confirm' .. n .. '_ffi_reply_zone'] = tostring(ffi_now_zone)
        out['confirm' .. n .. '_ffi_reply_pos'] = v3(ffi_now)
        out['confirm' .. n .. '_md_ffi_request_m'] = dist_req and ('%.4f'):format(dist_req) or 'none'
        out['confirm' .. n .. '_md_zone'] = tostring(md_zone)
        out['confirm' .. n .. '_ffi_zone'] = tostring(c.ffi_zone)
        out['confirm' .. n .. '_md_pos'] = v3(md_pos)
        out['confirm' .. n .. '_ffi_pos'] = v3(c.ffi)
        out['confirm' .. n .. '_md_ffi_m'] = dist and ('%.4f'):format(dist) or 'none'
        out['confirm' .. n .. '_md_speed'] = md_vel and ('%.3f'):format(norm(md_vel)) or 'none'
        log('confirm', {n = n, md_zone = md_zone, ffi_zone = c.ffi_zone, ffi_reply_zone = ffi_now_zone,
                        md_pos = v3(md_pos), ffi_request_pos = v3(c.ffi), ffi_reply_pos = v3(ffi_now),
                        md_ffi_m = out['confirm' .. n .. '_md_ffi_m'],
                        md_ffi_request_m = out['confirm' .. n .. '_md_ffi_request_m'], md_vel = v3(md_vel)})
        if n == 1 then md_p_target_check(md_pos) end
        if n == 1 and md_zone ~= bt then
            return fail('warp_zone', {by = 'confirm1', md_zone = md_zone, ffi_zone = c.ffi_zone, expected = bt})
        end
        if md_zone ~= bt or c.ffi_zone ~= bt or ffi_now_zone ~= bt or not dist or dist > cap then
            return fail('confirm_update', {n = n, md_zone = md_zone, ffi_zone = c.ffi_zone,
                                           md_ffi_m = out['confirm' .. n .. '_md_ffi_m']})
        end
        if n == 2 then
            local ok, res = d.velocity:apply(d.binding, {x = v.x, y = v.y, z = v.z}, live_anchor, bt)
            out.set_outcome = tostring(res)
            log('destination_set', {proposed = v3(v), ok = ok, outcome = res, zone = bt})
            if ok ~= true or res ~= 'dispatched' then
                return fail('destination_set_not_dispatched', {outcome = res})
            end
            goto_stage('set_wait')
        end
    end

    local function on_md(f)
        local rid = f and f[1]
        local p = rid and pending[rid]
        if not p then return false end
        pending[rid] = nil
        local status = f[2]
        if p.purpose == 'halt' then
            out.halt_zone, out.halt_pos = tostring(f[3]), tostring(f[4])
            log('halted', {zone = f[3], pos = f[4]})
            goto_stage('done')
            return true
        end
        if out.first_failed then return true end
        if p.purpose == 'launch' then
            if status ~= 'Launched' then return true, fail('launch_refused', {why = f[3]}) end
            out.launch_zone, out.launch_pos = tostring(f[3]), tostring(f[4])
            goto_stage('approach')
        elseif p.purpose == 'stage' then
            if status ~= 'Staged' then return true, fail('stage_verify', {by = 'md_refused', why = f[3]}) end
            -- Windows run 4: reads in the same cue after the warp still return the pre-warp
            -- pose; the Halt one update later found the ship on target. Record the in-cue
            -- values only and verify the pose with the later Readback.
            local after = parse_vec(f[6])
            local off = after and norm(sub(after, stage_pt)) or nil
            out.stage_zone_before, out.stage_zone_after = tostring(f[3]), tostring(f[4])
            out.stage_md_before, out.stage_md_after, out.stage_md_vel_after = tostring(f[5]), tostring(f[6]), tostring(f[7])
            log('staged', {zone_before = f[3], zone_after = f[4], before = f[5], after = f[6], vel_after = f[7],
                           target = v3(stage_pt), target_m = off and ('%.4f'):format(off) or 'none'})
            if f[3] ~= at then return true, fail('stage_verify', {by = 'md_reply', zone_before = f[3]}) end
            fx.stage_reply_frame = frame()
            goto_stage('stage_verify')
        elseif p.purpose == 'stage_check' then
            if status ~= 'Readback' then return true, fail('stage_verify', {by = 'md_readback', why = f[3]}) end
            local md_p, md_zone = parse_vec(f[10]), f[6]
            local md_v = parse_vec(f[11])
            local ffi, ffi_zone = d.read_pose(), d.zone_text(d.read_zone())
            local gap = (md_p and ffi) and norm(sub(md_p, ffi)) or nil
            local off = ffi and norm(sub(ffi, stage_pt)) or nil
            out.stage_md_zone, out.stage_ffi_zone = tostring(md_zone), tostring(ffi_zone)
            out.stage_md_pos, out.stage_ffi_pos = v3(md_p), v3(ffi)
            out.stage_md_ffi_m = gap and ('%.4f'):format(gap) or 'none'
            out.stage_target_m = off and ('%.4f'):format(off) or 'none'
            out.stage_md_speed = md_v and ('%.3f'):format(norm(md_v)) or 'none'
            out.stage_md_dist_own = tostring(f[16])
            log('stage_check', {md_zone = md_zone, ffi_zone = ffi_zone, md_pos = out.stage_md_pos,
                                ffi_pos = out.stage_ffi_pos, md_ffi_m = out.stage_md_ffi_m,
                                target_m = out.stage_target_m, md_speed = out.stage_md_speed,
                                md_dist_own = out.stage_md_dist_own})
            if md_zone ~= at or ffi_zone ~= at or not gap or gap > stage_tol or not off or off > stage_tol
                    or not md_v or norm(md_v) > 1 then
                return true, fail('stage_verify', {by = 'readback', md_zone = md_zone, ffi_zone = ffi_zone,
                                                   md_ffi_m = out.stage_md_ffi_m, target_m = out.stage_target_m,
                                                   md_speed = out.stage_md_speed})
            end
            local nose = record_headings('stage', f)
            if stage_yaw and not (nose and math.abs((nose - stage_yaw + 180) % 360 - 180) <= 0.5) then
                return true, fail('stage_verify', {by = 'heading', nose_deg = deg(nose), wanted_deg = stage_yaw})
            end
            staged = true
            settle_from = d.game_time and d.game_time() or nil
            goto_stage('settle')
        elseif p.purpose == 'approach_md' then
            md_check_pending = false
            if fx.stage ~= 'approach' then return true end
            if status ~= 'Readback' then return true, fail('approach_md', {why = f[3]}) end
            -- Read FFI in the reply handler, the same update in which MD answered.
            local md_p, ffi = parse_vec(f[10]), d.read_pose()
            local own = parse_vec(f[15])
            local dist = (md_p and ffi) and norm(sub(md_p, ffi)) or nil
            out.approach_md_checks = (out.approach_md_checks or 0) + 1
            out.approach_md_pos, out.approach_ffi_pos = v3(md_p), v3(ffi)
            out.approach_md_ffi_m = dist and ('%.4f'):format(dist) or 'none'
            -- MD distanceto(own) is a second MD measure that does not use relativeposition.
            out.approach_md_dist_own = tostring(f[16])
            out.approach_ffi_dist_own = (own and ffi) and ('%.3f'):format(norm(sub(ffi, own))) or 'none'
            log('approach_md', {md_zone = f[6], md_pos = out.approach_md_pos, ffi_pos = out.approach_ffi_pos,
                                md_ffi_m = out.approach_md_ffi_m, md_dist_own = out.approach_md_dist_own,
                                ffi_dist_own = out.approach_ffi_dist_own, md_vel_local = f[11]})
            if not dist or dist > cap then
                return true, fail('md_ffi_position', {md_pos = out.approach_md_pos, ffi_pos = out.approach_ffi_pos,
                                                      md_ffi_m = out.approach_md_ffi_m,
                                                      md_dist_own = out.approach_md_dist_own,
                                                      ffi_dist_own = out.approach_ffi_dist_own})
            end
        elseif p.purpose == 'warp' and fx.stage == 'approach' then
            if status == 'Refused' then
                if f[3] == 'too_far' then return true end
                return true, fail('missed_warp_window', {by = 'md', why = f[3], zone = f[4], value = f[5]})
            end
            out.warp_zone_before, out.warp_zone_after = tostring(f[3]), tostring(f[4])
            out.warp_pos_before, out.warp_pos_after = tostring(f[5]), tostring(f[6])
            out.warp_vel_before_local, out.warp_vel_after_local = tostring(f[7]), tostring(f[8])
            out.warp_lead, out.warp_game_time = tostring(f[9]), tostring(f[10])
            out.warp_forward_before, out.warp_forward_after = tostring(f[11]), tostring(f[12])
            -- The in-cue after/parent/velocity reads are pre-warp (run 4). The displacement is
            -- MD's own lead from its pre-warp position; confirm1 measures from the target.
            local wb, lead = parse_vec(f[5]), tonumber(f[9])
            local vb, va = parse_vec(f[7]), parse_vec(f[8])
            warp_target = (wb and lead) and along(wb, dir, lead) or nil
            out.warp_target = v3(warp_target)
            out.warp_displacement_m = out.warp_lead
            out.warp_speed_before = vb and ('%.3f'):format(norm(vb)) or 'none'
            out.warp_speed_after = va and ('%.3f'):format(norm(va)) or 'none'
            log('warped', {zone_before = f[3], zone_after = f[4], before = f[5], after = f[6],
                           vel_before = f[7], vel_after = f[8], lead = f[9], game_time = f[10],
                           forward_before = f[11], forward_after = f[12]})
            if f[3] ~= at then
                return true, fail('warp_zone', {zone_before = f[3], expected = at})
            end
            if not (tonumber(f[9]) and tonumber(f[9]) <= cap) then
                return true, fail('warp_displacement', {lead = f[9]})
            end
            confirm = {}
            fx.warp_reply_frame = frame()
            goto_stage('confirm')
        elseif p.purpose == 'confirm1' or p.purpose == 'confirm2' then
            if status ~= 'Readback' then return true, fail('confirm_update', {why = f[3]}) end
            on_confirm(p.purpose == 'confirm1' and 1 or 2, f)
        elseif p.purpose == 'post_stop1' or p.purpose == 'post_stop2' then
            local k = p.purpose
            if status == 'Readback' then
                record_headings(k, f)
                local md_p, md_v = parse_vec(f[10]), parse_vec(f[11])
                local ffi = d.read_pose()
                local rcpt, pre = stop_row and stop_row.position, stop_row and stop_row.before_position
                local function m(a, b) return (a and b) and ('%.4f'):format(norm(sub(a, b))) or 'none' end
                out[k .. '_md_zone'], out[k .. '_md_pos'], out[k .. '_ffi_pos'] = tostring(f[6]), v3(md_p), v3(ffi)
                out[k .. '_md_ffi_m'] = m(md_p, ffi)
                out[k .. '_md_speed'] = md_v and ('%.3f'):format(norm(md_v)) or 'none'
                out[k .. '_from_receipt_m'], out[k .. '_from_pre_stop_m'] = m(md_p, rcpt), m(md_p, pre)
                out[k .. '_from_anchor_m'] = m(md_p, fx.anchor)
                out[k .. '_after_s'] = ('%.3f'):format(d.clock() - (fx.post_stop_clock or d.clock()))
                log(k, {md_zone = f[6], md_pos = out[k .. '_md_pos'], ffi_pos = out[k .. '_ffi_pos'],
                        md_ffi_m = out[k .. '_md_ffi_m'], md_speed = out[k .. '_md_speed'],
                        from_receipt_m = out[k .. '_from_receipt_m'], from_pre_stop_m = out[k .. '_from_pre_stop_m'],
                        from_anchor_m = out[k .. '_from_anchor_m'], after_s = out[k .. '_after_s']})
            else
                out[k .. '_md_zone'] = 'refused:' .. tostring(f[3])
            end
            fx[k .. '_done'] = true
            if k == 'post_stop2' then goto_stage('done') end
        elseif p.purpose == 'hold' then
            if status == 'Readback' then
                basis = {parse_vec(f[12]), parse_vec(f[13]), parse_vec(f[14])}
                local mv = to_sector(parse_vec(f[11]), basis[1], basis[2], basis[3])
                out.hold_md_zone, out.hold_md_pos = tostring(f[6]), tostring(f[10])
                record_headings('hold', f)
                out.hold_md_vel = v3(mv)
                out.hold_md_speed = mv and ('%.3f'):format(norm(mv)) or 'none'
                log('hold', {md_zone = f[6], md_pos = f[10], md_vel = out.hold_md_vel, md_speed = out.hold_md_speed})
            end
            stop_requested = true
            local ok, res = d.velocity:stop(live_anchor, 'fixture_end')
            log('stop_dispatch', {ok = ok, result = res})
            if ok ~= true then return true, fail('stop_not_dispatched', {result = res}) end
            goto_stage('stop_wait')
        end
        return true
    end

    function fx:on_velocity_row(row)
        log('velocity_row', {op = row.op, ok = row.ok, status = row.status, zone = row.zone, request = row.request,
                             pos = v3(row.position), local_vel = v3(row.local_velocity),
                             dispatched = v3(row.dispatched_velocity), before_pos = v3(row.before_position),
                             before_local_vel = v3(row.before_local_velocity),
                             speed = row.total_speed_mps and ('%.3f'):format(row.total_speed_mps) or 'none',
                             why = row.fail_reason, md_why = row.md_why})
        if row.op == 'set' then
            if row.ok then
                set_row = row
                out.acked = v3(row.dispatched_velocity)
                out.acked_local_after = v3(row.local_velocity)
                out.acked_zone = tostring(row.zone)
            elseif not out.first_failed then
                set_row = set_row or row
                fail('destination_set_refused', {why = row.fail_reason, md_why = row.md_why})
            end
        elseif row.op == 'stop' and (row.ok or row.status == 'stopped') then
            -- With anchor_engine the live position was written just before this STOP. Without it
            -- the module refuses the receipt for anchor drift: X4 returned the ship to its last
            -- explicit placement, the warp target (runs 6/7). MD has still stopped the ship.
            stop_row = row
            out.stop_verdict = row.ok and 'accepted' or tostring(row.fail_reason)
            out.anchor_drift_m = row.anchor_drift_m and ('%.4f'):format(row.anchor_drift_m) or 'none'
            out.snapback_m = row.snapback_m and ('%.4f'):format(row.snapback_m) or 'none'
            out.pre_stop_local = v3(row.before_local_velocity)
            local bv = row.before_local_velocity
            out.pre_stop_speed = bv and ('%.3f'):format(norm(bv)) or 'none'
            out.pre_stop_pos = v3(row.before_position)
            out.stop_pos, out.stop_zone = v3(row.position), tostring(row.zone)
            out.stop_speed = row.total_speed_mps and ('%.3f'):format(row.total_speed_mps) or 'none'
            if fx.stage == 'stop_wait' and not out.first_failed then
                out.outcome = 'endpoint'
                log('endpoint', {pos = out.stop_pos, zone = out.stop_zone, pre_stop_local = out.pre_stop_local,
                                 pre_stop_speed = out.pre_stop_speed, stop_speed = out.stop_speed,
                                 verdict = out.stop_verdict, anchor_drift_m = out.anchor_drift_m})
                -- Two later readbacks tell a stale same-cue read from a real move (run 7: real).
                fx.post_stop_frame = frame()
                goto_stage('post_stop')
            end
        end
    end

    function fx:on_md(f) return on_md(f) end

    function fx:tick()
        local st = fx.stage
        if d.velocity.tick then pcall(d.velocity.tick, d.velocity) end
        if st == 'scan' then
            scan()
        elseif st == 'settle' then
            settle()
        elseif st == 'staging' then
            if d.clock() - stage_started > 5 then fail('stage_timeout') end
        elseif st == 'stage_verify' then
            if d.clock() - stage_started > 5 then return fail('stage_timeout') end
            -- Check in a later update than the warp reply.
            if not fx.stage_check_sent and frame() > fx.stage_reply_frame then
                fx.stage_check_sent = true
                request('Readback', {}, 'stage_check')
            end
        elseif st == 'launching' then
            if d.clock() - stage_started > 5 then fail('launch_timeout') end
        elseif st == 'approach' then
            approach()
        elseif st == 'confirm' then
            if d.clock() - stage_started > 5 then return fail('confirm_timeout') end
            confirm_update()
        elseif st == 'set_wait' then
            if set_row then
                local acked = d.velocity:acknowledged_velocity(d.binding, bt)
                out.acked_record = acked and v3(acked) or 'none'
                hold_start = d.read_pose()
                goto_stage('hold')
            elseif d.clock() - stage_started > 3 then
                fail('destination_set_unacknowledged')
            end
        elseif st == 'hold' then
            local zt = d.zone_text(d.read_zone())
            if zt ~= bt then return fail('left_zone_b_during_hold', {zone = zt}) end
            if d.clock() - stage_started >= hold_s and not fx.hold_requested then
                fx.hold_requested = true
                local p = d.read_pose()
                if p and hold_start then
                    out.hold_ffi_mps = ('%.3f'):format(norm(sub(p, hold_start)) / math.max(1e-6, d.clock() - stage_started))
                end
                request('Readback', {}, 'hold')
            end
        elseif st == 'post_stop' then
            if d.clock() - stage_started > 3 then
                out.post_stop_timeout = 'true'
                return goto_stage('done')
            end
            if not fx.post_stop1_sent and frame() > fx.post_stop_frame then
                fx.post_stop1_sent, fx.post_stop_clock = true, d.clock()
                request('Readback', {}, 'post_stop1')
            elseif fx.post_stop1_done and not fx.post_stop2_sent and d.clock() - fx.post_stop_clock >= 0.5 then
                fx.post_stop2_sent = true
                request('Readback', {}, 'post_stop2')
            end
        elseif st == 'stop_wait' then
            if d.clock() - stage_started > 3 then fail('stop_unacknowledged') end
        elseif st == 'halting' then
            if d.clock() - stage_started > 5 then
                out.halt_zone = 'timeout'
                goto_stage('done')
            end
        end
    end

    function fx:done() return fx.stage == 'done' end

    function fx:summary()
        local copy = {}
        for k, val in pairs(out) do copy[k] = tostring(val):gsub('%s', '_') end
        copy.stage = fx.stage
        return copy
    end

    return fx
end

-- Several attempts in one X4 launch. plans[i] overrides d for attempt i. After a setup
-- failure before any warp, with the ship halted in its start zone, the next plan starts from
-- a fresh scan and re-stage. Attempt 1's keys stay unprefixed (its first failed check is the
-- run's first result); later attempts are prefixed aN_, plus attempts and final_outcome.
local RETRYABLE = {speed_window = true, approach_timeout = true, launch_no_motion = true,
                   stage_verify = true, stage_timeout = true, launch_timeout = true}

function M.attempts(d, plans)
    local A = {n = 0, results = {}}
    local cur
    local function start(i)
        local opts = {}
        for k, val in pairs(d) do opts[k] = val end
        for k, val in pairs(plans[i] or {}) do opts[k] = val end
        opts.rid_prefix = ('wx-a%d-'):format(i)
        opts.log = function(kind, kv)
            kv = kv or {}
            kv.attempt = i
            d.log(kind, kv)
        end
        A.n, cur = i, M.new(opts)
    end
    start(1)

    function A:tick()
        if A.finished then return end
        cur:tick()
        if not cur:done() then return end
        local sm = cur:summary()
        A.results[A.n] = sm
        local here = d.zone_text(d.read_zone())
        if A.n < #plans and sm.outcome == 'failed' and RETRYABLE[sm.first_failed]
                and not sm.warp_lead and here and here == sm.zone_a then
            d.log('warp_retry', {attempt = A.n + 1, after = sm.first_failed, zone = here})
            start(A.n + 1)
        else
            A.finished = true
        end
    end
    function A:on_md(f) return cur:on_md(f) end
    function A:on_velocity_row(row) return cur:on_velocity_row(row) end
    function A:done() return A.finished == true end
    function A:summary()
        local copy = {}
        for k, val in pairs(A.results[1] or cur:summary()) do copy[k] = val end
        for i = 2, A.n do
            for k, val in pairs(A.results[i] or {}) do copy[('a%d_%s'):format(i, k)] = val end
        end
        local last = A.results[A.n] or cur:summary()
        copy.attempts, copy.final_outcome = tostring(A.n), last.outcome
        copy.final_first_failed = last.first_failed
        return copy
    end
    return A
end

-- The engine functions company_hull_playback_x4.lua builds for X4 (read, write, zone lookup),
-- taken from its own constructor. No playback session starts and the module is left as it was.
function M.production_engine(hull)
    local engine
    local original = hull.new
    hull.new = function(_, e) engine = e end
    local ok, err = pcall(hull.new_x4, {enabled = true})
    hull.new = original
    if not ok then return nil, err end
    return engine
end

X4LAN_WARP_CROSSING_FIXTURE = M
return M
