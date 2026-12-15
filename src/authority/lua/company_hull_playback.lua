-- Default-off, one verified cockpit target in the same sector. No native or wire APIs.
local M = {}
local MAX_STEP, PREDICTION_SECONDS, READBACK_TOLERANCE = 50, 5, 3
local VELOCITY_STEP_LIMIT, VELOCITY_INTERVAL_LIMIT = 250, .100
local STARTUP_STEP_MARGIN, STARTUP_ENDPOINT_TOLERANCE = .01, .02
local INTERPOLATION_DELAY = .15
local TRIAL_INTERPOLATION_DELAY = .125
local MAX_ARRIVAL_COMPENSATION = .050
local MAX_VELOCITY_LEAD_METRES = 10
local LEAD_FADE_SECONDS, BRAKING_LOOKAHEAD_SECONDS = .250, .500
local MAX_COAST_INTERVAL, MAX_COAST_ERROR = .025, 1
local COAST_READBACK_TOLERANCE, COAST_RATE_FRACTION = .1, .01
local UNCHANGED_POSITION_METRES, MAX_BLEND_INTERVAL = .01, .05
local STATIONARY_SAMPLE_MAX_AGE = .35
local MAX_SOURCE_AXIS_SPEED = 5000
-- Largest distance between two valid sector positions, each with axes in ±10⁷ m.
local SECTOR_DIAGONAL = 2 * math.sqrt(3) * 1e7
local SPEED_LIMIT_CAP, SPEED_LIMIT_MARGIN = 5000, .25
M.MAX_PREDICTION_SECONDS = PREDICTION_SECONDS

function M.speed_correction_limit(speed, gap)
    return math.min(SPEED_LIMIT_CAP, math.max(MAX_STEP, speed * (math.max(0, gap) + SPEED_LIMIT_MARGIN)))
end
-- The shared buffer's remote-capture continuity bound is independent of
-- the local prediction deadline and tolerates different transit delays.
local CAPTURE_CONTINUITY_LIMIT = 60
local BINDING_FIELDS = {'slot', 'serial', 'epoch', 'sector_macro', 'index', 'actor', 'code', 'generation'}
local COCKPIT_SLOTS = {cockpit = true, cockpit2 = true, cockpit3 = true}

local function number(value, minimum, maximum)
    return type(value) == 'number' and value >= minimum and value <= maximum
end

local function integer(value, maximum)
    return number(value, 1, maximum) and value % 1 == 0
end

local function token(value)
    return type(value) == 'string' and #value == 32 and value:match('^[0-9a-f]+$') ~= nil
end

local function pattern(value, limit, expression)
    return type(value) == 'string' and #value <= limit and value:match(expression) ~= nil
end

local function xyz(value, limit)
    if type(value) ~= 'table' or getmetatable(value) ~= nil then return nil end
    local x, y, z = value.x, value.y, value.z
    if number(x, -limit, limit) and number(y, -limit, limit) and number(z, -limit, limit) then
        return {x = x, y = y, z = z}
    end
end

local function copy(value)
    local detached = {}
    for key, item in pairs(value) do detached[key] = item end
    return detached
end

local function decimal(value)
    return value and ('%.17g'):format(value) or 'unknown'
end

local function coordinates(value)
    return value and table.concat({decimal(value.x), decimal(value.y), decimal(value.z)}, ',') or 'unknown'
end

local function same_binding(value, binding)
    if type(value) ~= 'table' or getmetatable(value) ~= nil then return false end
    for _, key in ipairs(BINDING_FIELDS) do
        if value[key] ~= binding[key] then return false end
    end
    return true
end

local function dist3(a, b)
    local dx, dy, dz = a.x - b.x, a.y - b.y, a.z - b.z
    return math.sqrt(dx * dx + dy * dy + dz * dz)
end

local function stopped(rate)
    return rate and rate[1] == 0 and rate[2] == 0 and rate[3] == 0
end

local function rate_magnitude(rate)
    return math.sqrt(rate[1]^2 + rate[2]^2 + rate[3]^2)
end

-- Only two consecutive reports can establish a direction and a braking trend.
-- Compute the optional display offset once per input, never from a previous
-- correction. Its derivative is not a new speed command for the ship.
local function velocity_lead_seconds(previous, sample)
    if not previous or sample.sequence ~= previous.sequence + 1 then return 0 end
    local elapsed = sample.capture_time - previous.capture_time
    if elapsed <= 0 or elapsed > 2 * TRIAL_INTERPOLATION_DELAY then return 0 end
    local rate, prior = sample.real_rate, previous.rate
    if not rate or not prior then return 0 end
    local forward = rate[1] * prior[1] + rate[2] * prior[2] + rate[3] * prior[3]
    if forward <= 0 then return 0 end

    -- At 80 m/s the buffer spans 10 m. Reduce the lead to zero by
    -- 160 m/s to keep it out of fast turns. Reduce it earlier on braking.
    local speed = rate_magnitude(rate)
    local peak_speed = MAX_VELOCITY_LEAD_METRES / TRIAL_INTERPOLATION_DELAY
    if speed <= 0 or speed >= 2 * peak_speed then return 0 end
    local acceleration = (speed - rate_magnitude(prior)) / elapsed
    local braking_speed = speed + acceleration * BRAKING_LOOKAHEAD_SECONDS
    local eligible_speed = math.max(0, math.min(speed, 2 * peak_speed - speed, braking_speed))
    return TRIAL_INTERPOLATION_DELAY * eligible_speed / speed
end

local function remaining_lead_seconds(latest, now, phase)
    if latest.lead_seconds == 0 then return 0 end
    if phase ~= 'interpolated' and phase ~= 'extrapolated' then return 0 end
    local fade_age = math.max(0, now - latest.arrival - TRIAL_INTERPOLATION_DELAY)
    return latest.lead_seconds * math.max(0, 1 - fade_age / LEAD_FADE_SECONDS)
end

-- A stop can arrive while the delayed track still predicts forward flight.
-- Limit only the component along the last led direction. If the ship has
-- already passed the stop, let the normal blend bring it back. Return
-- true at or beyond the endpoint so X4 also stops between pose writes.
local function limit_advance_at_stop(output, previous_pose, latest)
    local direction = latest.stop_direction
    if not direction or not previous_pose then return false end
    local overshoot, advance, length_squared = 0, 0, 0
    for axis = 1, 3 do
        overshoot = overshoot + (output[axis] - latest.pose[axis]) * direction[axis]
        advance = advance + (output[axis] - previous_pose[axis]) * direction[axis]
        length_squared = length_squared + direction[axis]^2
    end
    if overshoot < 0 then return false end
    if overshoot > 0 and advance > 0 then
        local fraction = math.min(overshoot, advance) / length_squared
        for axis = 1, 3 do output[axis] = output[axis] - fraction * direction[axis] end
    end
    return true
end

local function stationary_pair(previous, sample, arrival)
    if not previous or not stopped(previous.rate) or not stopped(sample.real_rate) then return false end
    local gap = arrival - previous.arrival
    local interval = sample.capture_time - previous.capture_time
    if gap < 0 or gap > STATIONARY_SAMPLE_MAX_AGE or interval <= 0 or interval > STATIONARY_SAMPLE_MAX_AGE then
        return false
    end
    local a, b = previous.pose, sample.pose
    return a[1] == b[1] and a[2] == b[2] and a[3] == b[3]
end

local function matches_stationary_pair(latest, event)
    if not latest or not latest.stationary_pair then return false end
    local age = event.local_time - latest.arrival
    local p, a, t = latest.pose, event.actual, event.target
    return age >= 0 and age <= STATIONARY_SAMPLE_MAX_AGE
        and a.x == p[1] and a.y == p[2] and a.z == p[3]
        and t.x == a.x and t.y == a.y and t.z == a.z
end

local function acked_velocity_record(value)
    local vec = xyz(value, 5000)
    if not vec then return nil end
    if not number(value.game_time, 0, 1e12) then return nil end
    local req = value.request
    if req ~= nil and not integer(req, 9007199254740991) then return nil end
    return {x = vec.x, y = vec.y, z = vec.z, game_time = value.game_time, request = req}
end

function M.new(options)
    if type(options) ~= 'table' or options.enabled ~= true then return nil, 'disabled' end
    local cfg = copy(options)
    for _, key in ipairs({'clock', 'game', 'paused', 'guard', 'read', 'write', 'record', 'fault'}) do
        assert(type(cfg[key]) == 'function', key)
    end
    local buffer = cfg.buffer or X4LAN_MOTION_BUFFER
    local playback = cfg.playback or X4LAN_MOTION_PLAYBACK
    local sample_version = cfg.sample_version or 3
    assert(sample_version == 3 or sample_version == 4)
    local follows_attitude = sample_version == 4
    assert(type(buffer) == 'table' and type(buffer.new) == 'function')
    assert(type(playback) == 'table' and type(playback.new) == 'function')

    local claimed = cfg.binding
    if not (integer(cfg.own_index, 200000) and type(claimed) == 'table' and getmetatable(claimed) == nil
            and COCKPIT_SLOTS[claimed.slot] and integer(claimed.serial, 9007199254740991)
            and integer(claimed.index, 200000) and claimed.index ~= cfg.own_index
            and token(claimed.epoch) and token(claimed.generation)
            and pattern(claimed.sector_macro, 128, '^[A-Za-z0-9_]+$')
            and pattern(claimed.actor, 18, '^0[xX][0-9A-Fa-f]+$')
            and claimed.actor:sub(3):find('[1-9A-Fa-f]')
            and pattern(claimed.code, 7, '^[A-Z0-9][A-Z0-9][A-Z0-9]%-[A-Z0-9][A-Z0-9][A-Z0-9]$')) then
        return nil, 'invalid_cockpit_binding'
    end
    local binding = {}
    for _, key in ipairs(BINDING_FIELDS) do binding[key] = claimed[key] end
    local player, terminal, refusal, last_arrival
    local rendered_source, write_source
    local newest, write_input, write_input_age
    local velocity_steps = cfg.velocity_steps == true
    local continuous = cfg.continuous_playback == true
    local anchored_start = continuous and cfg.anchored_start == true
    local startup_second, startup_rate, startup_step, startup_origin, startup_endpoint
    local startup_source, startup_attitude, startup_rounding
    local native_velocity = cfg.native_velocity == true
    local same_sector_trail = continuous and native_velocity and cfg.flight_trail_trial == true
        and not cfg.private_crossing
    local coast_enabled = continuous and native_velocity and type(cfg.can_coast) == 'function'
    local repeated_tick
    local compensate_arrival = continuous and native_velocity and cfg.trial_arrival_compensation == true
    local velocity_lead = compensate_arrival and same_sector_trail and cfg.trial_velocity_lead == true
    local buffer_delay = compensate_arrival and TRIAL_INTERPOLATION_DELAY or INTERPOLATION_DELAY
    local initial_velocity_pending = continuous and native_velocity and cfg.start_with_reported_velocity == true
    local last_write_requested_motion = false
    local rendered_velocity, write_acked_velocity, write_game_time = nil, nil, nil
    local maximum_step = velocity_steps and VELOCITY_STEP_LIMIT or MAX_STEP
    if continuous then maximum_step = SECTOR_DIAGONAL end
    local speed_limit = not continuous and cfg.wan_speed_limit == true
    if speed_limit then maximum_step = SPEED_LIMIT_CAP end
    local confirmed_write_at = speed_limit and cfg.wan_confirmed_write_at or nil
    local measured_pose, last_display_time, last_display_pose, last_display_rate
    local velocity, sample_count, previous_update = nil, 0, nil
    local authorize_step
    local observation, prior_update, last_real_velocity
    local native_refusal, native_refusal_phase

    local function report_correction(phase, actual)
        if not observation or type(cfg.correction_refused) ~= 'function' then return end
        local target = observation.target
        local dx, dy, dz = target.x - actual.x, target.y - actual.y, target.z - actual.z
        local source = rendered_source
        pcall(cfg.correction_refused, {
            index = binding.index, phase = phase, render_phase = observation.phase,
            sequence = source and ('%.0f'):format(source.sequence) or 'unknown',
            source_time_s = decimal(source and source.source_time),
            capture_time_s = decimal(source and source.capture_time),
            capture_dt_s = decimal(source and source.capture_interval),
            update_dt_s = decimal(prior_update and observation.local_time - prior_update.time),
            last_real_velocity_mps = coordinates(last_real_velocity),
            previous_update_velocity_mps = coordinates(prior_update and prior_update.velocity),
            actual_xyz = coordinates(actual), requested_xyz = coordinates(target),
            distance_m = decimal(math.sqrt(dx * dx + dy * dy + dz * dz)),
        })
    end

    local function newest_speed()
        local rate = newest and newest.rate
        return rate and rate_magnitude(rate) or 0
    end

    local function step_guard(actual, target, now, phase)
        local previous = previous_update
        previous_update = {time = now, velocity = velocity, samples = sample_count}
        local elapsed = previous and now - previous.time
        local limit = speed_limit and M.speed_correction_limit(newest_speed(), math.max(
            confirmed_write_at and now - confirmed_write_at or 0,
            newest and now - newest.previous_arrival or 0,
            newest and newest.capture_interval or 0)) or MAX_STEP
        authorize_step = function(before)
            local dx, dy, dz = target.x - before.x, target.y - before.y, target.z - before.z
            local squared = dx * dx + dy * dy + dz * dz
            if squared <= limit * limit then return true end
            if squared > maximum_step * maximum_step then return false end
            if not previous or previous.samples < 2 or elapsed <= 0 or elapsed > VELOCITY_INTERVAL_LIMIT
                    or (phase ~= 'interpolated' and phase ~= 'extrapolated') then
                return false
            end
            local rate = previous.velocity
            dx, dy, dz = dx - rate.x * elapsed, dy - rate.y * elapsed, dz - rate.z * elapsed
            return dx * dx + dy * dy + dz * dz <= limit * limit
        end
        return authorize_step(actual)
    end

    local function stop(reason, stage)
        if terminal then return false, terminal end
        terminal = reason
        player:stop()
        if stage then pcall(cfg.fault, reason, player:outcome_uncertain(), stage) end
        return false, reason
    end

    local function expiry()
        local ok, now = pcall(cfg.clock)
        if not ok or not number(now, 0, 1e12) then return nil end
        return last_arrival ~= nil and now >= last_arrival + PREDICTION_SECONDS
    end

    local function guard()
        if terminal then return false end
        if cfg.paused() ~= false then
            refusal = 'paused'
        elseif cfg.guard(copy(binding)) ~= true then
            refusal = 'binding_lost'
        else
            return true
        end
        return false
    end

    -- Advance only along the validated initial segment. Leave rounding margin
    -- for the native adapter to recheck displacement immediately before writing.
    local function advance_initial(desired)
        local origin, endpoint = startup_origin, startup_endpoint
        local dx, dy, dz = endpoint[1] - origin[1], endpoint[2] - origin[2], endpoint[3] - origin[3]
        local length = math.sqrt(dx*dx+dy*dy+dz*dz)
        local ux, uy, uz = dx / length, dy / length, dz / length
        local actual = measured_pose
        local ax, ay, az = actual.x - origin[1], actual.y - origin[2], actual.z - origin[3]
        local progress = ax*ux+ay*uy+az*uz
        local lx, ly, lz = ax - progress * ux, ay - progress * uy, az - progress * uz
        local lateral = lx*lx+ly*ly+lz*lz
        if lateral > READBACK_TOLERANCE^2 or progress < -READBACK_TOLERANCE
                or progress > length+READBACK_TOLERANCE then
            refusal = 'correction_out_of_bounds'
            error('unexpected native position outside startup segment')
        end
        if not desired and length - progress <= math.max(STARTUP_ENDPOINT_TOLERANCE, startup_rounding) then return nil end
        local target = desired and (desired[1] - origin[1]) * ux + (desired[2] - origin[2]) * uy
            + (desired[3] - origin[3]) * uz or length
        local limit = VELOCITY_STEP_LIMIT - math.max(STARTUP_STEP_MARGIN, startup_rounding)
        local allowed = math.sqrt(limit ^ 2 - lateral)
        local step = math.max(0,math.min(length,math.max(progress,math.min(target, progress + allowed))))
        return {origin[1] + step * ux, origin[2] + step * uy, origin[3] + step * uz}
    end

    -- X4 can spend one frame changing parent without advancing the actor.
    -- Subtract only the missed forward motion, never more than the gap
    -- to the measured ship. The usual blend then closes that gap over time.
    local function account_for_hold(output, held)
        local length_squared = held.x^2 + held.y^2 + held.z^2
        if not (length_squared > 0 and length_squared < math.huge) or not newest.rate then return end
        if held.x * newest.rate[1] + held.y * newest.rate[2] + held.z * newest.rate[3] <= 0 then return end
        local ahead = (output[1] - measured_pose.x) * held.x
            + (output[2] - measured_pose.y) * held.y + (output[3] - measured_pose.z) * held.z
        if ahead <= 0 then return end
        -- No catch-up was possible during the transfer. Remove the
        -- measured loss once, capped at 50 m. Start blending it back
        -- on the next update, after the actor can actually move.
        local scale = math.min(1, MAX_STEP / math.sqrt(length_squared), ahead / length_squared)
        output[1] = output[1] - held.x * scale
        output[2] = output[2] - held.y * scale
        output[3] = output[3] - held.z * scale
    end

    local function limit_prediction_by_arrival(rendered, now)
        local prediction = rendered.prediction_seconds
        if not prediction then return end

        local age = math.min(PREDICTION_SECONDS, now - newest.arrival)
        -- The capture clock already accounts for arrival jitter. Allow only
        -- its measured excess, up to 50 ms. Reduce that allowance linearly
        -- to zero at the original five-second deadline.
        local limit = age
        if compensate_arrival then
            limit = age + MAX_ARRIVAL_COMPENSATION * (1 - age / PREDICTION_SECONDS)
        end
        if prediction > limit then
            for axis = 1, 3 do
                rendered.pose[axis] = newest.pose[axis] + newest.rate[axis] * limit
            end
        elseif prediction < limit or not rendered.positive_slew_factor then
            return
        end
        if not continuous or not native_velocity or age >= PREDICTION_SECONDS then return end

        -- Position now advances on the arrival clock, even if the capture horizon has elapsed.
        rendered.phase, rendered.linear_velocity = 'extrapolated', nil
        rendered.measured_velocity, rendered.velocity_sequence = newest.rate, newest.sequence
        rendered.positive_slew_factor = nil
        if not compensate_arrival then return end

        -- Both the native command and the next display step need the derivative
        -- of the capped position. Keep the source rate intact.
        local slope = 1 - MAX_ARRIVAL_COMPENSATION / PREDICTION_SECONDS
        local velocity = {}
        for axis = 1, 3 do velocity[axis] = newest.rate[axis] * slope end
        rendered.linear_velocity = velocity
        return velocity
    end

    -- Buffer owns reconstruction. Keep only the original clocks for its at most
    -- 16 source sequences so a delayed readback can identify the exact write.
    local checked_buffer = {}
    function checked_buffer.new(settings)
        local inner, lineage = buffer.new(settings), {}
        return {
            push = function(_, sample, arrival)
                local previous = lineage[#lineage]
                if speed_limit and newest and previous then
                    local dt = math.max(0, sample.capture_time - previous.capture_time)
                    local speed = newest_speed()
                    local a, b = sample.pose, newest.pose
                    local moved = math.sqrt((a[1]-b[1])^2 + (a[2]-b[2])^2 + (a[3]-b[3])^2)
                    if moved > M.speed_correction_limit(speed, dt) + speed * dt then
                        refusal = 'source_discontinuity'
                        return false
                    end
                end
                local bracket
                if cfg.flight_trail_trial == true and previous and sample.trail then
                    bracket = {
                        trusted = true, points = sample.trail, previous_sequence = previous.sequence,
                        current_sequence = sample.sequence, epoch = binding.epoch, index = binding.index,
                        generation = binding.generation, version = sample.version, frame = sample.frame,
                    }
                end
                local buffer_sample = sample
                if sample.trail ~= nil then
                    -- The strict buffer sample has no transport metadata.
                    buffer_sample = copy(sample)
                    buffer_sample.trail = nil
                end
                local ok, reason = inner:push(buffer_sample, arrival, bracket)
                if not ok or reason ~= 'append' then
                    refusal = reason == 'gap' and 'capture_gap'
                        or reason == 'teleport' and 'source_discontinuity' or 'invalid_source_progress'
                    return false
                end
                lineage[#lineage + 1] = {sequence = sample.sequence, source_time = sample.source_time,
                    capture_time = sample.capture_time, arrival = arrival,
                    capture_interval = previous and sample.capture_time - previous.capture_time}
                if #lineage > 16 then table.remove(lineage, 1) end
                local still_stopped = continuous and stationary_pair(newest, sample, arrival)
                local stop_direction
                if velocity_lead and newest and stopped(sample.real_rate) then
                    if newest.lead_seconds > 0 then
                        stop_direction = newest.rate
                    elseif still_stopped then
                        stop_direction = newest.stop_direction
                    end
                end
                newest = {sequence = sample.sequence, pose = sample.pose, rate = sample.real_rate, arrival = arrival,
                    capture_time = sample.capture_time,
                    lead_seconds = velocity_lead and velocity_lead_seconds(newest, sample) or nil,
                    stop_direction = stop_direction, stationary_pair = still_stopped,
                    previous_arrival = previous and previous.arrival or arrival,
                    capture_interval = previous and sample.capture_time - previous.capture_time}
                return true
            end,
            render = function(_, now)
                local rendered = inner:render(now)
                if not rendered then return nil end
                local capped_velocity = limit_prediction_by_arrival(rendered, now)
                local initial_bracket = anchored_start and startup_second and rendered.source_sequence <= startup_second
                    and rendered.phase ~= 'extrapolated' and rendered.phase ~= 'frozen'
                local initial_pose
                if anchored_start and startup_endpoint then
                    initial_pose = advance_initial(initial_bracket and rendered.pose or nil)
                    if initial_pose and not initial_bracket then
                        rendered.source_sequence, rendered.attitude = startup_second, startup_attitude
                        rendered.phase, rendered.linear_velocity = 'interpolated', startup_rate
                    end
                end
                startup_step = initial_pose ~= nil
                local reached_stop = false
                if initial_pose then
                    rendered.pose = initial_pose
                    last_display_time, last_display_pose = now, initial_pose
                    last_display_rate = rendered.linear_velocity or rendered.measured_velocity or startup_rate
                elseif continuous then
                    anchored_start = false
                    -- Integrate the previous flight velocity across the actual render
                    -- interval. Blend the residual toward the latest reconstructed
                    -- position. The blend uses seconds, including after a long frame.
                    local dt = last_display_time and now - last_display_time or 0
                    local weight = 1 - math.exp(-dt / INTERPOLATION_DELAY)
                    local lead = velocity_lead and remaining_lead_seconds(newest, now, rendered.phase) or 0
                    local output = {}
                    for i, axis in ipairs({'x', 'y', 'z'}) do
                        local predicted = measured_pose[axis]
                        if last_display_pose then
                            predicted = last_display_pose[i] + last_display_rate[i] * dt
                        end
                        local position = rendered.pose[i]
                        if lead > 0 then position = position + newest.rate[i] * lead end
                        output[i] = predicted + weight * (position - predicted)
                    end
                    reached_stop = limit_advance_at_stop(output, last_display_pose, newest)
                    if cfg.private_crossing and native_velocity and cfg.take_held_motion then
                        local held = cfg.take_held_motion()
                        if held and last_display_pose then account_for_hold(output, held) end
                    end
                    local prediction_rate = newest.rate
                    if capped_velocity then
                        prediction_rate = capped_velocity
                    elseif rendered.measured_velocity then
                        prediction_rate = rendered.measured_velocity
                    elseif rendered.phase == 'interpolated' then
                        -- Follow the displayed leg. A position correction over a short interval
                        -- can have a steeper slope than any accepted flight velocity.
                        local segment_rate = rendered.linear_velocity
                        local max_axis_speed = segment_rate and math.max(
                            math.abs(segment_rate[1]), math.abs(segment_rate[2]), math.abs(segment_rate[3]))
                        if max_axis_speed and max_axis_speed <= MAX_SOURCE_AXIS_SPEED then
                            prediction_rate = segment_rate
                        elseif not segment_rate and rendered.source_sequence < newest.sequence and last_display_rate then
                            -- A repeated render time can leave an older segment without a derivative.
                            prediction_rate = last_display_rate
                        end
                    end
                    last_display_time, last_display_pose, last_display_rate = now, output, prediction_rate
                    rendered.pose = output
                end
                if native_velocity and not startup_step then
                    if reached_stop or rendered.phase == 'frozen' or rendered.phase == 'held-no-rate'
                            or (rendered.phase == 'held' and not continuous) then
                        rendered_velocity = {x = 0, y = 0, z = 0}
                    elseif rendered.linear_velocity then
                        rendered_velocity = {
                            x = rendered.linear_velocity[1],
                            y = rendered.linear_velocity[2],
                            z = rendered.linear_velocity[3],
                            arrival_source_speed = capped_velocity and newest_speed() or nil,
                            positive_slew_factor = rendered.positive_slew_factor,
                            source_sequence = rendered.source_sequence,
                        }
                    elseif rendered.measured_velocity or newest.rate then
                        local rate = rendered.measured_velocity or newest.rate
                        rendered_velocity = {x = rate[1], y = rate[2], z = rate[3],
                            source_sequence = rendered.velocity_sequence or newest.sequence, uses_source_rate = true}
                    else
                        rendered_velocity = {x = 0, y = 0, z = 0}
                    end
                end
                if initial_pose and not initial_bracket then
                    rendered_source = startup_source
                    return rendered
                end
                for _, source in ipairs(lineage) do
                    if source.sequence == rendered.source_sequence then
                        rendered_source = source
                        return rendered
                    end
                end
            end,
        }
    end

    local function crossing_fresh()
        local now=cfg.clock()
        return newest ~= nil and now>=newest.arrival and now-newest.arrival<=.35
    end

    -- X4 can render twice at one simulation time, then integrate both frames
    -- in the next update. A second position write would add that step twice.
    -- Only skip a forward step the same acknowledged velocity can explain.
    local function defer_repeated_tick(step)
        if not repeated_tick or startup_step or step <= 0 or step > MAX_STEP
                or write_input ~= newest or observation.source_sequence ~= newest.sequence
                or observation.phase ~= 'extrapolated' or not rendered_velocity
                or not crossing_fresh() then return false end
        local actual, target = observation.actual, observation.target
        if follows_attitude and buffer.attitude_changed(actual, target) then return false end
        local rate = repeated_tick.rate
        local speed = math.sqrt(rate.x^2 + rate.y^2 + rate.z^2)
        if speed <= 10 or dist3(rate, rendered_velocity) > speed * COAST_RATE_FRACTION then return false end
        local error_squared, along = 0, 0
        for _, axis in ipairs({'x', 'y', 'z'}) do
            local displacement = target[axis] - actual[axis]
            local residual = displacement - rate[axis] * repeated_tick.elapsed
            error_squared = error_squared + residual * residual
            along = along + displacement * rate[axis]
        end
        return along > 0 and error_squared <= MAX_COAST_ERROR^2
            and cfg.can_coast(actual, target, rate.request, rendered_velocity) == true
    end

    player = assert(playback.new({
        enabled = true, private_crossing = cfg.private_crossing, buffer = checked_buffer, sample_version = sample_version, frame = binding.sector_macro,
        attitude_changed = follows_attitude and buffer.attitude_changed or nil,
        max_age = PREDICTION_SECONDS, max_step = maximum_step,
        step_guard = not continuous and (velocity_steps or speed_limit) and step_guard or nil,
        buffer_options = {delay = buffer_delay, horizon = PREDICTION_SECONDS, start_at_first_pair = cfg.start_at_first_pair,
                          history_identity = cfg.flight_trail_trial == true and {
                              epoch = binding.epoch, index = binding.index, generation = binding.generation} or nil,
                          stale = CAPTURE_CONTINUITY_LIMIT,
                          teleport_distance = continuous and SECTOR_DIAGONAL or speed_limit and SPEED_LIMIT_CAP or MAX_STEP},
        clock = cfg.clock, game = cfg.game, paused = cfg.paused, guard = guard,
        defer_write = coast_enabled and defer_repeated_tick or nil,
        needs_write_at_current_pose = continuous and native_velocity and function()
            if initial_velocity_pending then return true end
            -- A matching pose can still be coasting on the previous velocity request.
            return last_write_requested_motion and not startup_step and rendered_velocity
                and rendered_velocity.x == 0 and rendered_velocity.y == 0 and rendered_velocity.z == 0
        end or nil,
        defer_render = continuous and cfg.defer_render and function()
            local deferred = cfg.defer_render()
            if deferred then
                -- Start the blend from the measured pose after the STOP receipt.
                last_display_pose, last_display_time = nil, nil
            end
            return deferred
        end or nil,
        read = function(timed)
            local observed, read_start, read_end = cfg.read(copy(binding), timed)
            local actual = assert(xyz(observed, 1e7), 'invalid native company hull read')
            measured_pose = actual
            local attitude = follows_attitude and assert(buffer.copy_attitude(observed)) or nil
            -- Legacy XYZ playback leaves native orientation to the adapter.
            actual.yaw, actual.pitch, actual.roll = attitude and attitude.yaw or 0,
                attitude and attitude.pitch or 0, attitude and attitude.roll or 0
            return actual, read_start, read_end
        end,
        write = function(target, before)
            local expired = expiry()
            if expired ~= false then
                refusal = expired and 'stale' or 'invalid_local_clock'
                return false, 'not_dispatched'
            end
            local position = assert(xyz(target, 1e7))
            write_source = rendered_source
            if continuous then
                -- A newer input can arrive before X4 reads this write back.
                write_input = newest
                write_input_age = observation.local_time - newest.arrival
            end
            local authorize = authorize_step
            authorize_step = nil
            local function recheck(actual)
                if expiry() ~= false then return false end
                local permitted = authorize(actual)
                if not permitted then
                    native_refusal, native_refusal_phase = actual, 'native_recheck'
                end
                return permitted
            end
            local attitude = follows_attitude and assert(buffer.copy_attitude(target)) or nil
            local before_dispatch, dispatch_refusal
            if continuous then
                before_dispatch = function(actual)
                    local expired = expiry()
                    if expired ~= false then
                        dispatch_refusal = expired and 'stale' or 'invalid_local_clock'
                        return false
                    end
                    if not startup_step then return true end
                    local dx, dy, dz = position.x - actual.x, position.y - actual.y, position.z - actual.z
                    if dx * dx + dy * dy + dz * dz <= (VELOCITY_STEP_LIMIT - startup_rounding + 1e-7) ^ 2 then return true end
                    -- An initial missed render window cannot turn into a post-loss teleport.
                    dispatch_refusal = 'correction_out_of_bounds'
                    return false
                end
            elseif authorize then
                before_dispatch = recheck
            end
            -- A bounded startup segment needs an unadjusted native position readback.
            -- Native velocity can start after that segment has been confirmed.
            local desired_velocity = native_velocity and not startup_step
                and (rendered_velocity or {x = 0, y = 0, z = 0}) or nil
            local written, outside_native_limit, dispatch = cfg.write(
                copy(binding), position, xyz(before, 1e7), before_dispatch, attitude, desired_velocity, startup_step, cfg.private_crossing == true and crossing_fresh())
            if written == true and desired_velocity then
                initial_velocity_pending = false
                last_write_requested_motion = desired_velocity.x ~= 0 or desired_velocity.y ~= 0 or desired_velocity.z ~= 0
                local wgt = observation and observation.game_time or nil
                write_game_time = wgt
                local acked = type(cfg.acknowledged_velocity) == 'function' and cfg.acknowledged_velocity() or nil
                local valid_ack = acked and acked_velocity_record(acked) or nil
                -- Allow at most MD's 6-significant-digit player.age rounding, never future timestamps.
                local clock_eps = wgt and math.min(0.005, 5e-6 * math.max(1, wgt)) or 0
                if valid_ack and wgt and valid_ack.game_time <= wgt + clock_eps then
                    write_acked_velocity = valid_ack
                else
                    write_acked_velocity = nil
                end
            end
            if written == false and dispatch == 'not_dispatched' then
                -- A guard result is conclusive only when the adapter confirms no native write.
                refusal = dispatch_refusal or refusal
                if startup_step and not refusal then
                    refusal = 'correction_out_of_bounds'
                end
            end
            if written == false and outside_native_limit then
                native_refusal, native_refusal_phase = xyz(outside_native_limit, 1e7), 'native_step_limit'
            end
            return written, dispatch
        end,
        record = function(event)
            local readback = event.kind == 'readback'
            local kind = event.kind
            local effective_error = event.error
            local raw_error = nil
            local credited_velocity = nil
            local keep_visual_motion = false
            if readback then
                if event.elapsed <= 0 then
                    refusal = 'readback_not_later'
                    return false
                end
                if native_velocity and write_game_time then
                    local dt_game = math.max(0, event.game_time - write_game_time)
                    local ack_now = type(cfg.acknowledged_velocity) == 'function' and cfg.acknowledged_velocity() or nil
                    local valid_now = ack_now and acked_velocity_record(ack_now) or nil
                    local clock_eps = math.min(0.005, 5e-6 * math.max(1, event.game_time))
                    if valid_now and valid_now.game_time > event.game_time + clock_eps then
                        valid_now = nil
                    end
                    if write_acked_velocity then
                        -- Require an established velocity already acknowledged at write time.
                        -- If the velocity remained unchanged across [t_w, t_r], verify against the
                        -- single point target + v0 * dt_game. If it changed to v1 during (t_w, t_r],
                        -- use max(err(v0), err(v1)) so any transition whose span exceeds tolerance
                        -- remains unconfirmed instead of certifying an arbitrary segment offset.
                        local v0 = write_acked_velocity
                        local pred_v0 = {
                            x = event.target.x + v0.x * dt_game,
                            y = event.target.y + v0.y * dt_game,
                            z = event.target.z + v0.z * dt_game,
                        }
                        local err_v0 = dist3(event.actual, pred_v0)
                        local same_request = valid_now ~= nil
                            and v0.request ~= nil and valid_now.request == v0.request
                        raw_error = event.error
                        -- An acknowledged velocity can predict movement while
                        -- the next native read still returns the exact setter
                        -- position. Only the visual blend may continue.
                        keep_visual_motion = same_sector_trail and valid_now ~= nil
                            and raw_error <= UNCHANGED_POSITION_METRES and event.elapsed <= MAX_BLEND_INTERVAL
                            and last_display_pose ~= nil
                        if same_request then
                            effective_error = err_v0
                            if coast_enabled and write_game_time == event.game_time
                                    and event.elapsed <= MAX_COAST_INTERVAL and err_v0 < COAST_READBACK_TOLERANCE
                                    and write_input == newest and event.source_sequence == newest.sequence then
                                repeated_tick = {rate = v0, elapsed = event.elapsed}
                            end
                        else
                            local v1 = valid_now or {x = 0, y = 0, z = 0}
                            local pred_v1 = {
                                x = event.target.x + v1.x * dt_game,
                                y = event.target.y + v1.y * dt_game,
                                z = event.target.z + v1.z * dt_game,
                            }
                            effective_error = math.max(err_v0, dist3(event.actual, pred_v1))
                        end
                        if effective_error <= READBACK_TOLERANCE then
                            credited_velocity = {x = v0.x, y = v0.y, z = v0.z}
                        end
                    end
                end
                if effective_error > READBACK_TOLERANCE then
                    if startup_step then
                        refusal = 'correction_out_of_bounds'
                        return false
                    end
                    if not continuous then
                        refusal = 'readback_out_of_bounds'
                        return false
                    end
                    -- Neither a matching setter position nor a transition
                    -- between velocity commands proves native motion.
                    kind = 'position_deviation'
                    if not keep_visual_motion then last_display_pose = nil end
                end
            else
                observation, prior_update = event, previous_update
            end
            local source = readback and write_source or rendered_source
            assert(source and source.sequence == event.source_sequence)
            local recorded = cfg.record({
                kind = kind, slot = binding.slot, serial = binding.serial, epoch = binding.epoch,
                stationary_match = kind == 'observation' and matches_stationary_pair(newest, event) or nil,
                buffer_delay_ms = kind == 'observation' and continuous and buffer_delay * 1000 or nil,
                arrival_limit_ms = kind == 'observation' and compensate_arrival and MAX_ARRIVAL_COMPENSATION * 1000 or nil,
                velocity_lead_limit_m = kind == 'observation' and velocity_lead and MAX_VELOCITY_LEAD_METRES or nil,
                continuous_playback = continuous,
                input_sequence = readback and write_input and write_input.sequence or nil,
                input_position = readback and write_input and {
                    x = write_input.pose[1], y = write_input.pose[2], z = write_input.pose[3],
                } or nil,
                input_velocity = readback and write_input and {
                    x = write_input.rate[1], y = write_input.rate[2], z = write_input.rate[3],
                } or nil,
                input_age = readback and write_input_age or nil,
                applied_velocity = readback and credited_velocity or nil,
                raw_error = raw_error,
                blend_retained = kind == 'position_deviation' and keep_visual_motion or nil,
                index = binding.index, generation = binding.generation, sector_macro = binding.sector_macro,
                code = binding.code, source_sequence = source.sequence, source_time = source.source_time,
                capture_time = source.capture_time, local_time = event.local_time, game_time = event.game_time,
                native_read_start = event.native_read_start, native_read_end = event.native_read_end,
                source_arrival = (readback or cfg.diagnostic_source_arrival == true) and source.arrival or nil,
                actual = xyz(event.actual, 1e7), target = xyz(event.target, 1e7), phase = event.phase,
                error = effective_error, elapsed = event.elapsed,
                actual_attitude = follows_attitude and buffer.copy_attitude(event.actual) or nil,
                target_attitude = follows_attitude and buffer.copy_attitude(event.target) or nil,
            })
            if speed_limit and readback and kind == 'readback' and recorded == true then
                confirmed_write_at = event.local_time - event.elapsed
            end
            return recorded
        end,
        fault = function(_, _, stage)
            local reason = refusal or (stage == 'distance' and 'correction_out_of_bounds') or 'playback_failed'
            stop(reason, stage)
            if reason == 'correction_out_of_bounds' and observation then
                report_correction('playback_distance', observation.actual)
            elseif native_refusal then
                report_correction(native_refusal_phase, native_refusal)
            end
        end,
    }))

    local api = {}
    function api:push(view, sample, arrival)
        if terminal then return false, terminal end
        if not same_binding(view, binding) then return stop('binding_changed', 'binding') end
        if type(sample) ~= 'table' or getmetatable(sample) ~= nil or sample.version ~= sample_version
                or sample.epoch ~= binding.epoch or sample.index ~= binding.index
                or sample.generation ~= binding.generation or sample.sector_macro ~= binding.sector_macro then
            return stop('sample_identity_changed', 'sample')
        end
        local position = xyz(sample, 1e7)
        local attitude = follows_attitude and buffer.copy_attitude(sample.attitude) or nil
        if (follows_attitude and not attitude) or (not follows_attitude and sample.attitude ~= nil) then
            return stop('invalid_attitude', 'sample')
        end
        if not position or not integer(sample.sequence, 9007199254740991)
                or not number(sample.source_time, 0, 1e12) or not number(sample.capture_time, 0, 1e12)
                or not number(arrival, 0, 1e12) then
            return stop('invalid_sample', 'sample')
        end
        local expired = expiry()
        if expired == nil then return stop('invalid_local_clock', 'arrival') end
        if expired or (last_arrival and arrival >= last_arrival + PREDICTION_SECONDS) then
            return stop('arrival_gap', 'arrival')
        end
        local incoming_velocity = xyz(sample.real_velocity, MAX_SOURCE_AXIS_SPEED)
        local anchored_baseline = anchored_start and not last_arrival and sample.real_velocity == nil
        if not incoming_velocity and not anchored_baseline then
            -- Incomplete data cannot start a track, replace a known rate, or
            -- reset the deadline for predictions from the last complete sample.
            if sample.real_velocity == nil then
                velocity, sample_count, previous_update = nil, 0, nil
                return last_arrival ~= nil, 'waiting_for_velocity'
            end
            return stop('invalid_velocity', 'sample')
        end
        local ok, reason = player:push({
            version = sample_version, attitude = attitude, frame = binding.sector_macro, sequence = sample.sequence, source_time = sample.source_time,
            capture_time = sample.capture_time, pose = {position.x, position.y, position.z},
            real_rate = incoming_velocity and {incoming_velocity.x, incoming_velocity.y, incoming_velocity.z} or nil,
            trail = cfg.flight_trail_trial == true and sample.trail or nil,
        }, arrival)
        if not ok then
            if terminal then return false, terminal end
            return stop(reason == 'paused' and 'paused' or 'stale', 'arrival')
        end
        if anchored_baseline then startup_origin = {position.x, position.y, position.z} end
        if anchored_start and incoming_velocity and not startup_second then
            startup_second = sample.sequence
            startup_endpoint = {position.x, position.y, position.z}
            -- X4 takes three float32 coordinates. Bound their combined rounding
            -- by half an ULP at the largest coordinate on this segment.
            local largest = math.max(math.abs(startup_origin[1]), math.abs(startup_origin[2]),
                math.abs(startup_origin[3]), math.abs(position.x), math.abs(position.y), math.abs(position.z))
            local _, exponent = math.frexp(largest)
            startup_rounding = math.ldexp(math.sqrt(3), exponent - 25)
            startup_attitude = attitude
            startup_source = {sequence = sample.sequence, source_time = sample.source_time,
                capture_time = sample.capture_time}
            startup_rate = {incoming_velocity.x,incoming_velocity.y,incoming_velocity.z}
        end
        last_arrival = arrival
        last_real_velocity = incoming_velocity
        if velocity_steps and incoming_velocity then
            velocity, sample_count = incoming_velocity, math.min(sample_count + 1, 2)
        end
        return true
    end

    function api:tick()
        if terminal then return false, terminal end
        -- Only this tick's completed readback can qualify. A skipped write
        -- creates no readback and cannot authorize a second omission.
        repeated_tick = nil
        if not player:tick() then return false, terminal end
        local state = player:state()
        if state == 'paused' or state == 'stale' then return stop(state, 'lifetime') end
        local expired = expiry()
        if expired == nil then return stop('invalid_local_clock', 'lifetime') end
        if expired then return stop('stale', 'lifetime') end
        return true
    end

    function api:stop()
        if not terminal then stop('stopped') end
        return true
    end

    function api:crossing_fresh() return crossing_fresh() end
    function api:state() return terminal or player:state() end
    function api:outcome_uncertain() return player:outcome_uncertain() end
    return api
end

X4LAN_COMPANY_HULL_PLAYBACK = M
return M
