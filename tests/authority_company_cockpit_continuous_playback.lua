-- Run from the source root with: luajit tests/authority_company_cockpit_continuous_playback.lua
-- The receiving cockpit, playback buffer and native adapter are real Lua modules.
-- The engine applies requested poses on its next deterministic frame.
local source = 'src/authority/lua/'
X4LAN_MOTION_BUFFER = dofile(source .. 'motion_buffer.lua')
dofile(source .. 'motion_playback.lua')
dofile(source .. 'company_hull_playback.lua')
local native = dofile(source .. 'company_hull_playback_x4.lua')
local cockpit = dofile(source .. 'company_cockpit_playback.lua')
local crossing = dofile(source .. 'company_cockpit_crossing.lua')

local epoch, generation = ('a'):rep(32), ('b'):rep(32)
local own_index, target_index = 1, 2
local own_actor, target_actor, sector_id, zone = 101, 202, 303, 404
local function xyz(x, y, z)
    return {x = x, y = y, z = z, yaw = 0, pitch = 0, roll = 0}
end
local function distance(a, b)
    return math.sqrt((a.x - b.x)^2 + (a.y - b.y)^2 + (a.z - b.z)^2)
end

local function fixture(version, options)
    options = options or {}
    local f = {
        now = 10, sequence = 0, received = nil,
        own_pose = xyz(0, 0, 3000), actual = xyz(0, 0, 0),
        own_actor = own_actor, can_observe = true, rostered = true,
        writes = {}, readbacks = {}, faults = {}, velocity_requests = {}, flight_failure = {},
    }
    local observed = {
        epoch = epoch, index = target_index, actor = '0xca',
        code = 'TGT-002', sector_macro = 'sector_a',
    }
    local observer = {
        matches = function(_, seen_epoch, frame, index, actor, code)
            return f.can_observe and seen_epoch == observed.epoch and frame == observed.sector_macro
                and index == observed.index and actor == observed.actor and code == observed.code
        end,
        is_active_pilot = function(_, index) return f.can_observe and f.rostered and index == target_index end,
        current_radar_range = function() return f.can_observe and 40000 or nil end,
    }
    local function zone_at(pose)
        return f.zone_boundary and pose.x > f.zone_boundary and zone + 1 or zone
    end
    local adapter = native.new({
        enabled = true, pinned = {epoch = epoch, issued_count = 2}, own_index = own_index,
        observer = observer, guard = function() return true end,
        velocity = options.native_velocity and {
            apply = function(_, binding, rate)
                assert(binding.actor == observed.actor)
                f.velocity_requests[#f.velocity_requests + 1] = rate
                return true
            end,
            acknowledged_velocity = function() return f.velocity_ack end,
            can_coast = function(_, binding, expected_zone, request)
                assert(binding.actor == observed.actor and expected_zone == ('0x%x'):format(zone))
                return not f.pending_command and f.velocity_ack and request == f.velocity_ack.request
            end,
            stop = function() return not f.uncertain_cleanup, "anchor_observer_mismatch" end,
        } or nil,
    }, {
        cockpit = function() return {actor = f.own_actor, sector = sector_id, zone = zone} end,
        target = function(actor)
            assert(actor == observed.actor)
            return {actor = target_actor, sector = sector_id, zone = zone_at(f.actual),
                sector_macro = observed.sector_macro, code = observed.code}
        end,
        read = function(actor)
            assert(actor == target_actor, 'receiver tried to read the own actor as its target')
            return f.actual
        end,
        write = function(actor, sector, target)
            assert(actor == target_actor and actor ~= f.own_actor, 'receiver wrote to the own ship')
            assert(sector == sector_id, 'unexpected destination')
            f.pending = target
            f.writes[#f.writes + 1] = {pose = target, time = f.now}
            if f.expire_during_write then f.now = f.received + 5 end
            if f.uncertain_write then error('setter result unavailable after dispatch') end
            return true
        end,
        destination_zone = function(sector, target)
            assert(sector == sector_id)
            if f.expire_before_dispatch then
                f.expire_before_dispatch = false
                f.now = f.received + 5
            end
            return zone_at(target)
        end,
        within_radar = function(actor, actual, target, radius)
            assert(actor == f.own_actor)
            return distance(f.own_pose, actual) <= radius and distance(f.own_pose, target) <= radius
        end,
    })
    if options.with_travel_entry then
        local bind = adapter.bind
        function adapter:bind(binding)
            local session, reason = bind(self, binding)
            if session then
                function session:poll_crossing() return true end
                function session:take_held_motion()
                    local offset = f.held_motion
                    f.held_motion = nil
                    return offset
                end
            end
            return session, reason
        end
    end
    local controller = cockpit.new_multi({
        enabled = true, continuous_playback = options.continuous_playback ~= false, allow_reacquire_align = true,
        trial_first_contact = options.trial_first_contact == true,
        trial_arrival_compensation = options.trial_arrival_compensation,
        trial_velocity_lead = options.trial_velocity_lead,
        trial_same_tick_coast = options.trial_same_tick_coast,
        native_velocity = options.native_velocity,
        flight_trail_trial = options.flight_trail_trial == true,
        flight_trace = options.with_failure_trace and crossing.new_flight_trace(function(...)
            f.flight_failure[#f.flight_failure + 1] = {...}
        end) or nil,
        own_index = own_index, slot_names = {'cockpit3'}, adapters = {cockpit3 = adapter},
        clock = function() return f.now end, game = function() return f.simulation_time or f.now end,
        paused = function() return false end,
        record = function(event)
            if event.kind == 'position_deviation' then f.last_deviation = event end
            if event.kind == 'observation' then f.last_observation = event end
            if event.kind == 'readback' then
                assert(event.elapsed > 0 and event.index == target_index)
                f.readbacks[#f.readbacks + 1] = event
            end
            return true
        end,
        fault = function(reason) f.faults[#f.faults + 1] = reason end,
    })
    function f:captured_sample(at, sample)
        self.now = at
        return controller:sample(observed, 1, sample, at, 'cockpit3')
    end
    function f:sample(at, x, y, vx, vy, view)
        self.now = at
        self.sequence = self.sequence + 1
        local captured = at - (self.transit_delay or 0)
        local sample = {
            version = version, epoch = epoch, index = view and view.index or target_index,
            generation = generation, sector_macro = observed.sector_macro, sequence = self.sequence,
            source_time = captured + 100, capture_time = captured + 200, x = x, y = y, z = 0,
            real_velocity = vx and {x = vx, y = vy, z = 0} or nil,
        }
        if version == 4 then sample.attitude = {yaw = self.same_attitude and 0 or math.min(self.sequence / 40, .7), pitch = 0, roll = 0} end
        local ok, reason = controller:sample(view or observed, 1, sample, at, 'cockpit3', self.placement)
        if ok then self.received = at end
        return ok, reason
    end
    function f:frame(at)
        self.now = at
        if self.pending then
            if self.round_native then
                local ffi = require('ffi')
                for _, axis in ipairs({'x', 'y', 'z'}) do self.pending[axis] = ffi.new('float[1]', self.pending[axis])[0] end
            end
            self.actual, self.pending = self.pending, nil
        end
        controller:view(self.can_observe and observed or nil, 1, 'cockpit3')
        controller:tick(at)
    end
    function f:frames(first, count)
        for i = 0, count - 1 do self:frame(first + i * .05) end
    end
    function f:warmup()
        for i = 0, 11 do
            local time = 10 + i * .05
            assert(self:sample(time, i * 75, 0, 1500, 0))
            self:frame(time)
        end
        assert(self.actual.x > 300 and #self.readbacks > 2, 'fixture failed to establish 1500 m/s playback')
    end
    function f:stats() return controller:stats() end
    function f:own_untouched()
        assert(distance(self.own_pose, xyz(0, 0, 3000)) == 0)
    end
    return f
end

-- The X4 observer sometimes reads the exact pose it wrote a frame ago
-- even though its acknowledged velocity predicts a further 6.6 m.
-- Keep visual progress separate from certification of native motion.
local function echoed_pose_step(offset, elapsed, trial, lost_ack)
    local f = fixture(4, {native_velocity = true, flight_trail_trial = trial})
    f.same_attitude = true
    for i = 0, 60 do
        local now = 10 + i * .02
        if i % 5 == 0 then assert(f:sample(now, i * 6.6, 0, 330, 0)) end
        f:frame(now)
    end
    f.velocity_ack = {x = 330, y = 0, z = 0, game_time = 11.2, request = 1}
    f:frame(11.22)
    local before = f.pending.x + offset
    f.pending.x = before
    if lost_ack then f.velocity_ack = nil end
    local reads, writes = #f.readbacks, #f.writes
    f:frame(11.22 + elapsed)
    assert(#f.faults == 0 and #f.writes == writes + 1 and #f.readbacks == reads)
    assert(f.last_deviation and not f.last_deviation.applied_velocity)
    assert((f.last_deviation.blend_retained == true) == (trial and offset <= .01 and elapsed <= .05 and not lost_ack))
    f:own_untouched()
    return f.pending.x - before
end

for _, offset in ipairs({0, .002}) do
    local step = echoed_pose_step(offset, .02, true)
    assert(math.abs(step - 6.6) < .02, 'an unchanged pose should retain one frame of visual motion')
end
for _, args in ipairs({{.05, .02}, {1, .02}, {0, .08}}) do
    local offset, elapsed = unpack(args)
    assert(echoed_pose_step(offset, elapsed, true) == echoed_pose_step(offset, elapsed, false))
end
assert(echoed_pose_step(0, .02, true, true) == echoed_pose_step(0, .02, false, true))

-- The first prediction after a measured native hold must not immediately
-- add back the whole missing step. Keep the ordinary velocity and heading.
local function resume_after_hold(held_distance, elapsed, latest_speed)
    local f = fixture(4, {flight_trail_trial = true, native_velocity = true, with_travel_entry = true})
    f:warmup()
    f.held_motion = held_distance and xyz(held_distance,0,0) or nil
    elapsed = elapsed or .05
    local now = 10.55 + elapsed
    assert(f:sample(now,825 + 1500 * elapsed,0,latest_speed or 1500,0))
    f:frame(now)
    assert(not f.held_motion and #f.faults == 0)
    return f.pending, f.velocity_requests[#f.velocity_requests], f.actual
end
do
    local ordinary, velocity = resume_after_hold()
    local resumed, after = resume_after_hold(12)
    assert(math.abs(ordinary.x - resumed.x - 12) < .0001)
    assert(after.x == velocity.x and resumed.yaw == ordinary.yaw)
    assert(resume_after_hold(-12).x == ordinary.x)
    local capped = resume_after_hold(50)
    assert(math.abs(ordinary.x - capped.x - 50) < .0001)
    assert(math.abs(resume_after_hold(51.5).x - capped.x) < .0001)
    assert(math.abs(resume_after_hold(175).x - capped.x) < .0001)
    local close, _, measured = resume_after_hold(51.5,.025)
    assert(math.abs(close.x - measured.x) < .0001)
    for _, rate in ipairs({0,-1500}) do
        assert(resume_after_hold(20,.05,rate).x == resume_after_hold(nil,.05,rate).x)
    end
end

local function sparse_render_and_exact_cutoff(version, compensate_arrival)
    local f = fixture(version, {native_velocity = compensate_arrival, trial_arrival_compensation = compensate_arrival})
    f:warmup()
    local before, count = f.actual.x, #f.writes
    assert((10.95 - 10.55) * 1500 > 300)
    f:frame(10.95)
    assert(#f.writes > count, 'visible same-sector ship froze after a 0.4 s render gap')
    f:frames(11, 8)
    assert(f.actual.x - before > 300, 'visible ship did not continue on the last velocity')
    assert(f:sample(11.4, 2100, 0, 1500, 0))
    local resumed_sequence = f.sequence
    f:frames(11.4, 12)
    assert(f.readbacks[#f.readbacks].source_sequence >= resumed_sequence,
           'receiver did not apply the subsequent source sequence')
    local after_sample = f.actual.x
    f:frames(12, 88)
    assert(f.actual.x > after_sample + 300, 'ship did not extrapolate during the running loss window')

    local deadline = f.received + 5
    f:frame(deadline - .001)
    local last = f.writes[#f.writes]
    assert(last.time == deadline - .001, 'playback froze before the five-second deadline')
    local writes = #f.writes
    f:frame(deadline)
    local stopped_at = f.actual
    f:frames(deadline + .05, 4)
    assert(#f.writes == writes and distance(f.actual, stopped_at) == 0,
           'receiver wrote after the exact five-second deadline')
    f:own_untouched()
end

local function continuous_deadline_during_native_write()
    for _, dispatched in ipairs({false, true}) do
        local f = fixture(4)
        f:warmup()
        f:frames(10.60, 99)
        local count = #f.writes
        f.expire_before_dispatch = not dispatched
        f.expire_during_write, f.uncertain_write = dispatched, dispatched
        f:frame(f.received + 5 - .001)
        assert(f.now == f.received + 5, 'test did not cross the deadline at the native write boundary')
        assert(#f.writes == count + (dispatched and 1 or 0))
        if dispatched then
            assert(f.faults[#f.faults] == 'playback_failed' and f:stats().stale_cutoffs == 0,
                   'an uncertain native dispatch was treated as a clean stale stop')
            assert(not f:sample(f.now + .05, f.actual.x, 0, 1500, 0),
                   'an uncertain native dispatch allowed reacquisition')
        else
            assert(f:stats().stale_cutoffs == 1 and f.faults[#f.faults] == 'stale',
                   'a definite pre-dispatch expiry must retire as stale')
        end
        f:own_untouched()
    end
end

local function fresh_lateral_correction(version)
    local f = fixture(version)
    f:warmup()
    f:frames(10.60, 8)
    local before = f.actual
    -- The new track has changed course in the same sector. A 450 m lateral
    -- advance over 0.50 s is also within the old rate's movement allowance.
    assert(math.abs(before.y - 450) > 300)
    local ok, reason = f:sample(11.05, 975, 450, 0, 1000)
    assert(ok, 'fresh lateral track was refused: ' .. tostring(reason))
    f:frames(11.05, 2)
    assert(f:sample(11.15, 975, 550, 0, 1000))
    f:frames(11.15, 2)
    assert(f:sample(11.25, 975, 600, 0, 0))
    local settled = xyz(975, 600, 0)
    for i = 0, 79 do
        local at = 11.25 + i * .05
        if i > 0 and i % 3 == 0 then assert(f:sample(at, settled.x, settled.y, 0, 0)) end
        f:frame(at)
    end
    assert(distance(f.actual, settled) < 30, 'same-sector correction did not converge')
    assert(f.actual.y - before.y > 300 and #f.readbacks > 3)
    if version == 4 then
        assert(f.actual.yaw > 0, 'continuous v4 playback lost measured attitude')
    end
    f:own_untouched()
end

local function readback_identifies_input_at_write(version)
    local f = fixture(version)
    f:warmup()
    local moving_sequence = f.sequence
    f:frame(10.65)
    assert(f:sample(10.68, 900, 0, 0, 0))
    f:frame(10.70)
    local moving = f.readbacks[#f.readbacks]
    assert(moving.input_sequence == moving_sequence and moving.input_velocity.x == 1500)
    assert(moving.input_position.x == 825 and moving.input_position.y == 0)
    assert(math.abs(moving.input_age - .10) < 1e-6)
    f:frame(10.75)
    local braking = f.readbacks[#f.readbacks]
    assert(braking.input_sequence == f.sequence and braking.input_velocity.x == 0)
    assert(braking.input_position.x == 900 and braking.input_position.y == 0)
    assert(moving.input_position.x == 825)
    assert(math.abs(braking.input_age - .02) < 1e-6)
end

local function buffered_turn_waits_for_its_capture_time(version)
    local f = fixture(version)
    f:warmup()
    -- Both the approaching ship and the last straight segment lie on the X axis.
    -- The velocity at the new endpoint points along Y once playback reaches it.
    local turn_arrival = 10.60
    assert(f:sample(turn_arrival, 900, 0, 0, 1500))
    for frame = 0, 5 do
        f:frame(turn_arrival + frame * .025)
        assert(math.abs(f.actual.y) < .001, 'endpoint velocity turned the ship before the buffered corner')
    end
    assert(f.actual.x > 800, 'ship stopped before reaching the corner')
    f:frames(turn_arrival + .16, 5)
    assert(f.actual.y > 100 and #f.faults == 0, 'ship did not continue on its new velocity')
end

local function position_correction_does_not_become_flight_velocity(version)
    local f = fixture(version)
    f:warmup()
    -- The new sample reports a stationary ship 1,200 m to the side.
    -- A long render frame follows while the buffer is crossing that correction.
    assert(f:sample(10.601, 901.5, 1200, 0, 0))
    for _, time in ipairs({10.601, 10.651, 10.716, 10.726, 11.02, 11.03}) do
        f:frame(time)
        assert(f.actual.y <= 1200, 'position correction launched the ship past the stationary target')
    end
    assert(f.actual.y > 1000 and #f.faults == 0)
end

local function local_actor_changes()
    local f = fixture(3)
    f:warmup()
    local writes = #f.writes
    -- The formerly observed hull now represents the local controlled actor.
    -- Its identity remains in the view; the native adapter must still check.
    f.own_actor = target_actor
    f:frame(10.95)
    local ok = f:sample(11, 1500, 0, 1500, 0)
    f:frames(11, 6)
    assert(not ok and #f.writes == writes, 'controller kept writing after an own-ship identity change')
    f.can_observe = false
    f:frame(11.35)
    f:own_untouched()
end

-- Near Exit's first verified V4 bracket and first two post-hitch updates.
local exit_interval, first_displacement = .11247869301587343, 531.717952265
local function first_pair(f, lateral)
    assert(f:sample(10, 0, 0))
    f:frame(10)
    return f:sample(10 + exit_interval, first_displacement, lateral or 0,
                    first_displacement / exit_interval, 0)
end

local function bounded_first_contact()
    local f = fixture(4, {trial_first_contact = true})
    local ok, reason = first_pair(f)
    assert(ok and reason == 'anchored_pair')
    f:frame(10.116516287)
    f:frame(10.125726080)
    f:frame(10.137062974)
    assert(#f.readbacks == 1 and f.actual.x == 0) -- Orientation-only confirmation.
    f:frame(10.229795179) -- The previously refused 92.732 ms render interval.
    assert(f.writes[2].pose.x >= 249 and f.writes[2].pose.x <= 250 and f.actual.x == 0)
    f:frame(10.240832261)
    assert(f.actual.x == f.writes[2].pose.x and #f.readbacks == 2)
    f:frame(10.311878105)
    assert(f.actual.x > 300 and #f.readbacks == 3, 'same-zone readback after the bounded initial step was not confirmed')
    assert(f:sample(10.32, first_displacement + 40, 0, 0, 0))
    f:frame(10.323)
    assert(f.actual.x > 500 and f:stats().alignments == 0)
    f:frames(10.35, 98)
    local count = #f.writes
    f:frame(f.received + 5)
    local stopped = f.actual
    f:frame(f.received + 5.10)
    assert(f:stats().stale_cutoffs == 1 and #f.writes == count and distance(f.actual, stopped) == 0)
    f:own_untouched()
end

local function bounded_step_survives_native_coordinate_rounding()
    local f = fixture(4, {trial_first_contact = true})
    local origin = xyz(5000000, 5000000, 0)
    local advance = first_displacement / math.sqrt(2)
    f.actual, f.own_pose, f.round_native = xyz(origin.x, origin.y, 0), xyz(origin.x, origin.y, 3000), true
    assert(f:sample(10, origin.x, origin.y))
    local ok, reason = f:sample(10 + exit_interval, origin.x + advance, origin.y + advance,
                                advance / exit_interval, advance / exit_interval)
    assert(ok and reason == 'anchored_pair')
    f:frame(10.116516287)
    f:frame(10.137062974)
    f:frame(10.229795179)
    f:frame(10.240832261)
    assert(distance(f.actual, origin) > 249 and distance(f.actual, origin) <= 250)
end

local function first_contact_handoff_keeps_continuous_prediction()
    local f = fixture(4, {trial_first_contact = true})
    assert(first_pair(f))
    f:frame(10.116516287)
    f:frame(10.137062974)
    f:frame(10.229795179)
    f:frame(10.240832261)
    f:frame(10.290)
    assert(math.abs(f.writes[#f.writes].pose.x - first_displacement) < .001)
    local speed = first_displacement / exit_interval
    assert(f:sample(10.322, .322 * speed, 0, speed, 0))
    local count = #f.writes
    f:frame(10.400) -- First handoff tick is 110 ms after the endpoint write.
    assert(#f.writes == count + 1 and f.writes[#f.writes].pose.x - first_displacement > 250,
           'ordinary continuous prediction was still fenced by the initial segment cap')
    f:frame(10.405)
    assert(#f.readbacks == count + 1 and f:stats().alignments == 0)
end

local function first_contact_noop_baseline_cannot_authorize_crossing()
    local f = fixture(4, {trial_first_contact = true})
    f.same_attitude, f.zone_boundary = true, 5
    assert(first_pair(f))
    f:frame(10.116516287)
    f:frame(10.137062974)
    assert(#f.writes == 0 and #f.readbacks == 0)
    f:frame(10.229795179)
    assert(#f.writes == 0 and #f.readbacks == 0 and f:stats().alignments == 0)
    assert(f.faults[1] == 'correction_out_of_bounds')
end

local function bounded_first_contact_guards()
    for _, f in ipairs({
        fixture(4),
        fixture(4, {trial_first_contact = true, continuous_playback = false}),
        fixture(3, {trial_first_contact = true}),
    }) do
        assert(not first_pair(f) and #f.writes == 0)
    end
    local lateral = fixture(4, {trial_first_contact = true})
    assert(not first_pair(lateral, 180) and #lateral.writes == 0)

    local legacy = fixture(4, {trial_first_contact = true})
    legacy.actual.x = -40
    assert(legacy:sample(10, 0, 0))
    local ok, reason = legacy:sample(10.1, 100, 0, 1000, 0)
    assert(ok and reason == 'aligned' and #legacy.writes == 1,
           'initially displaced actor lost the existing bounded direct alignment')
    local distant = fixture(4, {trial_first_contact = true})
    distant.actual.x = -8
    assert(not first_pair(distant) and #distant.writes == 0)

    local withdrawn = fixture(4, {trial_first_contact = true})
    assert(withdrawn:sample(10, 0, 0))
    withdrawn.rostered = false -- Still natively visible, no longer an active pilot.
    assert(not withdrawn:sample(10 + exit_interval, first_displacement, 0, first_displacement / exit_interval, 0))
    assert(#withdrawn.writes == 0)

    local lost = fixture(4, {trial_first_contact = true})
    assert(first_pair(lost))
    lost:frame(10.116516287)
    lost:frame(10.137062974)
    lost.rostered = false
    lost:frame(10.229795179)
    assert(#lost.writes == 1 and #lost.readbacks == 1, 'withdrawn pilot received a new write')

    local uncertain = fixture(4, {trial_first_contact = true})
    assert(first_pair(uncertain))
    uncertain:frame(10.116516287)
    uncertain:frame(10.137062974)
    uncertain.uncertain_write = true
    uncertain:frame(10.229795179)
    assert(#uncertain.writes == 2)
    uncertain.uncertain_write = false
    uncertain:frame(10.240832261)
    assert(not uncertain:sample(10.32, 560, 0, 0, 0))
    uncertain:frame(10.33)
    assert(#uncertain.writes == 2 and #uncertain.readbacks == 1,
           'uncertain startup write was confirmed or repeated')
end

local function flight_history_reaches_continuous_playback()
    local captures = {}
    for line in io.lines('tests/fixtures/company_flight_history_turn.tsv') do
        if line:match('^%d') then
            local fields = {}
            for value in line:gmatch('[^\t]+') do fields[#fields + 1] = assert(tonumber(value)) end
            captures[fields[1]] = fields
        end
    end
    local function run(with_history)
        local f = fixture(3, {flight_trail_trial = with_history})
        local function sample(sequence, fields, trail)
            return {
                version = 3, epoch = epoch, index = target_index, generation = generation,
                sector_macro = 'sector_a', sequence = sequence, source_time = 100 + fields[3],
                capture_time = 100 + fields[2], x = fields[4], y = fields[5], z = fields[6],
                real_velocity = fields[7] and {x = fields[7], y = fields[8], z = fields[9]} or nil,
                trail = trail,
            }
        end
        assert(f:captured_sample(10, sample(332, {332,-.5,-.5,0,0,0})))
        assert(f:captured_sample(10.5, sample(333, captures[333])))
        for i = 0, 18 do f:frame(10.5 + i / 60) end
        local trail
        if with_history then
            trail = {}
            for sequence = 334, 336 do
                local row = captures[sequence]
                trail[#trail + 1] = {sequence, 100 + row[3], 100 + row[2], unpack(row, 4)}
            end
        end
        local accepted, reason = f:captured_sample(10.8037582134, sample(337, captures[337], trail))
        assert(accepted and reason == 'accepted', tostring(reason))
        f:frame(10.82)
        f:frame(10.84)
        f:frame(10.86)
        local readback = f.readbacks[#f.readbacks]
        assert(#f.faults == 0 and readback and readback.source_sequence == 337)
        return readback.actual
    end
    local endpoint_only, with_history = run(false), run(true)
    assert(distance(endpoint_only, with_history) > 1, 'accepted history did not affect the confirmed turn playback')
end

local function visible_pilot_recovery()
    -- The December 15 playtest measured this first gap. The flight and
    -- direction here are synthetic, with no pending sector transition.
    local gap = 6918.8014411488
    local function visible_pilot()
        local f = fixture(4, {native_velocity = true, flight_trail_trial = true})
        f.same_attitude = true
        f.placement = {
            arrival = function() return nil end,
            allows_visible_alignment = function(_, binding)
                return binding.index == target_index and not f.placement_pending
            end,
        }
        return f
    end
    local f = visible_pilot()
    local accepted, reason = f:sample(10, gap, 0, 2000, 0)
    assert(accepted and reason == 'aligned' and #f.writes == 1 and #f.velocity_requests == 0)
    f:frame(10.02)
    assert(f.actual.x == gap and #f.velocity_requests == 1 and f.velocity_requests[1].x == 2000)
    f.sequence = 0
    assert(not f:sample(10.03, gap + 500, 0, 2000, 0), 'replayed sequence')
    f:frames(10.07, 4)
    assert(f.actual.x > gap and f:stats().alignments == 1 and #f.faults == 0)
    f:own_untouched()

    -- No update extends prediction past five seconds. A new complete
    -- packet can still restart playback, including a pilot at rest.
    f:frame(15.05)
    assert(f:stats().stale_cutoffs == 1)
    local writes = #f.writes
    assert(not f:sample(15.1, 0, 0) and #f.writes == writes)
    assert(f:sample(15.2, 0, 0, 0, 0))
    f:frame(15.22)
    assert(f.actual.x == 0 and f:stats().alignments == 2)
    assert(#f.faults == 1 and f.faults[1] == 'stale')

    for _, blocked in ipairs({
        {rostered = false}, {can_observe = false}, {zone_boundary = 1000},
        {placement_pending = true}, {expire_before_dispatch = true, received = 10},
    }) do
        local refused = visible_pilot()
        for key, value in pairs(blocked) do refused[key] = value end
        assert(not refused:sample(10, gap, 0, 2000, 0))
        assert(#refused.writes == 0 and #refused.velocity_requests == 0)
    end
    local outside = visible_pilot()
    assert(not outside:sample(10, 45000, 0, 2000, 0) and #outside.writes == 0)
    local failed = visible_pilot()
    assert(failed:sample(10, gap, 0, 2000, 0))
    failed.pending = nil -- X4 did not apply the requested position.
    failed:frame(10.02)
    assert(not failed:sample(10.1, gap + 200, 0, 2000, 0))
    assert(#failed.writes == 1 and #failed.velocity_requests == 0)
end

local function verified_radar_arrival(crosses_zone)
    local f = fixture(4, {native_velocity = true})
    f.zone_boundary, f.same_attitude = crosses_zone and 1000 or nil, true
    local proof, consumed = {}, false
    f.placement = {
        arrival = function() return not consumed and proof or nil end,
        consume_arrival = function(_, candidate)
            assert(candidate == proof and not consumed)
            consumed = true
            return true
        end,
    }
    assert(f:sample(10, 2900, 0, nil, nil))
    assert(not consumed and #f.writes == 0)
    assert(not f:sample(10.03, 45000, 0, 2000, 0))
    assert(not consumed and #f.writes == 0, 'target outside actual radar range')
    local accepted, reason = f:sample(10.08, 3000, 0, 2000, 0)
    if crosses_zone then
        assert(not accepted and reason == 'first_contact_refused')
        assert(not consumed and #f.writes == 0 and #f.velocity_requests == 0)
        return
    end
    assert(accepted, reason)
    assert(consumed and #f.writes == 1 and #f.velocity_requests == 0)
    f:frame(10.10)
    assert(f.actual.x == 3000 and #f.velocity_requests == 1 and f.velocity_requests[1].x == 2000,
        'accepted arrival should start its reported velocity on the independent readback')
    f:frames(10.15, 5)
    assert(f.actual.x > 3200 and f:stats().alignments == 1 and #f.faults == 0,
        'one confirmed source velocity should advance the ship without a second packet')
    f:frame(15.08)
    local writes = #f.writes
    f:frame(15.28)
    assert(#f.writes == writes and f:stats().stale_cutoffs == 1)
    f:own_untouched()
end

local function delayed_cruise(version, compensate, native_velocity)
    local f = fixture(version, {native_velocity = native_velocity, trial_arrival_compensation = compensate})
    f:warmup()
    -- Sample 13 was captured 50 ms after sample 12 but spent 250 ms in transit.
    f.transit_delay = .25
    assert(f:sample(10.85, 900, 0, 1500, 0))
    f:frames(10.85, 24)
    return f
end

local function pilot_approach(version, speed, lead, compensate, trail)
    local f = fixture(version, {
        native_velocity = true, flight_trail_trial = trail ~= false,
        trial_arrival_compensation = compensate ~= false, trial_velocity_lead = lead,
    })
    for frame = 0, 60 do
        local now = 10 + frame / 40
        if frame % 5 == 0 then assert(f:sample(now, (now - 10) * speed, 0, speed, 0)) end
        f:frame(now)
    end
    assert(#f.faults == 0 and #f.readbacks > 20)
    f:own_untouched()
    return f
end

local function bounded_velocity_lead(version)
    local function compare(speed, lead, compensate, trail)
        local base = pilot_approach(version, speed, false, compensate, trail)
        local trial = pilot_approach(version, speed, lead, compensate, trail)
        return trial.actual.x - base.actual.x, trial, base
    end
    local gain, trial, base = compare(80, true)
    assert(gain > 9.9 and gain <= 10, 'the display should recover at most ten metres')
    assert(trial.last_observation.velocity_lead_limit_m == 10 and not base.last_observation.velocity_lead_limit_m)
    assert(trial.velocity_requests[#trial.velocity_requests].x == base.velocity_requests[#base.velocity_requests].x)
    local low, high = compare(40, true), compare(120, true)
    assert(low > 4.9 and low <= 5 and high > 4.9 and high <= 5)
    assert(compare(160, true) == 0 and compare(1500, true) == 0)
    assert(compare(80, 'true') == 0 and compare(80, true, false) == 0 and compare(80, true, true, false) == 0)

    -- With no fresh lead the old offset must decay by the ordinary blend
    -- factor. Check what X4 would read back one frame after the change.
    local function expect_decay(speed, skip_sample)
        local _, led, normal = compare(80, true)
        local before = led.pending.x - normal.pending.x
        for _, pilot in ipairs({led, normal}) do
            if skip_sample then pilot.sequence = pilot.sequence + 1 end
            assert(pilot:sample(11.625, 120 + speed * .125, 0, speed, 0))
            pilot:frame(11.625)
            pilot:frame(11.65)
            assert(#pilot.faults == 0)
        end
        local expected = before * math.exp(-.125 / .15)
        assert(math.abs(led.actual.x - normal.actual.x - expected) < .001)
    end
    expect_decay(40)
    expect_decay(-80)
    expect_decay(80, true)

    -- A received stop caps forward movement, even while the delayed
    -- buffer is still crossing the last moving segment.
    local function expect_stop(stop_distance, direction)
        local pilot = pilot_approach(version, direction * 80, true)
        local stop_x = direction * stop_distance
        for frame = 1, 60 do
            local now = 11.5 + frame / 40
            if frame % 5 == 0 then assert(pilot:sample(now, stop_x, 0, 0, 0)) end
            local previous = direction * (pilot.pending or pilot.actual).x
            pilot:frame(now)
            if frame >= 5 then
                local distance = direction * (pilot.pending or pilot.actual).x
                assert(distance <= math.max(previous, stop_distance) + .001, 'continued beyond reported stop')
                assert(distance >= math.min(previous, stop_distance) - .001, 'moved backwards past stop')
                local velocity = pilot.velocity_requests[#pilot.velocity_requests]
                if distance >= stop_distance then
                    assert(velocity.x == 0 and velocity.y == 0 and velocity.z == 0,
                        'native velocity still moving at or beyond the reported stop')
                elseif frame == 5 then
                    assert(direction * velocity.x > 0, 'ship stopped before reaching the reported endpoint')
                end
            end
        end
        assert(#pilot.faults == 0 and math.abs(pilot.actual.x - stop_x) < .01)
        -- A fresh moving report must release the stop on this same track.
        for frame = 1, 20 do
            local now = 13 + frame / 40
            if frame % 5 == 0 then
                assert(pilot:sample(now, stop_x + direction * frame, 0, direction * 40, 0))
            end
            pilot:frame(now)
        end
        assert(#pilot.faults == 0 and direction * (pilot.actual.x - stop_x) > 5)
        assert(direction * pilot.velocity_requests[#pilot.velocity_requests].x > 0)
        pilot:own_untouched()
    end
    for _, direction in ipairs({1, -1}) do
        expect_stop(130, direction)
        expect_stop(120, direction)
    end

    -- The lead fades on the existing track. Silence must not renew it.
    for frame = 1, 199 do
        trial:frame(11.5 + frame / 40)
        base:frame(11.5 + frame / 40)
        assert(trial.actual.x - base.actual.x <= 10.001)
        if frame > 60 then assert(math.abs(trial.actual.x - base.actual.x) < .01) end
    end
    local written = #trial.writes
    trial:frame(16.5)
    assert(#trial.writes == written and #trial.faults == 1 and trial.faults[1] == 'stale')
    trial:own_untouched()
end

local function bounded_arrival_compensation(version)
    local normal = delayed_cruise(version, false, true)
    local trial = delayed_cruise(version, true, true)
    assert(normal.last_observation.buffer_delay_ms == 150 and normal.last_observation.arrival_limit_ms == nil)
    assert(trial.last_observation.buffer_delay_ms == 125 and trial.last_observation.arrival_limit_ms == 50)
    local gain = trial.actual.x - normal.actual.x
    assert(gain > 0 and gain <= 1500 * .05, 'arrival compensation exceeded its distance budget')
    local rates = trial.velocity_requests
    assert(math.abs(rates[#rates].x - 1485) < 1e-6, 'native velocity diverged from the capped track')
    assert(rates[#rates].arrival_source_speed == 1500)
    local normal_rates = normal.velocity_requests
    assert(normal_rates[#normal_rates].x == 1500)
    local positions_only = delayed_cruise(version, true, false)
    assert(positions_only.actual.x == delayed_cruise(version, false, false).actual.x)

    -- The allowance must run out without changing the last arrival or the deadline.
    local deadline = trial.received + 5
    trial:frames(12.05, 76)
    trial:frame(deadline - .001)
    local last = trial.writes[#trial.writes]
    assert(last.time == deadline - .001 and last.pose.x <= 900 + 1500 * 5 + .01)
    local written = #trial.writes
    trial:frame(deadline)
    trial:frames(deadline + .05, 3)
    assert(#trial.writes == written and trial.actual.x == last.pose.x)
    assert(#trial.faults == 1 and trial.faults[1] == 'stale')
    trial:own_untouched()

    -- A newer sample at rest must replace the capped prediction immediately.
    -- Continue reading until the existing display blend has settled.
    local stopped = delayed_cruise(version, true, true)
    assert(stopped:sample(12.05, 2700, 0, 0, 0))
    stopped:frames(12.05, 40)
    local commands = stopped.velocity_requests
    assert(commands[#commands].x == 0 and math.abs(stopped.actual.x - 2700) < .1)
    assert(#stopped.faults == 0)
end

-- The readback at 10.761 still belongs to the simulation update at 10.750.
-- Leave velocity alone for one frame, then integrate the missing 11 ms
-- along with the next 14 ms, as in the recorded braking traces.
local function repeated_simulation_tick(version, mode)
    local f = fixture(version, {native_velocity = true, trial_same_tick_coast = mode ~= 'default'})
    f.same_attitude = true
    f:warmup()
    f:frames(10.60, 3)
    f.simulation_time = 10.75
    f.velocity_ack = {x = 1500, y = 0, z = 0, game_time = 10.74, request = 23}
    f:frame(10.75)
    local previous_x = f.pending.x
    local writes, receipts = #f.writes, #f.readbacks
    if mode == 'advancing' then f.simulation_time = 10.751 end
    if mode == 'pending' then f.pending_command = true end
    if mode == 'changed' then f.velocity_ack.request = 24 end
    if mode == 'drift' then f.pending.z = f.pending.z + .2 end
    if mode == 'missing' then f.velocity_ack = nil end
    if mode == 'turn' then f.pending.yaw = .1 end
    if mode == 'brake' then assert(f:sample(10.76, previous_x, 0, 0, 0)) end
    if mode == 'new_sample' then assert(f:sample(10.76, 1140, 0, 1500, 0)) end
    f:frame(mode == 'slow' and 10.78 or 10.761)
    assert(#f.faults == 0 and #f.readbacks == receipts + 1)
    if mode ~= 'coast' and mode ~= 'still_held' then
        assert(f:stats().same_tick_coasts == 0, mode)
        assert(#f.writes == writes + 1, mode)
        return
    end
    assert(#f.writes == writes and not f.pending, 'a repeated simulation tick added an extra step')
    if mode == 'coast' then
        f.simulation_time = 10.775
        f.actual.x = previous_x + .025 * f.velocity_ack.x
    end
    f:frame(10.775)
    assert(f:stats().same_tick_coasts == 1)
    assert(#f.readbacks == receipts + 1, 'a skipped write created a readback')
    assert(#f.writes == writes + 1 and #f.faults == 0)
    f:own_untouched()
end

visible_pilot_recovery()
verified_radar_arrival(false)
verified_radar_arrival(true)
for _, version in ipairs({3, 4}) do
    for _, mode in ipairs({'coast', 'still_held', 'default', 'advancing', 'pending', 'changed',
            'brake', 'new_sample', 'drift', 'missing', 'slow'}) do
        repeated_simulation_tick(version, mode)
    end
    if version == 4 then repeated_simulation_tick(version, 'turn') end
    sparse_render_and_exact_cutoff(version)
    sparse_render_and_exact_cutoff(version, true)
    bounded_arrival_compensation(version)
    bounded_velocity_lead(version)
    fresh_lateral_correction(version)
    readback_identifies_input_at_write(version)
    buffered_turn_waits_for_its_capture_time(version)
    position_correction_does_not_become_flight_velocity(version)
end
local_actor_changes()
flight_history_reaches_continuous_playback()
continuous_deadline_during_native_write()
bounded_first_contact()
bounded_first_contact_guards()
bounded_step_survives_native_coordinate_rounding()
first_contact_handoff_keeps_continuous_prediction()
first_contact_noop_baseline_cannot_authorize_crossing()
-- Exercise both controller refusal and failure discovered above the adapter
-- during slot withdrawal. Without the existing private option, neither emits.
for _, enabled in ipairs({false, true}) do
    for _, above_adapter in ipairs({false, true}) do
        local f = fixture(4, {native_velocity = above_adapter, with_failure_trace = enabled})
        f:warmup()
        f:sample(10.60, 900, 0, 1500, 0)
        f:frame(10.60)
        assert(#f.flight_failure == 0)
        if above_adapter then
            f.can_observe = false
            f.uncertain_cleanup = true
        else
            f.uncertain_write = true
        end
        f:frame(10.65)
        if enabled then
            local first = assert(f.flight_failure[1])
            assert(first[1] == 'begin' and first[2] == 'cockpit3' and first[3] == target_index and first[4] == 1)
            assert(first[5] == (above_adapter and 'anchor_observer_mismatch' or 'playback_failed'))
            local rows = {}
            for _, line in ipairs(f.flight_failure) do
                if line[1] == 'rows' then rows[#rows + 1] = line[5] end
            end
            local history = table.concat(rows, ';')
            assert(history:find('arrival,10.600000,13.000000,10.600000', 1, true))
            assert(history:find('tick,10.600000,-,-', 1, true))
            assert(history:find('frame,10.600000,', 1, true))
            assert(f.flight_failure[#f.flight_failure][1] == 'end')
            local emitted = #f.flight_failure
            f:frame(10.70)
            assert(#f.flight_failure == emitted)
        else
            assert(#f.flight_failure == 0)
        end
    end
end

print('Company continuous playback acceptance passed for v3 and v4')
