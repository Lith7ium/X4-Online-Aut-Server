-- Opt-in receiving-cockpit Company ship playback with independent per-ship 5 s loss limit, strict generation checks, and reacquisition (up to 3 pilots).
-- Reuses X4LAN_COMPANY_HULL_PLAYBACK (X4LAN_MOTION_BUFFER + X4LAN_MOTION_PLAYBACK) and X4LAN_COMPANY_HULL_PLAYBACK_X4.
local M = {}
local MAX_STEP = 50
local FIRST_CONTACT_DISTANCE, FIRST_CONTACT_AGE = 250, .25
local READBACK_TOLERANCE = 3
local SPEED_LIMIT_CAP = 5000
local COCKPIT_SLOTS = {'cockpit', 'cockpit2', 'cockpit3'}

local function dist3(a, b)
    local dx, dy, dz = a.x - b.x, a.y - b.y, a.z - b.z
    return math.sqrt(dx * dx + dy * dy + dz * dz)
end

local function hex32(value)
    return type(value) == 'string' and #value == 32 and value:match('^[0-9a-f]+$') ~= nil
end

local function watermark(sample, arrival)
    return {sequence = sample.sequence, capture_time = sample.capture_time, source_time = sample.source_time,
            arrival = arrival, version = sample.version}
end

local function alignment(sample, written_at, arrival, first_contact)
    return {target = {x = sample.x, y = sample.y, z = sample.z}, sequence = sample.sequence,
            source_time = sample.source_time, capture_time = sample.capture_time, generation = sample.generation,
            written_at = written_at, arrival = arrival, first_contact = first_contact}
end

local function first_contact_matches(previous, sample, arrival, now)
    local elapsed = sample.capture_time - previous.capture_time
    local velocity = sample.real_velocity
    if elapsed <= 0 or elapsed > FIRST_CONTACT_AGE or now - previous.arrival > FIRST_CONTACT_AGE
            or arrival < previous.arrival or type(velocity) ~= 'table' then return false end
    local squared_error = 0
    for _, axis in ipairs({'x', 'y', 'z'}) do
        local rate = velocity[axis]
        if type(rate) ~= 'number' or not (math.abs(rate) <= 5000) then return false end
        local residual = sample[axis] - previous.position[axis] - rate * elapsed
        squared_error = squared_error + residual * residual
    end
    return squared_error <= MAX_STEP ^ 2
end

function M.new(options)
    assert(type(options) == 'table' and options.enabled == true, 'explicit cockpit playback opt-in required')
    local own_index = options.own_index
    assert(type(own_index) == 'number' and own_index % 1 == 0 and own_index >= 1 and own_index <= 200000,
        'invalid own_index')
    local target_index = options.target_index
    if target_index ~= nil then
        assert(type(target_index) == 'number' and target_index % 1 == 0 and target_index >= 1
            and target_index <= 200000 and target_index ~= own_index, 'invalid cockpit target_index')
    end
    local slot_name = options.slot or 'cockpit'
    assert(slot_name == 'cockpit' or slot_name == 'cockpit2' or slot_name == 'cockpit3', 'invalid cockpit slot')
    local factory = options.playback or X4LAN_COMPANY_HULL_PLAYBACK
    local prediction_seconds = assert(factory.MAX_PREDICTION_SECONDS)
    local allow_reacquire_align = options.allow_reacquire_align == true
    local speed_limit = type(options.wan) == 'table' and options.wan.speed_limit == true
    local flight_trace = options.flight_trace
    local confirmed_alignment
    local bounded_first_contact = options.trial_first_contact == true and options.continuous_playback == true

    -- Shared per-ship ledgers preserve revocation, reacquisition eligibility, and monotone watermarks across slot re-entry.
    local revoked_by_index = options.revoked_by_index or {}
    local reacquire_by_index = options.reacquire_by_index or {}
    local last_by_index_gen = options.last_by_index_gen or {}

    local binding, session, controller
    local playback_failure_stage
    local active_index = nil
    local active_generation = nil
    local pending_align, first_contact
    local last_tick_now = nil
    local closed = false
    local velocity_cleanup_uncertain = false
    local velocity_uncertain_reason = nil

    local stats = {
        slot = slot_name,
        binds = 0,
        writes = 0,
        same_tick_coasts = 0,
        readbacks = 0,
        stale_cutoffs = 0,
        withdrawals = 0,
        reacquisitions = 0,
        alignments = 0,
        generation_rejections = 0,
        refusals_over_50m = 0,
    }

    local function watermark_key(index, generation)
        return tostring(index) .. ':' .. tostring(generation)
    end

    local function is_revoked(index, generation)
        local bucket = revoked_by_index[index]
        return bucket ~= nil and bucket[generation] == true
    end

    local function mark_revoked(index, generation)
        if not hex32(generation) then return end
        local bucket = revoked_by_index[index]
        if not bucket then
            bucket = {}
            revoked_by_index[index] = bucket
        end
        bucket[generation] = true
    end

    local function emit(kind, detail)
        if type(options.on_event) == 'function' then
            local payload = detail or {}
            payload.slot = payload.slot or slot_name
            pcall(options.on_event, kind, payload)
        end
    end

    local function paused()
        return options.paused and options.paused() ~= false
    end

    local function record_velocity_uncertainty(reason, stage)
        if velocity_cleanup_uncertain then return true end
        velocity_cleanup_uncertain = true
        velocity_uncertain_reason = reason or 'velocity_cleanup_uncertain'
        closed = true
        local idx = binding and binding.index or active_index
        if flight_trace then flight_trace:flush(velocity_uncertain_reason, stage or 'velocity_cleanup') end
        emit('closed_uncertain', {
            index = idx, reason = 'velocity_cleanup_uncertain', detail = velocity_uncertain_reason,
        })
        if options.fault then
            options.fault('velocity_cleanup_uncertain', true, stage or 'velocity_cleanup')
        end
        return true
    end

    local function stop_controller()
        playback_failure_stage = nil
        if not controller then return end
        controller:stop()
        controller = nil
        if options.on_track_stop then pcall(options.on_track_stop, slot_name) end
    end

    local function poll_velocity_uncertainty(stage)
        if options.adapter and options.adapter.tick then
            pcall(options.adapter.tick, options.adapter)
        end
        local unc, reason = false, nil
        if session and session.cleanup_uncertain then
            local ok_u, u, r = pcall(session.cleanup_uncertain, session)
            if ok_u and u then unc, reason = true, r end
        end
        if not unc and options.adapter and options.adapter.cleanup_uncertain then
            local ok_u, u, r = pcall(options.adapter.cleanup_uncertain, options.adapter)
            if ok_u and u then unc, reason = true, r end
        end
        if unc then
            stop_controller()
            if session then session:close(); session = nil end
            pending_align, first_contact = nil, nil
            return record_velocity_uncertainty(reason, stage)
        end
        return velocity_cleanup_uncertain
    end

    local function stop_track()
        if pending_align and pending_align.first_contact then
            -- Its native setter may have succeeded; a second alignment is unsafe.
            closed = true
        end
        stop_controller()
        if session then
            local closed_clean, close_reason = session:close()
            local s_unc, s_reason = false, nil
            if session.cleanup_uncertain then
                local ok_u, u, r = pcall(session.cleanup_uncertain, session)
                if ok_u and u then s_unc, s_reason = true, r end
            end
            session = nil
            if closed_clean == false or s_unc then
                record_velocity_uncertainty(s_reason or close_reason or 'velocity_stop_unproved', 'velocity_stop')
            end
        end
        pending_align, first_contact = nil, nil
    end

    local function same_hull(observed, current)
        return observed and current and observed.epoch == current.epoch
            and observed.index == current.index and observed.actor == current.actor
            and observed.code == current.code and observed.sector_macro == current.sector_macro
            and observed.idle_captain == current.idle_captain
    end

    local function same_view(observed, serial)
        return binding and serial == binding.serial and same_hull(observed, binding)
    end

    local function settle_alignment(now)
        if not pending_align then return true end
        if now <= pending_align.written_at then return true end
        if paused() or not session or session:guard() ~= true then
            stop_track()
            return false
        end
        local initial = pending_align.first_contact
        if initial and now - pending_align.arrival >= prediction_seconds then
            stop_track()
            options.fault('first_contact_readback_expired')
            return false
        end
        local actual, read_start, read_end = session:read(true)
        if not actual or (initial and not session:first_contact_in_range(actual, pending_align.target)) then
            stop_track()
            options.fault('alignment_read_failed')
            return false
        end
        local err = dist3(actual, pending_align.target)
        local elapsed = now - pending_align.written_at
        local rec = {
            kind = 'alignment_readback',
            slot = slot_name,
            serial = binding.serial,
            epoch = binding.epoch,
            index = binding.index,
            generation = pending_align.generation,
            sector_macro = binding.sector_macro,
            code = binding.code,
            source_sequence = pending_align.sequence,
            source_time = pending_align.source_time,
            capture_time = pending_align.capture_time,
            native_read_start = read_start, native_read_end = read_end, source_arrival = pending_align.arrival,
            local_time = now,
            game_time = options.game(),
            actual = actual,
            target = pending_align.target,
            phase = pending_align.radar_arrival and 'radar_arrival_aligned'
                or initial and 'first_contact_aligned' or 'reacquire_aligned',
            error = err,
            elapsed = elapsed,
        }
        stats.readbacks = stats.readbacks + 1
        local recorded = options.record(rec)
        if err > READBACK_TOLERANCE or (initial and recorded ~= true) then
            stop_track()
            options.fault('alignment_readback_out_of_bounds')
            return false
        end
        if pending_align.radar_arrival and not session:confirm_motion() then
            stop_track()
            options.fault('alignment_zone_unconfirmed')
            return false
        end
        pending_align = nil
        if initial then
            emit('first_contact_confirmed', {index = rec.index, error = err, sequence = rec.source_sequence})
            return true
        end
        local aligned_binding = binding
        -- Close the alignment session so the next velocity sample opens a fresh controller on this aligned pose.
        stop_track()
        if speed_limit and recorded == true and type(rec.capture_time) == 'number'
                and rec.capture_time >= 0 and rec.capture_time <= 1e12 then
            confirmed_alignment = {binding = aligned_binding, written_at = now - elapsed, capture_time = rec.capture_time}
        end
        emit('reacquire_aligned_confirmed', {
            index = rec.index, error = err, elapsed = elapsed, sequence = rec.source_sequence,
        })
        return true
    end

    local function retire(reason)
        local idx = binding and binding.index or active_index
        local uncertain = controller and controller:outcome_uncertain() == true
        local stage = playback_failure_stage
        if flight_trace then flight_trace:flush(reason, stage) end
        stop_track()
        if uncertain then
            closed = true
            if not velocity_cleanup_uncertain then
                emit('closed_uncertain', {index = idx, reason = reason, stage = stage})
            end
            return
        end
        if closed then return end
        if reason == 'stale' or reason == 'arrival_gap' then
            stats.stale_cutoffs = stats.stale_cutoffs + 1
            if idx then reacquire_by_index[idx] = true end
            emit('stale_5s', {index = idx, reason = reason})
        elseif reason == 'correction_out_of_bounds' then
            stats.refusals_over_50m = stats.refusals_over_50m + 1
            if idx and speed_limit then reacquire_by_index[idx] = true end
            emit('refused_over_50m', {index = idx, reason = reason})
        else
            if idx then reacquire_by_index[idx] = true end
            emit('track_stopped', {index = idx, reason = reason, stage = stage})
        end
    end

    local function accept_binding(verified)
        binding = verified
        active_index = verified.index
        active_generation = verified.generation
        if flight_trace then flight_trace:bind(verified) end
    end

    local function reacquire_limit(verified, sample, now)
        local aligned = confirmed_alignment
        local v = sample.real_velocity
        if not aligned or not same_hull(verified, aligned.binding)
                or verified.generation ~= aligned.binding.generation or type(v) ~= 'table'
                or not (now - aligned.written_at < prediction_seconds)
                or type(sample.capture_time) ~= 'number'
                or not (sample.capture_time >= aligned.capture_time and sample.capture_time <= 1e12) then
            return MAX_STEP
        end
        local squared = 0
        for _, axis in ipairs({'x', 'y', 'z'}) do
            local rate = v[axis]
            if type(rate) ~= 'number' or not (math.abs(rate) <= SPEED_LIMIT_CAP) then return MAX_STEP end
            squared = squared + rate * rate
        end
        local gap = math.max(0, now - aligned.written_at, sample.capture_time - aligned.capture_time)
        return factory.speed_correction_limit(math.sqrt(squared), gap), now - gap
    end

    local function new_controller(verified, active_session, sample_version, startup)
        playback_failure_stage = nil
        stats.binds = stats.binds + 1
        local rendered_sequence
        local source = options.retirements and {} or nil
        verified.transit_source = source
        local continuous = options.continuous_playback == true and active_session.tracks_active_pilot
            and active_session:tracks_active_pilot()
        return assert(factory.new({
            enabled = true, own_index = own_index, binding = verified, velocity_steps = true,
            continuous_playback = continuous,
            trial_arrival_compensation = options.trial_arrival_compensation == true,
            trial_velocity_lead = options.trial_velocity_lead == true,
            can_coast = options.trial_same_tick_coast == true and active_session.can_coast
                and function(actual, target, request, rate)
                    if not active_session:can_coast(actual, target, request, rate) then return false end
                    stats.same_tick_coasts = stats.same_tick_coasts + 1
                    return true
                end or nil,
            flight_trail_trial = options.flight_trail_trial == true,
            wan_speed_limit = speed_limit,
            wan_confirmed_write_at = startup.aligned_at,
            native_velocity = options.native_velocity == true,
            private_crossing = active_session.poll_crossing ~= nil,
            take_held_motion = active_session.take_held_motion
                and function() return active_session:take_held_motion() end or nil,
            diagnostic_source_arrival = flight_trace ~= nil,
            start_with_reported_velocity = startup.radar_arrival,
            acknowledged_velocity = options.native_velocity == true and function()
                return active_session.acknowledged_velocity and active_session:acknowledged_velocity() or nil
            end or nil,
            sample_version = sample_version, start_at_first_pair = startup.first_pair, anchored_start = startup.anchored,
            clock = options.clock, game = options.game, paused = options.paused,
            guard = function() return active_session:guard() end,
            defer_render = options.native_velocity == true and active_session.defer_render
                and function() return active_session:defer_render() end or nil,
            read = function(_, timed) return active_session:read(timed) end,
            write = function(_, target, before, recheck, attitude, linear_velocity, startup_step, crossing_fresh)
                -- The position write itself can enter a superhighway before
                -- velocity.apply. Track only this write, never queued input.
                local previous
                if source then
                    previous, source.sequence, source.issuing = source.sequence, nil, rendered_sequence
                end
                local ok, outside_native_limit, dispatch = active_session:write(
                    target, before, recheck, attitude, continuous, linear_velocity, startup_step,
                    speed_limit and not continuous and SPEED_LIMIT_CAP or nil, crossing_fresh)
                if source then
                    if ok == true or dispatch == 'pending_external' then
                        source.sequence = source.issuing
                        local rate_sequence = linear_velocity and linear_velocity.source_sequence
                        if rate_sequence and (not source.sequence or rate_sequence > source.sequence) then
                            source.sequence = rate_sequence
                        end
                    elseif dispatch == 'not_dispatched' then source.sequence = previous end
                    source.issuing, rendered_sequence = nil, nil
                end
                if ok == true then stats.writes = stats.writes + 1 end
                return ok, outside_native_limit, dispatch
            end,
            correction_refused = function(detail)
                emit('active_correction_refused', detail)
            end,
            record = function(ev)
                if source and ev.kind == 'observation' then rendered_sequence = ev.source_sequence end
                if flight_trace and ev.kind == 'observation' then
                    flight_trace:add('frame', ev.local_time, ev.source_sequence, ev.source_arrival)
                end
                if options.record(ev) ~= true then return false end
                if ev.stationary_match and active_session.confirm_stationary_view then
                    active_session:confirm_stationary_view()
                end
                if ev.kind == 'readback' then
                    if active_session.confirm_motion and not active_session:confirm_motion() then return false end
                    stats.readbacks = stats.readbacks + 1
                    if options.on_verified_readback then pcall(options.on_verified_readback, ev) end
                end
                return true
            end,
            fault = function(reason, uncertain, stage)
                if reason == 'playback_failed' and type(stage) == 'string' and #stage <= 32
                        and stage:match('^[a-z][a-z_]*$') then
                    playback_failure_stage = stage
                end
                if reason == 'correction_out_of_bounds' then
                    stats.refusals_over_50m = stats.refusals_over_50m + 1
                end
                options.fault(reason, uncertain, stage)
            end,
        }))
    end

    local function start_anchored(verified, native_session, previous, sample, arrival)
        local track = new_controller(verified, native_session, sample.version, {first_pair = true, anchored = true})
        local ok, reason = track:push(verified, previous.baseline, previous.arrival)
        if ok then ok, reason = track:push(verified, sample, arrival) end
        if not ok then
            track:stop()
            native_session:close()
            return false, reason
        end
        accept_binding(verified)
        controller, session = track, native_session
        reacquire_by_index[verified.index] = false
        last_by_index_gen[watermark_key(verified.index, verified.generation)] = watermark(sample, arrival)
        return true, 'anchored_pair'
    end

    local function start_first_contact(verified, native_session, sample, arrival, previous, authorize_radar)
        local use_radar = authorize_radar ~= nil
        local candidate = new_controller(verified, native_session, sample.version,
            {first_pair = not use_radar, radar_arrival = use_radar})
        local ok, reason = candidate:push(verified, sample, arrival)
        if not ok then
            candidate:stop()
            native_session:close()
            return false, reason
        end
        local function still_fresh(native_position)
            if use_radar then
                local now = options.clock()
                return now >= arrival and now - arrival <= FIRST_CONTACT_AGE and authorize_radar()
            end
            return options.clock() - previous.arrival <= FIRST_CONTACT_AGE
                and dist3(native_position, previous.position) <= MAX_STEP
        end
        local aligned, failure
        if use_radar then
            aligned, failure = native_session:align_radar_arrival(sample, still_fresh)
        else
            aligned, failure = native_session:align(sample, still_fresh)
        end
        if not aligned then
            if failure == 'unconfirmed' then closed = true end
            candidate:stop()
            native_session:close()
            return false, 'first_contact_refused'
        end
        accept_binding(verified)
        controller, session = candidate, native_session
        stats.alignments = stats.alignments + 1
        pending_align = alignment(sample, options.clock(), arrival, true)
        pending_align.radar_arrival = use_radar
        reacquire_by_index[verified.index] = false
        last_by_index_gen[watermark_key(verified.index, verified.generation)] = watermark(sample, arrival)
        return true, 'aligned'
    end

    local ctrl = {}

    function ctrl:close()
        closed = true
        stop_track()
    end

    function ctrl:stats()
        local out = {}
        for k, v in pairs(stats) do out[k] = v end
        out.active = controller ~= nil
        out.closed = closed
        out.velocity_cleanup_uncertain = velocity_cleanup_uncertain
        out.velocity_uncertain_reason = velocity_uncertain_reason
        out.active_index = active_index
        out.active_generation = active_generation
        out.reacquire_align_allowed = active_index ~= nil and (reacquire_by_index[active_index] == true) or false
        return out
    end

    function ctrl:view(observed, serial)
        if poll_velocity_uncertainty('velocity_view') or closed then return end
        if first_contact and (first_contact.serial ~= serial or not same_hull(observed, first_contact)) then
            first_contact = nil
        end
        if not binding then return end
        if observed == nil or not same_view(observed, serial) then
            local prev_index = binding.index
            if controller or pending_align then
                stop_track()
            end
            if not closed and (observed == nil or not same_hull(observed, binding)) then
                stats.withdrawals = stats.withdrawals + 1
                reacquire_by_index[prev_index] = true
                if active_index == prev_index then
                    active_index = nil
                    active_generation = nil
                end
                emit('withdrawn', {index = prev_index})
            end
            binding = nil
        end
    end

    function ctrl:end_track(observed, serial, generation)
        if poll_velocity_uncertainty('velocity_end_track') or closed or not observed then return end
        if target_index ~= nil and observed.index ~= target_index then return end
        mark_revoked(observed.index, generation)
        if first_contact and first_contact.index == observed.index and first_contact.generation == generation then
            first_contact = nil
        end
        local matches_active = (active_index == observed.index and active_generation == generation)
        local matches_binding = (binding and same_view(observed, serial) and binding.generation == generation)
        if matches_active or matches_binding then
            stop_track()
            if matches_active then
                active_generation = nil
            end
            binding = nil
            if not closed then
                reacquire_by_index[observed.index] = true
                emit('generation_revoked', {index = observed.index, generation = generation})
            end
        end
    end

    function ctrl:probe_step_guard(offset_m)
        if closed or paused() then return false, 'unavailable' end
        if not session then return false, 'not_bound' end
        local actual = session:read()
        if not actual then return false, 'read_failed' end
        local dest = {x = actual.x + (offset_m or 120), y = actual.y, z = actual.z}
        local step = dist3(dest, actual)
        if step > MAX_STEP then
            stats.refusals_over_50m = stats.refusals_over_50m + 1
            emit('refused_over_50m', {index = binding and binding.index, dist = step, max_step = MAX_STEP})
            return false, 'correction_out_of_bounds', step
        end
        return true, 'within_bounds', step
    end

    function ctrl:tick(update_started_at)
        if flight_trace and controller and update_started_at then flight_trace:add('tick', update_started_at) end
        if poll_velocity_uncertainty('velocity_tick') or closed then return end
        if paused() then
            first_contact = nil
            if controller or pending_align then
                local idx = binding and binding.index or active_index
                stop_track()
                if not closed then
                    if idx then reacquire_by_index[idx] = true end
                    emit('paused_stop', {index = idx})
                end
            end
            return
        end
        local now = options.clock()
        if last_tick_now ~= nil and now <= last_tick_now then
            return
        end
        last_tick_now = now
        if pending_align then
            -- An alignment written while draining UDP must settle on a later update.
            if (update_started_at or now) <= pending_align.written_at then return end
            local radar_arrival = pending_align.radar_arrival
            if not settle_alignment(now) or not radar_arrival then return end
        end
        if controller then
            if session and session.poll_crossing then
                local ready, reason=session:poll_crossing(controller:crossing_fresh())
                if ready==false then retire(reason); return end
                if ready==nil then return end
            end
            local ok, reason = controller:tick()
            if not ok then retire(reason or controller:state()) end
        end
    end

    function ctrl:sample(observed, serial, sample, arrival, _, placement)
        if poll_velocity_uncertainty('velocity_sample') then return false, 'velocity_cleanup_uncertain' end
        if closed or not observed or observed.index == own_index then return false, 'ineligible' end
        if target_index ~= nil and observed.index ~= target_index then return false, 'other_target' end
        if paused() then
            first_contact = nil
            if controller or pending_align then
                local idx = binding and binding.index or active_index
                stop_track()
                if idx then reacquire_by_index[idx] = true end
            end
            return false, 'paused'
        end
        local now = options.clock()
        if type(arrival) ~= 'number' or not (arrival >= 0 and arrival <= now)
                or now - arrival >= prediction_seconds then
            return false, 'expired_arrival'
        end
        if sample.version ~= 3 and sample.version ~= 4 then return false, 'invalid_sample_version' end
        if not hex32(sample.generation) then
            stats.generation_rejections = stats.generation_rejections + 1
            return false, 'invalid_generation'
        end
        local ship_index = observed.index
        if is_revoked(ship_index, sample.generation) then
            stats.generation_rejections = stats.generation_rejections + 1
            emit('rejected_revoked_generation', {
                index = ship_index, generation = sample.generation, sequence = sample.sequence,
            })
            return false, 'revoked_generation'
        end

        -- Switch ship cleanly if this slot previously held a different ship that was withdrawn.
        if active_index ~= nil and active_index ~= ship_index then
            if controller or pending_align then
                stop_track()
                reacquire_by_index[active_index] = true
            end
            binding = nil
            active_index = nil
            active_generation = nil
        end

        -- Strict generation check: never mix poses across two active grants without prior END/retirement.
        local replacing_generation = active_index == ship_index and active_generation ~= nil
            and sample.generation ~= active_generation
        if replacing_generation and (controller or pending_align) then
            stats.generation_rejections = stats.generation_rejections + 1
            emit('generation_mismatch', {
                index = ship_index, expected = active_generation, actual = sample.generation,
            })
            return false, 'generation_mismatch'
        end

        if flight_trace and controller and same_view(observed, serial) then
            flight_trace:add('arrival', now, sample.sequence, arrival)
        end
        if pending_align and not pending_align.first_contact then return true, 'alignment_pending' end
        if pending_align and not same_view(observed, serial) then return false, 'binding_changed' end

        local wkey = watermark_key(ship_index, sample.generation)
        local last = last_by_index_gen[wkey]
        if last then
            if sample.version ~= last.version then return false, 'sample_version_changed' end
            if not (sample.sequence > last.sequence and sample.capture_time > last.capture_time
                    and sample.source_time >= last.source_time and arrival >= last.arrival) then
                return false, 'non_monotone'
            end
            local deadline = last.arrival + prediction_seconds
            if now >= deadline then
                if arrival < deadline then return false, 'pre_deadline_sample' end
                if controller then self:tick() end
                if closed or controller then return false, 'waiting_cutoff_settle' end
            end
        end

        -- If currently unbound (initial start OR reacquisition after loss/withdrawal/revocation):
        if not controller then
            local probe_binding = {
                slot = slot_name, serial = serial, epoch = observed.epoch, index = ship_index,
                actor = observed.actor, code = observed.code, sector_macro = observed.sector_macro,
                idle_captain = observed.idle_captain,
                generation = sample.generation,
            }
            local temp_session, bind_reason = options.adapter:bind(probe_binding)
            if not temp_session then
                if bind_reason == 'stop_pending' then
                    emit('handoff_deferred_stop_pending', {
                        index = ship_index, generation = sample.generation, sequence = sample.sequence,
                    })
                    return false, 'stop_pending'
                end
                options.fault('native_binding')
                return false, 'native_binding'
            end
            if options.retirements then options.retirements[ship_index] = nil end
            local actual = temp_session:read()
            if not actual then
                temp_session:close()
                return false, 'read_failed'
            end
            local gap = dist3({x = sample.x, y = sample.y, z = sample.z}, actual)
            if placement and options.continuous_playback == true and sample.version == 4
                    and now - arrival <= FIRST_CONTACT_AGE then
                local proof = placement:arrival(probe_binding, sample, arrival)
                if proof then
                    if not sample.real_velocity then
                        temp_session:close()
                        last_by_index_gen[wkey] = watermark(sample, arrival)
                        return true, 'waiting_for_arrival_velocity'
                    end
                    first_contact = nil
                    return start_first_contact(probe_binding, temp_session, sample, arrival, nil, function()
                        return placement:consume_arrival(proof)
                    end)
                end
            end
            local align_allowed = reacquire_by_index[ship_index] == true or replacing_generation
            local previous = first_contact
            first_contact = nil
            local limit, aligned_at = reacquire_limit(probe_binding, sample, now)
            if gap > limit then
                local matching_contact = previous and not align_allowed and previous.serial == serial
                    and (previous.baseline or gap <= FIRST_CONTACT_DISTANCE)
                    and same_hull(previous, probe_binding) and previous.generation == sample.generation
                    and first_contact_matches(previous, sample, arrival, now)
                if matching_contact and previous.baseline
                        and sample.sequence == previous.baseline.sequence + 1
                        and sample.epoch == observed.epoch and sample.index == observed.index
                        and sample.sector_macro == observed.sector_macro
                        and dist3(actual, previous.position) <= READBACK_TOLERANCE
                        and temp_session.in_radar and temp_session:in_radar(actual, sample) then
                    return start_anchored(probe_binding, temp_session, previous, sample, arrival)
                end
                if matching_contact and gap <= FIRST_CONTACT_DISTANCE then
                    return start_first_contact(probe_binding, temp_session, sample, arrival, previous)
                end
                -- A visible pilot can be kilometres ahead of the local ship even
                -- without a sector change. Start from the fresh server pose once,
                -- then resume interpolation after X4 confirms the write.
                if options.continuous_playback == true and options.native_velocity == true and sample.version == 4 then
                    if not sample.real_velocity or now - arrival > FIRST_CONTACT_AGE then
                        temp_session:close()
                        return false, 'waiting_for_fresh_flight'
                    end
                    return start_first_contact(probe_binding, temp_session, sample, arrival, nil, function()
                        return temp_session:tracks_active_pilot()
                            and (not placement or placement:allows_visible_alignment(probe_binding))
                    end)
                end
                if not align_allowed or not allow_reacquire_align or type(temp_session.align) ~= 'function' then
                    temp_session:close()
                    stats.refusals_over_50m = stats.refusals_over_50m + 1
                    emit('refused_over_50m', {
                        index = ship_index, dist = gap, max_step = limit, stage = 'reacquire',
                    })
                    return false, 'correction_out_of_bounds'
                end
                -- Strictly ONE authorized post-loss/post-withdrawal alignment per episode for this ship.
                confirmed_alignment = nil
                reacquire_by_index[ship_index] = false
                local ok_align = temp_session:align({x = sample.x, y = sample.y, z = sample.z})
                if ok_align ~= true then
                    temp_session:close()
                    binding, active_index, active_generation = nil, nil, nil
                    options.fault('alignment_failed')
                    return false, 'alignment_failed'
                end
                accept_binding(probe_binding)
                session = temp_session
                stats.alignments = stats.alignments + 1
                stats.reacquisitions = stats.reacquisitions + 1
                pending_align = alignment(sample, now, arrival, false)
                last_by_index_gen[wkey] = watermark(sample, arrival)
                emit('reacquire_aligned', {
                    index = ship_index, dist = gap, sequence = sample.sequence,
                    mode = observed.mode or slot_name,
                })
                return true, 'aligned'
            end
            if not sample.real_velocity then
                -- A fresh velocity-less baseline can identify the first contact.
                -- It cannot grant the normal post-loss reacquisition permission.
                if options.trial_first_contact == true and not align_allowed and not active_index then
                    if (not last or previous)
                            and sample.epoch == observed.epoch and sample.index == ship_index
                            and sample.sector_macro == observed.sector_macro and temp_session.first_contact_in_range
                            and temp_session:first_contact_in_range(actual, sample) then
                        first_contact = probe_binding
                        first_contact.position = {x = sample.x, y = sample.y, z = sample.z}
                        first_contact.arrival, first_contact.capture_time = arrival, sample.capture_time
                        if bounded_first_contact and not last and sample.version == 4 and gap <= READBACK_TOLERANCE then
                            first_contact.baseline = {
                                version = sample.version, epoch = sample.epoch, index = sample.index,
                                sector_macro = sample.sector_macro, generation = sample.generation,
                                sequence = sample.sequence, source_time = sample.source_time, capture_time = sample.capture_time,
                                x = sample.x, y = sample.y, z = sample.z,
                                attitude = X4LAN_MOTION_BUFFER.copy_attitude(sample.attitude),
                            }
                        end
                    end
                else
                    accept_binding(probe_binding)
                end
                temp_session:close()
                last_by_index_gen[wkey] = watermark(sample, arrival)
                return true, 'baseline_recorded'
            end
            local candidate = new_controller(probe_binding, temp_session, sample.version, {aligned_at = aligned_at})
            local ok, reason = candidate:push(probe_binding, sample, arrival)
            if not ok then
                candidate:stop()
                temp_session:close()
                return false, reason
            end
            accept_binding(probe_binding)
            controller, session = candidate, temp_session
            confirmed_alignment = nil
            if align_allowed then
                stats.reacquisitions = stats.reacquisitions + 1
                emit('reacquired_direct', {
                    index = ship_index, dist = gap, sequence = sample.sequence,
                    mode = observed.mode or slot_name,
                })
            end
            reacquire_by_index[ship_index] = false
        else
            local ok, reason = controller:push(binding, sample, arrival)
            if not ok then
                retire(reason or controller:state())
                return false, reason
            end
            if not sample.real_velocity then return true, 'waiting_for_velocity' end
        end
        last_by_index_gen[wkey] = watermark(sample, arrival)
        return true, 'accepted'
    end

    return ctrl
end

function M.new_multi(options)
    assert(type(options) == 'table' and options.enabled == true, 'explicit multi-pilot cockpit playback opt-in required')
    local slot_names = options.slot_names or COCKPIT_SLOTS
    assert(type(slot_names) == 'table' and #slot_names >= 1 and #slot_names <= #COCKPIT_SLOTS, 'invalid cockpit slots')
    assert(type(options.adapters) == 'table', 'per-slot native adapters required')

    local revoked_by_index = {}
    local reacquire_by_index = {}
    local last_by_index_gen = {}
    local controllers = {}
    for _, name in ipairs(slot_names) do
        local adapter = assert(options.adapters[name], 'missing adapter for slot ' .. tostring(name))
        controllers[name] = M.new({
            enabled = true,
            slot = name,
            own_index = options.own_index,
            allow_reacquire_align = options.allow_reacquire_align,
            playback = options.playback,
            trial_first_contact = options.trial_first_contact,
            continuous_playback = options.continuous_playback,
            trial_arrival_compensation = options.trial_arrival_compensation == true,
            trial_velocity_lead = options.trial_velocity_lead == true,
            trial_same_tick_coast = options.trial_same_tick_coast == true,
            wan = options.wan,
            flight_trail_trial = options.flight_trail_trial == true,
            native_velocity = options.native_velocity == true,
            retirements = options.retirements,
            flight_trace = options.flight_trace and options.flight_trace(name) or nil,
            adapter = adapter,
            clock = options.clock,
            game = options.game,
            paused = options.paused,
            record = options.record,
            on_verified_readback = options.on_verified_readback,
            on_track_stop = options.on_track_stop,
            fault = function(reason, uncertain, stage)
                if options.fault then options.fault(reason, uncertain, stage, name) end
            end,
            on_event = options.on_event,
            revoked_by_index = revoked_by_index,
            reacquire_by_index = reacquire_by_index,
            last_by_index_gen = last_by_index_gen,
        })
    end

    local api = {slot_names = slot_names}
    local retirements = options.retirements
    if retirements then
        function api:retired_transit(index)
            local proof = retirements and retirements[index]
            if proof and self:radar_placement_released(index, proof.actor) then return proof end
        end

        function api:consume_transit(index, proof)
            if not proof or self:retired_transit(index) ~= proof then return false end
            retirements[index] = nil
            return true
        end
    end

    local function resolve_slot(slot_name)
        return controllers[slot_name or 'cockpit']
    end

    function api:view(observed, serial, slot_name)
        local c = resolve_slot(slot_name)
        if c then c:view(observed, serial) end
    end

    function api:sample(observed, serial, sample, arrival, slot_name, placement)
        local c = resolve_slot(slot_name)
        if not c then return false, 'unknown_slot' end
        return c:sample(observed, serial, sample, arrival, slot_name, placement)
    end

    function api:end_track(observed, serial, generation, slot_name)
        local c = resolve_slot(slot_name)
        if c then c:end_track(observed, serial, generation) end
    end

    function api:tick(update_started_at)
        for _, name in ipairs(slot_names) do
            controllers[name]:tick(update_started_at)
        end
    end

    function api:probe_step_guard(offset_m, slot_or_index)
        if type(slot_or_index) == 'number' then
            for _, name in ipairs(slot_names) do
                local st = controllers[name]:stats()
                if st.active_index == slot_or_index and st.active then
                    return controllers[name]:probe_step_guard(offset_m)
                end
            end
            return false, 'not_bound'
        end
        local c = resolve_slot(slot_or_index)
        if not c then return false, 'unknown_slot' end
        return c:probe_step_guard(offset_m)
    end

    function api:slot_stats(slot_name)
        local c = resolve_slot(slot_name)
        return c and c:stats() or nil
    end

    function api:stats()
        local total = {
            binds = 0, writes = 0, readbacks = 0, same_tick_coasts = 0, stale_cutoffs = 0, withdrawals = 0,
            reacquisitions = 0, alignments = 0, generation_rejections = 0, refusals_over_50m = 0,
            active_slots = 0, slots = {},
        }
        for _, name in ipairs(slot_names) do
            local st = controllers[name]:stats()
            total.slots[name] = st
            for _, field in ipairs({'binds', 'writes', 'readbacks', 'same_tick_coasts', 'stale_cutoffs', 'withdrawals',
                                    'reacquisitions', 'alignments', 'generation_rejections', 'refusals_over_50m'}) do
                total[field] = total[field] + (st[field] or 0)
            end
            if st.active then total.active_slots = total.active_slots + 1 end
        end
        return total
    end

    function api:close()
        retirements = nil
        for _, name in ipairs(slot_names) do
            controllers[name]:close()
        end
    end

    return api
end

-- Cumulative, fixed-size summary per bound slot. The final bucket
-- contains all intervals above the last finite upper bound.
local cadence_limits_ms = {25, 50, 100, 200, 500, 1000, 2000, 5000}
local function make_apply_cadence()
    local tracks = {}
    local function flush(slot)
        local track = tracks[slot]
        if not track or not track.changed then return end
        local function percentile(fraction)
            if track.intervals == 0 then return 'none' end
            local rank, seen = math.ceil(track.intervals * fraction), 0
            for i, limit in ipairs(cadence_limits_ms) do
                seen = seen + (track.buckets[i] or 0)
                if seen >= rank then return limit end
            end
            return '>5000'
        end
        DebugError(string.format(
            '[X4LAN] AUTH_COMPANY_COCKPIT_APPLY_CADENCE slot=%s index=%d generation=%s serial=%.0f segment=%d'
            .. ' distinct=%d same_source=%d same_source_moved=%d intervals=%d'
            .. ' median_bucket_ms=%s p95_bucket_ms=%s max_ms=%.3f',
            slot, track.index, track.generation, track.serial, track.segment,
            track.distinct, track.same_source, track.same_source_moved, track.intervals,
            tostring(percentile(.50)), tostring(percentile(.95)), track.maximum))
        track.changed = false
    end
    local segments = 0
    local function record(event)
        local now, slot = event.native_read_end, event.slot
        if type(now) ~= 'number' or not (now >= 0 and now < math.huge) then return end
        local seq = event.input_sequence or event.source_sequence
        local track = tracks[slot]
        if not track or track.serial ~= event.serial or track.epoch ~= event.epoch
                or track.index ~= event.index or track.generation ~= event.generation
                or track.sector ~= event.sector_macro then
            flush(slot)
            segments = segments + 1
            tracks[slot] = {serial = event.serial, epoch = event.epoch, index = event.index,
                generation = event.generation, sector = event.sector_macro, segment = segments,
                source_seq = seq, source_at = now, last_at = now, next_log = now + 5,
                distinct = 1, same_source = 0, same_source_moved = 0, actual = event.actual,
                intervals = 0, maximum = 0, buckets = {}, changed = true}
            return
        end
        if now <= track.last_at or seq < track.source_seq then return end
        track.last_at, track.changed = now, true
        if seq == track.source_seq then
            track.same_source = track.same_source + 1
            if dist3(track.actual, event.actual) > .001 then
                track.same_source_moved = track.same_source_moved + 1
            end
        else
            local ms = (now - track.source_at) * 1000
            track.source_seq, track.source_at = seq, now
            track.distinct = track.distinct + 1
            track.intervals = track.intervals + 1
            track.maximum = math.max(track.maximum, ms)
            for i, limit in ipairs(cadence_limits_ms) do
                if ms <= limit then
                    track.buckets[i] = (track.buckets[i] or 0) + 1
                    break
                end
            end
        end
        track.actual = event.actual
        if now >= track.next_log then
            track.next_log = now + 5
            flush(slot)
        end
    end
    local function stop(slot)
        flush(slot)
        tracks[slot] = nil
    end
    return record, stop
end

local function make_x4_record(readers_by_slot, clock)
    local tracks = {}
    local function decimal(value) return ('%.17g'):format(value) end
    local function coordinates(pose)
        return table.concat({decimal(pose.x), decimal(pose.y), decimal(pose.z)}, ',')
    end
    local function append_native_timing(fields, event)
        local read_start, read_end = event.native_read_start, event.native_read_end
        if type(read_start) == 'number' and type(read_end) == 'number'
                and read_start >= 0 and read_end >= read_start and read_end < math.huge then
            -- All three times are on the observer host. The capture time
            -- belongs to the source host and may have a different origin.
            fields[#fields + 1] = 'native_read_start_observer_monotonic_s=' .. decimal(read_start)
            fields[#fields + 1] = 'native_read_end_observer_monotonic_s=' .. decimal(read_end)
            if type(event.source_arrival) == 'number' and event.source_arrival >= 0
                    and event.source_arrival < math.huge then
                fields[#fields + 1] = 'source_arrival_observer_monotonic_s=' .. decimal(event.source_arrival)
            end
        end
    end
    local function record_deviation(track, event)
        track.deviations = (track.deviations or 0) + 1
        local now = clock()
        if track.last_deviation_at and now - track.last_deviation_at < .5 then return end
        track.last_deviation_at = now
        -- Native displacement can break the previous write's proof. Keep
        -- these observations separate from confirmed readbacks and cadence.
        local fields = {
            '[X4LAN] AUTH_COMPANY_COCKPIT_DEVIATION', 'slot=' .. event.slot,
            'index=' .. event.index, 'generation=' .. event.generation, 'serial=' .. event.serial,
            'sequence=' .. event.source_sequence, 'input_sequence=' .. event.input_sequence,
            'input_position=' .. coordinates(event.input_position),
            'input_velocity_mps=' .. coordinates(event.input_velocity),
            'target=' .. coordinates(event.target), 'actual=' .. coordinates(event.actual),
            'setter_distance_m=' .. decimal(dist3(event.target, event.actual)),
            'blend_retained=' .. tostring(event.blend_retained == true),
            'error=' .. decimal(event.error), 'deviations=' .. track.deviations,
        }
        append_native_timing(fields, event)
        DebugError(table.concat(fields, ' '))
    end
    return function(event)
        local slot_name = event.slot
        local track = tracks[slot_name]
        if not track or track.serial ~= event.serial or track.epoch ~= event.epoch
                or track.sector ~= event.sector_macro or track.index ~= event.index
                or track.generation ~= event.generation then
            track = {
                serial = event.serial, epoch = event.epoch, sector = event.sector_macro,
                index = event.index, generation = event.generation,
                origin = event.actual, count = 0, last_logged_at = 0, readbacks_since_log = 0,
            }
            tracks[slot_name] = track
        end
        -- A stationary ship can already match the target, so no write or
        -- readback is due. Record the first native observation separately.
        if event.kind == 'observation' and not track.observed then
            track.observed = true
            local reader = readers_by_slot[slot_name]
            local mode = reader and reader.mode and reader:mode() or slot_name
            local fields = {
                '[X4LAN] AUTH_COMPANY_COCKPIT_OBSERVATION', 'slot=' .. slot_name,
                'mode=' .. tostring(mode), 'serial=' .. event.serial, 'index=' .. event.index,
                'ship=' .. event.code, 'sector=' .. event.sector_macro, 'epoch=' .. event.epoch,
                'generation=' .. event.generation, 'sequence=' .. event.source_sequence,
                'capture_time=' .. decimal(event.capture_time), 'local_time=' .. decimal(event.local_time),
                'actual=' .. coordinates(event.actual), 'target=' .. coordinates(event.target),
            }
            if event.buffer_delay_ms then
                fields[#fields + 1] = 'buffer_ms=' .. event.buffer_delay_ms
                fields[#fields + 1] = 'arrival_limit_ms=' .. (event.arrival_limit_ms or 0)
                if event.velocity_lead_limit_m then
                    fields[#fields + 1] = 'velocity_lead_limit_m=' .. event.velocity_lead_limit_m
                end
            end
            DebugError(table.concat(fields, ' '))
        end
        -- The first observation is pre-write. A later alignment sets a new
        -- origin at its readback so the correction itself adds no displacement.
        local alignment = event.kind == 'alignment_readback'
        if alignment then track.origin = event.actual end
        if event.kind == 'position_deviation' and event.input_position then
            record_deviation(track, event)
        end
        if not alignment and event.kind ~= 'readback' then return true end

        local now = clock()
        if alignment then
            track.readbacks_since_log, track.previous_readback_at, track.max_readback_gap = 0, nil, nil
        else
            track.readbacks_since_log = track.readbacks_since_log + 1
            if track.previous_readback_at then
                track.max_readback_gap = math.max(track.max_readback_gap or 0, now - track.previous_readback_at)
            end
            track.previous_readback_at = now
        end
        if alignment or track.count < 3 or now - track.last_logged_at >= 0.5 then
            track.last_logged_at = now
            track.count = track.count + 1
            local reader = readers_by_slot[slot_name]
            local mode = reader and reader.mode and reader:mode() or slot_name
            local fields = {
                '[X4LAN] AUTH_COMPANY_COCKPIT_READBACK', 'slot=' .. slot_name,
                'kind=' .. event.kind, 'mode=' .. tostring(mode),
                'pose_readbacks_since_log=' .. track.readbacks_since_log,
                'ship=' .. event.code, 'epoch=' .. event.epoch, 'index=' .. event.index,
                'sector=' .. event.sector_macro, 'generation=' .. event.generation,
                'serial=' .. ('%.0f'):format(event.serial),
                'sequence=' .. event.source_sequence, 'source_time=' .. decimal(event.source_time),
                'capture_time=' .. decimal(event.capture_time), 'elapsed=' .. decimal(event.elapsed),
                'target=' .. coordinates(event.target), 'actual=' .. coordinates(event.actual),
                'error=' .. decimal(event.error), 'displacement=' .. decimal(dist3(event.actual, track.origin)),
            }
            append_native_timing(fields, event)
            if event.continuous_playback then
                fields[#fields + 1] = 'playback=continuous'
                fields[#fields + 1] = 'input_sequence=' .. event.input_sequence
                fields[#fields + 1] = 'input_age_at_write_s=' .. decimal(event.input_age)
                fields[#fields + 1] = 'input_velocity_mps=' .. coordinates(event.input_velocity)
                fields[#fields + 1] = 'input_position=' .. coordinates(event.input_position)
                fields[#fields + 1] = 'input_distance_m=' .. decimal(dist3(event.input_position, event.actual))
            end
            if event.applied_velocity then
                fields[#fields + 1] = 'native_velocity_mps=' .. coordinates(event.applied_velocity)
                if event.raw_error then fields[#fields + 1] = 'raw_error=' .. decimal(event.raw_error) end
            end
            if event.actual_attitude and event.target_attitude then
                for _, name in ipairs({'target', 'actual'}) do
                    local angles = event[name .. '_attitude']
                    fields[#fields + 1] = name .. '_attitude=' ..
                        table.concat({decimal(angles.yaw), decimal(angles.pitch), decimal(angles.roll)}, ',')
                end
            end
            if track.max_readback_gap then
                fields[#fields + 1] = 'max_pose_readback_gap_s=' .. decimal(track.max_readback_gap)
            end
            track.readbacks_since_log, track.max_readback_gap = 0, nil
            DebugError(table.concat(fields, ' '))
        end
        return true
    end
end

local function private_crossing(config,clock,game)
    if config.private_cockpit_crossing ~= true then return end
    return assert(assert(X4LAN_COMPANY_COCKPIT_CROSSING).new_x4({
        enabled=true,nonce=config.nonce,clock=clock,game=game,
        trial_5000=config.trial_cockpit_native_velocity_5000 == true,
    }), 'private crossing needs the motion nonce')
end

function M.new_x4(config, pinned, cockpit_reader, guard, clock)
    local ffi = require('ffi')
    ffi.cdef[[double GetCurrentGameTime(void); bool IsGamePaused(void);]]
    local native_velocity = config.cockpit_native_velocity == true
    local velocity = native_velocity and assert(X4LAN_COMPANY_COCKPIT_VELOCITY).new_x4({
        enabled = true, slot = 'cockpit', pinned = pinned, own_index = config.index, clock = clock,
        trial_5000 = config.trial_cockpit_native_velocity_5000 == true,
        trial_cap_positive_slew = config.trial_cockpit_cap_positive_slew == true,
    }) or nil
    local adapter = X4LAN_COMPANY_HULL_PLAYBACK_X4.new_x4({
        enabled = true, pinned = pinned, own_index = config.index, observer = cockpit_reader,
        guard = guard, velocity = velocity, read_clock = clock,
    })
    local on_verified_readback, on_track_stop
    if config.flight_trail_trial == true then
        on_verified_readback, on_track_stop = make_apply_cadence()
    end
    return M.new({
        enabled = true,
        slot = 'cockpit',
        own_index = config.index,
        target_index = config.playback_index,
        wan = {speed_limit = config.trial_cockpit_speed_limit == true},
        flight_trail_trial = config.flight_trail_trial == true,
        allow_reacquire_align = true,
        native_velocity = native_velocity,
        trial_first_contact = config.trial_first_contact == true,
        adapter = adapter,
        clock = clock,
        game = function() return ffi.C.GetCurrentGameTime() end,
        paused = function() return ffi.C.IsGamePaused() end,
        record = make_x4_record({cockpit = cockpit_reader}, clock),
        on_verified_readback = on_verified_readback,
        on_track_stop = on_track_stop,
        fault = function(reason) DebugError('[X4LAN] AUTH_COMPANY_COCKPIT_STOP ' .. tostring(reason)) end,
        on_event = function(kind, detail)
            local parts = {'[X4LAN] AUTH_COMPANY_COCKPIT_EVENT', 'kind=' .. tostring(kind)}
            for k, v in pairs(detail or {}) do parts[#parts + 1] = tostring(k) .. '=' .. tostring(v) end
            DebugError(table.concat(parts, ' '))
        end,
    })
end

function M.new_multi_x4(config, pinned, cockpit_readers, guard, clock, active_revision)
    local ffi = require('ffi')
    ffi.cdef[[double GetCurrentGameTime(void); bool IsGamePaused(void);]]
    local native_velocity = config.cockpit_native_velocity == true
    local crossing = native_velocity and private_crossing(config,clock,function() return tonumber(ffi.C.GetCurrentGameTime()) end) or nil
    assert(not crossing or type(active_revision)=='function','private crossing requires authenticated roster')
    local slot_names, adapters = {}, {}
    local exclusive_claims = {by_actor = {}, by_slot = {}, fenced_actors = {}, fenced_indices = {}}
    local retirements = crossing and config.private_radar_placement == true and {} or nil
    for _, name in ipairs(COCKPIT_SLOTS) do
        local reader = cockpit_readers[name]
        if reader ~= nil then
            slot_names[#slot_names + 1] = name
            local velocity = native_velocity and assert(X4LAN_COMPANY_COCKPIT_VELOCITY).new_x4({
                enabled = true, slot = name, pinned = pinned, own_index = config.index, clock = clock,
                crossing = crossing,
                trial_transit_retirement = crossing ~= nil and config.private_radar_placement == true,
                retirements = retirements,
                trial_5000 = config.trial_cockpit_native_velocity_5000 == true,
                trial_cap_positive_slew = config.trial_cockpit_cap_positive_slew == true,
            }) or nil
            adapters[name] = X4LAN_COMPANY_HULL_PLAYBACK_X4.new_x4({
                enabled = true, pinned = pinned, own_index = config.index, observer = reader,
                guard = guard, velocity = velocity, exclusive_claims = exclusive_claims, read_clock = clock,
                crossing = crossing, active_revision = active_revision,
            })
        end
    end
    local on_verified_readback, on_track_stop
    if config.flight_trail_trial == true then
        on_verified_readback, on_track_stop = make_apply_cadence()
    end
    local flight_trace = crossing and X4LAN_COMPANY_COCKPIT_CROSSING.new_flight_trace(function(...)
        local fields = {...}
        for i, value in ipairs(fields) do fields[i] = tostring(value) end
        DebugError('[X4LAN] AUTH_COCKPIT_CROSSING_FLIGHT ' .. table.concat(fields, '|'))
    end) or nil
    local playback = M.new_multi({
        enabled = true,
        slot_names = slot_names,
        own_index = config.index,
        allow_reacquire_align = true,
        continuous_playback = config.cockpit_continuous_playback == true,
        trial_arrival_compensation = config.trial_arrival_compensation == true,
        trial_velocity_lead = config.trial_velocity_lead == true,
        trial_same_tick_coast = config.trial_same_tick_coast == true,
        wan = {speed_limit = config.trial_cockpit_speed_limit == true},
        flight_trace = flight_trace,
        flight_trail_trial = config.flight_trail_trial == true,
        native_velocity = native_velocity,
        trial_first_contact = config.trial_first_contact == true,
        adapters = adapters,
        retirements = retirements,
        clock = clock,
        game = function() return ffi.C.GetCurrentGameTime() end,
        paused = function() return ffi.C.IsGamePaused() end,
        record = make_x4_record(cockpit_readers, clock),
        on_verified_readback = on_verified_readback,
        on_track_stop = on_track_stop,
        fault = function(reason, _, _, slot_name)
            DebugError('[X4LAN] AUTH_COMPANY_COCKPIT_STOP slot=' .. tostring(slot_name or 'cockpit') .. ' ' .. tostring(reason))
        end,
        on_event = function(kind, detail)
            local parts = {'[X4LAN] AUTH_COMPANY_COCKPIT_EVENT', 'kind=' .. tostring(kind)}
            for k, v in pairs(detail or {}) do parts[#parts + 1] = tostring(k) .. '=' .. tostring(v) end
            DebugError(table.concat(parts, ' '))
        end,
    })
    if native_velocity then
        function playback:radar_placement_released(index, actor)
            return X4LAN_COMPANY_HULL_PLAYBACK_X4.radar_placement_released(exclusive_claims, index, actor)
        end
    end
    return playback
end

X4LAN_COMPANY_COCKPIT_PLAYBACK = M
return M
