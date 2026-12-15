-- Opt-in native sector-space adapter for one locally observed Company hull.
local M = {}
local LIMIT = 10000000
local MAX_STEP, VELOCITY_STEP_LIMIT = 50, 250
local COCKPIT_SLOTS = {cockpit = true, cockpit2 = true, cockpit3 = true}

local function finite(value)
    return type(value) == 'number' and value == value and math.abs(value) < math.huge
end

local CROSSING_REQUEST_STEP = 2
local CROSSING_RESTORE_DEADLINE, CROSSING_CLOCK_ROUNDING = .20, .005
local CROSSING_RESTORE_VELOCITY_TOLERANCE, CROSSING_RESTORE_POSITION_TOLERANCE = 15, 5

local function position(value)
    return type(value) == 'table' and finite(value.x) and math.abs(value.x) <= LIMIT
        and finite(value.y) and math.abs(value.y) <= LIMIT
        and finite(value.z) and math.abs(value.z) <= LIMIT
end

local function index_in(value, count)
    return type(value) == 'number' and value >= 1 and value <= count and value % 1 == 0
end

local function token(value)
    return type(value) == 'string' and #value == 32 and value:match('^[0-9a-f]+$') ~= nil
end

local function same_ship_and_sector(current, original)
    return current and current.actor == original.actor and current.sector == original.sector
end

local function default_zone_text(zone)
    if type(zone) == 'string' and zone ~= '' then return zone end
    if type(zone) == 'number' and finite(zone) and zone >= 0 and zone % 1 == 0 then
        return ('0x%x'):format(zone)
    end
    return nil
end

local function same_actor_text(left, right)
    return left:lower():gsub('^0x0*', '') == right:lower():gsub('^0x0*', '')
end

function M.radar_placement_released(claims, index, actor)
    if claims.fenced_indices[index] then return false end
    for actor_text, claim in pairs(claims.by_actor) do
        if claim.index == index or (actor and same_actor_text(actor_text, actor)) then return false end
    end
    if actor then
        for actor_text in pairs(claims.fenced_actors) do
            if same_actor_text(actor_text, actor) then return false end
        end
    end
    return true
end

function M.new(options, engine)
    assert(type(options) == 'table' and options.enabled == true, 'explicit hull playback opt-in required')
    local pinned, own_index, observer = options.pinned, options.own_index, options.observer
    assert(type(pinned) == 'table' and token(pinned.epoch) and index_in(pinned.issued_count, 200000)
        and index_in(own_index, pinned.issued_count), 'verified local register required')
    assert(type(observer) == 'table' and type(observer.matches) == 'function'
        and type(options.guard) == 'function', 'verified local cockpit observer and guard required')
    local epoch, count = pinned.epoch, pinned.issued_count
    local velocity = options.velocity
    local crossing = options.crossing
    local active_revision = options.active_revision
    assert(not crossing or type(active_revision)=='function','private crossing requires authenticated roster')
    local zone_text = type(engine.zone_text) == 'function' and engine.zone_text or default_zone_text
    local claims = options.exclusive_claims
    local enforce_claims = velocity ~= nil or type(claims) == 'table'
    if enforce_claims then
        if type(claims) ~= 'table' then
            claims = {by_actor = {}, by_slot = {}, fenced_actors = {}, fenced_indices = {}}
        else
            claims.by_actor = claims.by_actor or {}
            claims.by_slot = claims.by_slot or {}
            claims.fenced_actors = claims.fenced_actors or {}
            claims.fenced_indices = claims.fenced_indices or {}
        end
    end
    local adapter = {}
    local diagnosed, diagnostics_remaining = {}, 32

    function adapter:tick()
        if velocity and velocity.tick then
            return velocity:tick()
        end
        return true
    end

    function adapter:cleanup_uncertain()
        if velocity and velocity.cleanup_uncertain then
            return velocity:cleanup_uncertain()
        end
        return false, nil
    end

    function adapter:bind(binding)
        if type(binding) ~= 'table' or not COCKPIT_SLOTS[binding.slot] or binding.epoch ~= epoch
                or not index_in(binding.index, count) or binding.index == own_index
                or type(binding.actor) ~= 'string' or type(binding.sector_macro) ~= 'string'
                or type(binding.code) ~= 'string' then return nil end
        if velocity and velocity.tick then pcall(velocity.tick, velocity) end
        local index, actor_text, frame, code, slot = binding.index, binding.actor, binding.sector_macro, binding.code, binding.slot
        local captain = binding.idle_captain
        local captain_ref
        local roster_revision
        if captain ~= nil then
            -- The menu trial never gives orders to the captain or crosses
            -- sectors. Native velocity is a separate, explicit opt-in.
            if crossing or type(active_revision) ~= 'function'
                    or type(observer.matches_idle_captain) ~= 'function' then return nil end
            if velocity then
                captain_ref = engine.native_text and engine.native_text(captain)
                if not captain_ref then return nil end
            end
            roster_revision = active_revision(index)
            if type(roster_revision) ~= 'number' or not (roster_revision > 0) then return nil end
        end
        if enforce_claims then
            local existing_actor = claims.by_actor[actor_text]
            if existing_actor and existing_actor.tick then pcall(existing_actor.tick) end
            local existing_slot = claims.by_slot[slot]
            if existing_slot and existing_slot ~= existing_actor and existing_slot.tick then
                pcall(existing_slot.tick)
            end
        end
        if velocity and velocity.cleanup_uncertain and velocity:cleanup_uncertain() then
            return nil, 'velocity_cleanup_uncertain'
        end
        if enforce_claims and claims.fenced_actors[actor_text] ~= nil then
            return nil, 'actor_fenced'
        end
        if velocity and velocity.has_pending_stop and velocity:has_pending_stop() then
            return nil, 'stop_pending'
        end
        if enforce_claims then
            local actor_claim = claims.by_actor[actor_text]
            local slot_claim = claims.by_slot[slot]
            if actor_claim ~= nil or slot_claim ~= nil then
                if (actor_claim and actor_claim.pending_stop) or (slot_claim and slot_claim.pending_stop) then
                    return nil, 'stop_pending'
                end
                return nil, 'claim_active'
            end
        end

        local function inspect()
            if options.guard() ~= true then return nil, nil, 'native_guard' end
            if not observer:matches(epoch, frame, index, actor_text, code) then
                return nil, nil, 'observer_mismatch'
            end
            if captain ~= nil and (active_revision(index) ~= roster_revision
                    or not observer:matches_idle_captain(index, captain)) then
                return nil, nil, 'captain_unavailable'
            end
            local cockpit = engine.cockpit()
            if not cockpit then return nil, nil, 'cockpit_unavailable' end
            local target = engine.target(actor_text, captain)
            if not target then return nil, nil, 'target_unavailable' end
            if target.actor == cockpit.actor or target.sector ~= cockpit.sector
                    or target.sector_macro ~= frame or target.code ~= code then
                return nil, nil, 'target_identity', target.zone
            end
            return cockpit, target
        end

        local ok, original_cockpit, original_target = pcall(inspect)
        if not ok or not original_cockpit then return nil end
        local claim = enforce_claims and {
            slot = slot, actor = actor_text, index = index, generation = binding.generation,
            pending_stop = false,
            tick = velocity and velocity.tick and function() return velocity:tick() end or nil,
        } or nil
        if enforce_claims then
            claims.by_actor[actor_text] = claim
            claims.by_slot[slot] = claim
        end
        local closed, has_verified_motion = false, false
        local has_verified_view = false
        local confirmed_cockpit_zone = original_cockpit.zone
        local confirmed_zone = original_target.zone
        local session_cleanup_uncertain, session_cleanup_reason = false, nil
        local stop_watcher_attached = false
        local fallback_stop
        local pending_crossing, crossing_live, crossing_sealed, held_motion
        local session = {}

        local diagnosis_key = crossing and type(binding.generation) == 'string'
            and (slot .. ':' .. index .. ':' .. binding.generation)
        local last_parent = crossing and original_target.zone
        local last_pose, last_read_start, last_read_end, last_ack
        local write_diagnostic

        local function first_refusal(reason, detail)
            if not diagnosis_key or diagnosed[diagnosis_key] or diagnostics_remaining == 0
                    or type(options.crossing_note) ~= 'function' then return end
            diagnosed[diagnosis_key] = true
            diagnostics_remaining = diagnostics_remaining - 1
            pcall(function()
                local function metric(value)
                    return finite(value) and ('%.6f'):format(value) or '-'
                end
                local function vector(value)
                    return position(value) and table.concat({metric(value.x), metric(value.y), metric(value.z)}, ',') or '-'
                end
                local function hex_id(value)
                    return type(value) == 'string' and #value <= 20 and value:match('^0[xX]%x+$') and value or '-'
                end
                local function zone(value)
                    return value ~= nil and hex_id(zone_text(value)) or '-'
                end
                local context = detail or write_diagnostic or {}
                local revision, active = active_revision(index)
                local seen, mode, range, deadline
                if observer.cached_identity then seen, mode, range, deadline = observer:cached_identity() end
                local ack = context.ack or last_ack
                options.crossing_note('first_refusal', index, hex_id(actor_text),
                    'reason=' .. reason, 'observed_parent=' .. zone(context.parent or last_parent),
                    'confirmed_parent=' .. zone(confirmed_zone), 'destination=' .. zone(context.destination),
                    'short_destination=' .. zone(context.short_destination),
                    'requested=' .. vector(context.requested), 'measured=' .. vector(context.measured or last_pose),
                    'short_step=' .. vector(context.short_step), 'source_velocity=' .. vector(context.rate),
                    'source_velocity_sequence=' .. metric(context.rate and context.rate.source_sequence),
                    'active_revision=' .. metric(revision), 'active_roster=' .. tostring(active == true),
                    'observer_index=' .. metric(seen and seen.index),
                    'observer_actor=' .. hex_id(seen and seen.actor),
                    'observer_code_match=' .. tostring(seen ~= nil and seen.code == code),
                    'observer_frame_match=' .. tostring(seen ~= nil and seen.sector_macro == frame),
                    'observer_mode=' .. ((mode == 'hud' or mode == 'radar' or mode == 'hudmap') and mode or '-'),
                    'radar_m=' .. metric(range), 'observer_deadline=' .. metric(deadline),
                    'read_start=' .. metric(last_read_start), 'read_end=' .. metric(last_read_end),
                    'ack_request=' .. metric(ack and ack.request), 'ack_game=' .. metric(ack and ack.game_time),
                    'ack_velocity=' .. vector(ack),
                    'admission_elapsed=' .. metric(context.admission and context.admission.elapsed),
                    'admission_game_step=' .. metric(context.admission and context.admission.game_step))
            end)
        end

        local function release_claim()
            if not enforce_claims then return end
            if claims.by_actor[actor_text] == claim then claims.by_actor[actor_text] = nil end
            if claims.by_slot[slot] == claim then claims.by_slot[slot] = nil end
        end

        local function fence_actor(reason)
            if not enforce_claims then return end
            if claims.fenced_actors[actor_text] == nil then
                claims.fenced_actors[actor_text] = reason or 'velocity_cleanup_uncertain'
            end
            claims.fenced_indices[index] = true
            release_claim()
        end

        local function hold_claim_until_stop_settled()
            if not enforce_claims then return end
            claim.pending_stop = true
            if stop_watcher_attached then return end
            stop_watcher_attached = true
            if velocity and velocity.on_pending_stops_settled then
                velocity:on_pending_stops_settled(function(confirmed, err)
                    if confirmed then
                        release_claim()
                    else
                        session_cleanup_uncertain = true
                        session_cleanup_reason = session_cleanup_reason or err or 'velocity_stop_unproved'
                        fence_actor(session_cleanup_reason)
                    end
                end)
            else
                fence_actor('velocity_stop_unwatchable')
            end
        end

        local function is_pilot()
            return observer.is_active_pilot and observer:is_active_pilot(index) == true
        end

        local function owns_exclusive_binding()
            if not enforce_claims then return true end
            return claims.by_actor[actor_text] == claim and claims.by_slot[slot] == claim
        end

        local function mark_closed()
            closed = true
            if not velocity then release_claim() end
        end

        local function eligible()
            if closed then return false end
            if not owns_exclusive_binding() then
                first_refusal('exclusive_binding_lost')
                mark_closed()
                return false
            end
            local checked, cockpit, target, reason, parent = pcall(inspect)
            if crossing then
                last_parent = target and target.zone or parent or last_parent
            end
            local refusal
            if not checked then
                refusal = 'native_identity_inspection_exception'
            elseif not cockpit then
                refusal = reason or 'native_identity_unavailable'
            elseif not same_ship_and_sector(cockpit, original_cockpit) then
                refusal = 'cockpit_identity_changed'
            elseif not same_ship_and_sector(target, original_target) then
                refusal = 'target_identity_changed'
            elseif cockpit.zone ~= original_cockpit.zone and not (has_verified_view and is_pilot()) then
                refusal = 'cockpit_parent_changed'
            elseif target.zone ~= confirmed_zone then
                refusal = 'target_parent_changed'
            elseif fallback_stop and not is_pilot() then
                refusal = 'pilot_lost_during_stop'
            end
            if refusal then
                first_refusal(refusal)
                mark_closed()
                return false
            end
            if has_verified_view and is_pilot() then
                confirmed_cockpit_zone = cockpit.zone
            end
            return target
        end

        function session:guard()
            if pending_crossing then return crossing_live(pending_crossing) ~= nil end
            return eligible() and true or false
        end

        function session:tracks_active_pilot()
            return is_pilot() and self:guard()
        end

        function session:read(timed)
            if pending_crossing then return nil end
            local before = eligible()
            if not before then return nil end
            local actual, read_start, read_end
            if crossing then
                local read_ok
                read_ok, actual, read_start, read_end = pcall(engine.read, original_target.actor, timed)
                if not read_ok then
                    first_refusal('native_position_read_exception')
                    error(actual, 0)
                end
                last_read_start, last_read_end = read_start, read_end
                if position(actual) then last_pose = actual end
                if not position(actual) then first_refusal('native_position_invalid') end
            else
                actual, read_start, read_end = engine.read(original_target.actor, timed)
            end
            local after = eligible()
            if not position(actual) or not after then return nil end
            return actual, read_start, read_end
        end

        -- The observer may cross a zone while its target needs no write.
        -- This baseline never authorizes moving the target to a new parent
        -- or skipping the initial native velocity check.
        function session:confirm_stationary_view()
            if not closed and not pending_crossing then has_verified_view = true end
        end

        function session:confirm_motion()
            if pending_crossing then return false end
            has_verified_motion, has_verified_view = true, true
            return true
        end

        -- Vacant seats require an observed anchor write. For a retained
        -- captain, STOP may outlive radar visibility. Only read the pose in
        -- that case. MD independently verifies the same idle NPC and lease.
        local function anchor_live_pose()
            if options.guard() ~= true then return false, 'anchor_guard_failed' end
            if not owns_exclusive_binding() then return false, 'anchor_exclusive_binding_lost' end
            if not captain and not observer:matches(epoch, frame, index, actor_text, code) then
                return false, 'anchor_observer_mismatch'
            end
            local ok_c, c = pcall(engine.cockpit)
            local ok_t, t = pcall(engine.target, actor_text, captain)
            if not (ok_c and c and ok_t and t) then
                return false, 'anchor_cockpit_or_target_unavailable'
            end
            if not same_ship_and_sector(c, original_cockpit) then
                return false, 'anchor_cockpit_changed'
            end
            if c.zone ~= original_cockpit.zone and c.zone ~= confirmed_cockpit_zone
                    and not (has_verified_motion and is_pilot()) then
                return false, 'anchor_cockpit_zone_changed'
            end
            if not same_ship_and_sector(t, original_target) or t.actor == c.actor or t.sector ~= c.sector then
                return false, 'anchor_target_changed'
            end
            if t.sector_macro ~= frame or t.code ~= code then
                return false, 'anchor_target_identity_changed'
            end
            if t.zone ~= confirmed_zone then
                return false, 'anchor_target_zone_changed'
            end
            local target_zone_text = zone_text(t.zone)
            if not target_zone_text then
                return false, 'anchor_zone_unresolvable'
            end
            local ok_r, live = pcall(engine.read, original_target.actor)
            if not (ok_r and position(live) and finite(live.yaw) and finite(live.pitch) and finite(live.roll)) then
                return false, 'anchor_read_failed'
            end
            local ok_z, dest_zone = pcall(engine.destination_zone, original_target.sector, live)
            if not ok_z or dest_zone ~= t.zone then
                return false, 'anchor_destination_zone_mismatch'
            end
            if options.guard() ~= true or not owns_exclusive_binding()
                    or (not captain and not observer:matches(epoch, frame, index, actor_text, code)) then
                return false, 'anchor_binding_lost_before_write'
            end
            local ok_current, current = pcall(engine.target, actor_text, captain)
            if not ok_current or not same_ship_and_sector(current, original_target) or current.zone ~= t.zone
                    or current.sector_macro ~= frame or current.code ~= code then
                return false, 'anchor_target_changed_before_write'
            end
            if not captain then
                local ok_w, dispatched = pcall(engine.write, original_target.actor, original_target.sector, live)
                if not ok_w or dispatched ~= true then
                    return false, 'anchor_write_failed'
                end
            end
            return {
                x = live.x, y = live.y, z = live.z,
                yaw = live.yaw, pitch = live.pitch, roll = live.roll,
                zone = target_zone_text, actor = actor_text, sector_macro = frame,
            }
        end

        function session:acknowledged_velocity()
            if not velocity or closed then return nil end
            if velocity.tick then pcall(velocity.tick, velocity) end
            if velocity.cleanup_uncertain and velocity:cleanup_uncertain() then return nil end
            if not self:guard() then return nil end
            local expected_zone = zone_text(confirmed_zone)
            if not expected_zone then return nil end
            local acknowledged = velocity:acknowledged_velocity(binding, expected_zone)
            if crossing and acknowledged then last_ack = acknowledged end
            return acknowledged
        end

        function session:cleanup_uncertain()
            if velocity and velocity.cleanup_uncertain then
                local v_unc, v_reason = velocity:cleanup_uncertain()
                if v_unc then
                    session_cleanup_uncertain = true
                    session_cleanup_reason = session_cleanup_reason or v_reason
                    fence_actor(session_cleanup_reason)
                end
            end
            return session_cleanup_uncertain, session_cleanup_reason
        end

        -- Called only after the normal guard, native read, and track deadline check.
        function session:defer_render()
            if fallback_stop == 'confirmed' then fallback_stop = nil end
            return fallback_stop == 'pending'
        end

        local function resolves_in_current_zone(target)
            -- The native setter can misinterpret coordinates when changing zones.
            local ok, destination = pcall(engine.destination_zone, original_target.sector, target)
            return ok and destination ~= nil and destination == confirmed_zone
        end

        local function crossing_note(event, ...)
            if options.crossing_note then pcall(options.crossing_note, event, index, actor_text, ...) end
        end

        local function crossing_fault(reason)
            if pending_crossing then crossing:cancel(pending_crossing.handle) end
            pending_crossing = nil
            crossing_sealed = true
            crossing_note('fenced', reason)
            closed = true
            session_cleanup_uncertain = true
            session_cleanup_reason = reason
            fence_actor(reason)
            return false, reason
        end

        crossing_live = function(state)
            if closed or not owns_exclusive_binding() then return nil, 'crossing_live_claim_lost' end
            if not is_pilot() or active_revision(index) ~= state.revision then return nil, 'crossing_live_roster_lost' end
            local cockpit, target, reason = inspect()
            if not cockpit then return nil, reason end
            if not same_ship_and_sector(cockpit, original_cockpit) or not same_ship_and_sector(target, original_target)
                    or cockpit.zone ~= state.cockpit_zone then return nil, 'crossing_live_identity' end
            local measured_zone = target.zone
            local measured_position = engine.read(target.actor)
            local cockpit_after_read, target_after_read, after_reason = inspect()
            local radar_range = observer.current_radar_range and observer:current_radar_range(index)
            if write_diagnostic then
                write_diagnostic.parent = measured_zone
                write_diagnostic.measured = measured_position
            end
            if not cockpit_after_read then return nil, after_reason end
            if not same_ship_and_sector(cockpit_after_read, cockpit) or cockpit_after_read.zone ~= cockpit.zone
                    or not same_ship_and_sector(target_after_read, target) or target_after_read.zone ~= measured_zone then
                return nil, 'crossing_live_identity_changed_during_read'
            end
            if not position(measured_position) then return nil, 'crossing_live_position_invalid' end
            if not finite(radar_range) or radar_range <= 0
                    or not engine.within_radar(cockpit.actor, measured_position, state.requested_position, radar_range) then
                return nil, 'crossing_live_radar_range'
            end
            if not is_pilot() then return nil, 'crossing_live_pilot_lost' end
            return {pose = measured_position, zone = zone_text(measured_zone)}
        end

        local function begin_crossing(measured_position, destination, input_velocity)
            if not crossing or not velocity or not velocity.restore_crossing or not engine.game or not engine.native_text
                    or not has_verified_motion or not is_pilot() or not position(input_velocity) then
                return false, 'crossing_admission_guard'
            end
            local input_speed = math.sqrt(input_velocity.x * input_velocity.x + input_velocity.y * input_velocity.y + input_velocity.z * input_velocity.z)
            if not crossing.accepts_rate(input_velocity) then return false, 'crossing_source_speed' end
            -- Use a short step along the current input direction only if the
            -- stock zone query resolves it to the desired destination.
            local requested_position = {
                x = measured_position.x + CROSSING_REQUEST_STEP * input_velocity.x / input_speed,
                y = measured_position.y + CROSSING_REQUEST_STEP * input_velocity.y / input_speed,
                z = measured_position.z + CROSSING_REQUEST_STEP * input_velocity.z / input_speed,
            }
            local short_zone = engine.destination_zone(original_target.sector, requested_position)
            if write_diagnostic then
                write_diagnostic.short_step, write_diagnostic.short_destination = requested_position, short_zone
            end
            if short_zone ~= destination then return false, 'crossing_short_step_zone' end
            local source_zone, destination_zone = zone_text(confirmed_zone), zone_text(destination)
            local sector = engine.native_text(original_target.sector)
            local acknowledged = source_zone and velocity:acknowledged_velocity(binding, source_zone)
            if write_diagnostic then write_diagnostic.ack = acknowledged end
            if not (source_zone and destination_zone and sector) then return false, 'crossing_native_identity' end
            if not acknowledged then return false, 'crossing_source_ack_missing' end
            if not crossing.accepts_rate(acknowledged) then return false, 'crossing_ack_speed' end
            local revision = active_revision(index)
            if revision == nil then return false, 'crossing_roster_revision_missing' end
            local state = {
                source_zone = source_zone,
                destination_zone = destination_zone,
                destination = destination,
                cockpit_zone = confirmed_cockpit_zone,
                requested_position = requested_position,
                revision = revision,
            }
            local handle, _, admission_reason, admission_timing = crossing:begin({
                epoch = epoch, generation = binding.generation, own = own_index, index = index,
                actor = actor_text, code = code, sector = sector, frame = frame,
                from_zone = source_zone, to_zone = destination_zone,
                x = requested_position.x, y = requested_position.y, z = requested_position.z,
            }, function() return crossing_live(state) end, input_velocity, acknowledged)
            if not handle then
                if write_diagnostic then write_diagnostic.admission = admission_timing end
                return false, admission_reason or 'crossing_receipt_admission'
            end
            write_diagnostic = nil
            state.handle = handle
            pending_crossing = state
            return true
        end

        function session:take_held_motion()
            local offset = held_motion
            held_motion = nil
            return offset
        end

        function session:poll_crossing(fresh)
            local state = pending_crossing
            if not state then return true end
            if not fresh then return crossing_fault('crossing_source_stale') end
            if not state.restore_request then
                local polled, verified, rate_or_reason, proof = pcall(crossing.poll, crossing, state.handle)
                if not polled then return crossing_fault('crossing_poll_failed') end
                if verified == nil then return crossing_fault(rate_or_reason) end
                if not verified then return nil end
                -- Keep the old zone guard while the destination velocity
                -- receipt is unresolved. The native SET never anchors or warps.
                local checked, live = pcall(crossing_live, state)
                if not checked or not live or live.zone ~= state.destination_zone then
                    return crossing_fault('crossing_restore_binding_lost')
                end
                if proof.held_motion and velocity.retain_crossing and engine.game() == proof.game then
                    local ok, previous, retained, age = pcall(velocity.retain_crossing, velocity,
                        binding, state.handle, CROSSING_RESTORE_VELOCITY_TOLERANCE)
                    if not ok then return crossing_fault('crossing_retention_failed') end
                    if previous then
                        if not crossing:confirm_restoration(state.handle) then
                            return crossing_fault('crossing_restore_ticket_mismatch')
                        end
                        pending_crossing = nil
                        confirmed_zone = state.destination
                        held_motion = proof.held_motion
                        crossing_note('retained', previous, state.destination_zone,
                            retained.x, retained.y, retained.z, age, proof.position_error)
                        return nil
                    end
                end
                local restore_velocity = rate_or_reason
                state.reference = proof
                state.restore_velocity = restore_velocity
                state.restore_game = proof.game
                state.restore_wall = options.read_clock()
                local issued, request = pcall(velocity.restore_crossing, velocity, binding, restore_velocity,
                    state.source_zone, state.destination_zone, state.handle.args.request)
                if not issued or not request then return crossing_fault('crossing_restore_dispatch_failed') end
                state.restore_request = request
                crossing_note('restore_issued', request, state.destination_zone,
                    restore_velocity.x, restore_velocity.y, restore_velocity.z, state.restore_game)
                return nil
            end
            local checked, live = pcall(crossing_live, state)
            local now = options.read_clock()
            local game_time = engine.game()
            if not checked or not live or live.zone ~= state.destination_zone or not finite(now) or not finite(game_time)
                    or now - state.restore_wall >= CROSSING_RESTORE_DEADLINE or game_time < state.restore_game then
                return crossing_fault('crossing_restore_unconfirmed')
            end
            local acknowledged = velocity:acknowledged_velocity(binding, state.destination_zone)
            if not acknowledged or acknowledged.request ~= state.restore_request then return nil end
            local restore_velocity = state.restore_velocity
            local dx = acknowledged.x - restore_velocity.x
            local dy = acknowledged.y - restore_velocity.y
            local dz = acknowledged.z - restore_velocity.z
            local velocity_error_squared = dx * dx + dy * dy + dz * dz
            local receipt_in_window = acknowledged.game_time >= state.restore_game - CROSSING_CLOCK_ROUNDING
                and acknowledged.game_time <= game_time + CROSSING_CLOCK_ROUNDING
            local velocity_matches = velocity_error_squared <= CROSSING_RESTORE_VELOCITY_TOLERANCE^2
            if receipt_in_window and not velocity_matches and crossing.matches_travel_decay then
                velocity_matches = crossing:matches_travel_decay(state.handle, acknowledged)
            end
            if not receipt_in_window or not velocity_matches then
                crossing_note('restore_rejected', state.restore_request, state.destination_zone,
                    acknowledged.x, acknowledged.y, acknowledged.z, math.sqrt(velocity_error_squared),
                    state.restore_game, acknowledged.game_time, game_time, receipt_in_window)
                return crossing_fault('crossing_restore_velocity_mismatch')
            end
            local elapsed = math.max(0, game_time - state.restore_game)
            local reference_position = state.reference.pose
            local reference_velocity = state.reference.velocity
            local measured_position = live.pose
            local position_error = math.sqrt(
                (reference_position.x + reference_velocity.x * elapsed - measured_position.x)^2
                + (reference_position.y + reference_velocity.y * elapsed - measured_position.y)^2
                + (reference_position.z + reference_velocity.z * elapsed - measured_position.z)^2)
            if position_error > CROSSING_RESTORE_POSITION_TOLERANCE then
                return crossing_fault('crossing_restore_position_mismatch')
            end
            if not crossing:confirm_restoration(state.handle) then
                return crossing_fault('crossing_restore_ticket_mismatch')
            end
            pending_crossing = nil
            confirmed_zone = state.destination
            held_motion = state.reference.held_motion
            crossing_note('restored', state.restore_request, state.destination_zone,
                acknowledged.x, acknowledged.y, acknowledged.z, acknowledged.game_time, position_error)
            return nil
        end

        function session:write(target, before, recheck, attitude, continuous, linear_velocity, _startup_step, correction_cap, fresh)
            if pending_crossing then return false, nil, 'pending_external' end
            if velocity and velocity.tick then pcall(velocity.tick, velocity) end
            if velocity and velocity.cleanup_uncertain then
                local v_unc, v_reason = velocity:cleanup_uncertain()
                if v_unc then
                    session_cleanup_uncertain = true
                    session_cleanup_reason = session_cleanup_reason or v_reason
                    fence_actor(session_cleanup_reason)
                    closed = true
                    return false
                end
            end
            if velocity and velocity.has_pending_stop and velocity:has_pending_stop() then
                return false, nil, 'not_dispatched'
            end
            if not position(target) or not position(before) then return false, nil, 'not_dispatched' end
            if diagnosis_key and not diagnosed[diagnosis_key] then
                write_diagnostic = {requested = target, rate = linear_velocity}
            end
            local actual = self:read()
            if not actual or not finite(actual.yaw) or not finite(actual.pitch) or not finite(actual.roll) then
                if actual then first_refusal('native_attitude_invalid') end
                return false, nil, 'not_dispatched'
            end
            if write_diagnostic then write_diagnostic.measured = actual end
            local dx, dy, dz = target.x - actual.x, target.y - actual.y, target.z - actual.z
            if recheck ~= nil and type(recheck) ~= 'function' then return false, nil, 'not_dispatched' end
            local maximum = recheck and VELOCITY_STEP_LIMIT or MAX_STEP
            if recheck and correction_cap == 5000 then maximum = correction_cap end
            if continuous and (not recheck or not self:tracks_active_pilot()) then
                first_refusal(not recheck and 'continuous_recheck_missing' or 'continuous_pilot_or_binding_lost')
                return false, nil, 'not_dispatched'
            end
            if not continuous and dx * dx + dy * dy + dz * dz > maximum * maximum then
                return false, recheck and actual or nil, 'not_dispatched'
            end
            -- At a boundary X4 can still name the previous parent for
            -- coordinates in the next zone. A new velocity track would
            -- have no valid stop anchor there, even if its target is safe.
            if velocity and linear_velocity and not has_verified_motion
                    and not resolves_in_current_zone(actual) then
                first_refusal('initial_pose_zone_mismatch')
                return false, nil, 'not_dispatched'
            end
            local destination
            if crossing then
                destination = engine.destination_zone(original_target.sector, target)
                if write_diagnostic then write_diagnostic.destination = destination end
                if not destination then
                    first_refusal('destination_zone_unavailable')
                    return false, nil, 'not_dispatched'
                end
            elseif not resolves_in_current_zone(target) then
                return false, nil, 'not_dispatched'
            end
            -- The native read can differ from the playback observation. Check the
            -- actual displacement and prediction deadline again before dispatch.
            if recheck and recheck(actual) ~= true then
                if destination and destination ~= confirmed_zone then first_refusal('crossing_pre_dispatch_recheck') end
                return false, nil, 'not_dispatched'
            end
            local rotation = actual
            if attitude ~= nil then
                rotation = X4LAN_MOTION_BUFFER.copy_attitude(attitude)
                if not rotation then return false, nil, 'not_dispatched' end
            end
            if not eligible() then return false, nil, 'not_dispatched' end
            if destination and destination ~= confirmed_zone then
                local status, reason
                if continuous and not _startup_step and fresh then
                    status, reason = begin_crossing(actual, destination, linear_velocity)
                else
                    reason = not continuous and 'crossing_requires_continuous'
                        or (_startup_step and 'crossing_startup_step' or 'crossing_source_stale')
                end
                if status then return false, nil, 'pending_external' end
                first_refusal(reason)
                return false, nil, 'not_dispatched'
            end
            write_diagnostic = nil
            local ok, dispatched = pcall(engine.write, original_target.actor, original_target.sector, {
                x = target.x, y = target.y, z = target.z,
                yaw = rotation.yaw, pitch = rotation.pitch, roll = rotation.roll,
            })
            if not ok or dispatched ~= true then
                mark_closed()  -- The native call may have had a partial effect.
                return false
            end
            if not self:guard() then
                if velocity then
                    local ok_s, stopped, s_reason = pcall(velocity.stop, velocity, anchor_live_pose, 'post_write_guard')
                    if ok_s and stopped == true and s_reason == 'transit_retirement_dispatched' then
                        -- The position write can itself trigger highway entry.
                        -- The guard closed this track. Its exclusive claim stays
                        -- held until MD proves transit or fences the actor.
                        return false, nil, 'pending_external'
                    end
                    if not ok_s or stopped ~= true then
                        session_cleanup_uncertain = true
                        session_cleanup_reason = session_cleanup_reason or (type(s_reason) == 'string' and s_reason or 'post_write_stop_failed')
                        fence_actor(session_cleanup_reason)
                    end
                end
                return false
            end
            if velocity and linear_velocity then
                local expected_zone = zone_text(confirmed_zone)
                if not expected_zone then
                    local ok_s, stopped, s_reason = pcall(velocity.stop, velocity, anchor_live_pose, 'zone_unresolvable')
                    if not ok_s or stopped ~= true then
                        session_cleanup_uncertain = true
                        session_cleanup_reason = session_cleanup_reason or (type(s_reason) == 'string' and s_reason or 'zone_stop_failed')
                        fence_actor(session_cleanup_reason)
                        closed = true
                        return false
                    end
                    return true
                end
                local vok, applied, vel_reason = pcall(
                    velocity.apply, velocity, binding, linear_velocity, anchor_live_pose, expected_zone, captain_ref)
                if not vok or applied ~= true then
                    if not (velocity.cleanup_uncertain and velocity:cleanup_uncertain()) then
                        pcall(velocity.stop, velocity, anchor_live_pose, 'apply_failed')
                    end
                    if velocity.cleanup_uncertain and velocity:cleanup_uncertain() then
                        local _, v_reason = velocity:cleanup_uncertain()
                        session_cleanup_uncertain = true
                        session_cleanup_reason = session_cleanup_reason or v_reason or (type(vel_reason) == 'string' and vel_reason)
                        fence_actor(session_cleanup_reason)
                    end
                    closed = true
                    return false
                end
                if continuous and vel_reason == 'speed_unsupported_stopping'
                        and velocity.on_pending_stops_settled then
                    -- Pending STOP belongs to this session. Keep the binding and only
                    -- resume after its receipt has passed the native velocity checks.
                    fallback_stop = 'pending'
                    velocity:on_pending_stops_settled(function(confirmed)
                        if confirmed then fallback_stop = 'confirmed' end
                    end)
                end
            end
            return true
        end

        function session:in_radar(actual, target)
            if not position(actual) or not position(target) or not is_pilot() or not eligible() then return false end
            local range = observer.current_radar_range and observer:current_radar_range(index)
            return finite(range) and range > 0
                and engine.within_radar(original_cockpit.actor, actual, target, range)
        end

        function session:can_coast(actual, target, request, rate)
            if not velocity or not velocity.can_coast or pending_crossing or fallback_stop then return false end
            local zone = zone_text(confirmed_zone)
            return zone ~= nil and self:in_radar(actual, target)
                and resolves_in_current_zone(actual) and resolves_in_current_zone(target)
                and velocity:can_coast(binding, zone, request, rate)
        end

        function session:first_contact_in_range(actual, target)
            if not position(actual) or not position(target) then return false end
            local dx, dy, dz = target.x - actual.x, target.y - actual.y, target.z - actual.z
            return dx * dx + dy * dy + dz * dz <= VELOCITY_STEP_LIMIT ^ 2 and self:in_radar(actual, target)
        end

        local function align(self, target, first_contact_guard, radar_arrival)
            if not position(target) then return false end
            if velocity and ((velocity.cleanup_uncertain and velocity:cleanup_uncertain())
                    or (velocity.has_pending_stop and velocity:has_pending_stop())) then
                return false
            end
            local actual = self:read()
            if not actual or not finite(actual.yaw) or not finite(actual.pitch) or not finite(actual.roll) then return false end
            if not resolves_in_current_zone(target) then return false end
            if radar_arrival then
                if not self:in_radar(actual, target) or first_contact_guard(actual) ~= true then return false end
            elseif first_contact_guard and (not self:first_contact_in_range(actual, target)
                    or first_contact_guard(actual) ~= true) then return false end
            if not eligible() then return false end
            local ok, dispatched = pcall(engine.write, original_target.actor, original_target.sector, {
                x = target.x, y = target.y, z = target.z,
                yaw = actual.yaw, pitch = actual.pitch, roll = actual.roll,
            })
            if not ok or dispatched ~= true or not self:guard() then
                mark_closed()
                return false, 'unconfirmed'
            end
            return true
        end

        function session:align(target, first_contact_guard)
            return align(self, target, first_contact_guard, false)
        end

        function session:align_radar_arrival(target, consume_verified_arrival)
            return align(self, target, consume_verified_arrival, true)
        end

        function session:close()
            if pending_crossing then return crossing_fault('crossing_closed_unresolved') end
            if crossing_sealed then return false, session_cleanup_reason end
            if velocity then
                local ok_s, stopped, s_reason = pcall(velocity.stop, velocity, anchor_live_pose, 'session_close')
                if not ok_s or stopped ~= true then
                    session_cleanup_uncertain = true
                    session_cleanup_reason = session_cleanup_reason or (type(s_reason) == 'string' and s_reason or 'stop_failed')
                end
                if velocity.cleanup_uncertain then
                    local v_unc, v_reason = velocity:cleanup_uncertain()
                    if v_unc then
                        session_cleanup_uncertain = true
                        session_cleanup_reason = session_cleanup_reason or v_reason
                    end
                end
                closed = true
                if session_cleanup_uncertain then
                    fence_actor(session_cleanup_reason)
                elseif velocity.has_pending_stop and velocity:has_pending_stop() then
                    hold_claim_until_stop_settled()
                else
                    release_claim()
                end
                return not session_cleanup_uncertain, session_cleanup_reason
            end
            release_claim()
            closed = true
            return not session_cleanup_uncertain, session_cleanup_reason
        end
        if not crossing then
            session.poll_crossing = nil
            session.take_held_motion = nil
        end
        return session
    end
    return adapter
end

function M.new_x4(options)
    assert(type(options) == 'table' and options.enabled == true, 'explicit hull playback opt-in required')
    local ffi = require('ffi')
    if not pcall(ffi.typeof, 'UniverseID') then ffi.cdef('typedef uint64_t UniverseID;') end
    if not pcall(ffi.typeof, 'UIPosRot') then
        ffi.cdef('typedef struct { float x, y, z, yaw, pitch, roll; } UIPosRot;')
    end
    ffi.cdef[[
        bool IsPlayerValid(void);
        bool IsGamePaused(void);
        double GetCurrentGameTime(void);
        bool IsValidComponent(UniverseID);
        bool IsComponentOperational(UniverseID);
        bool IsComponentClass(UniverseID, const char*);
        uint32_t GetNumOrders(UniverseID);
        UniverseID GetPlayerControlledShipID(void);
        UniverseID GetPlayerOccupiedShipID(void);
        UniverseID GetPlayerContainerID(void);
        UniverseID GetContextByClass(UniverseID, const char*, bool);
        const char* GetObjectIDCode(UniverseID);
        UIPosRot GetObjectPositionInSector(UniverseID);
        UniverseID GetZoneAt(UniverseID, UIPosRot*);
        void SetObjectSectorPos(UniverseID, UniverseID, UIPosRot);
    ]]
    local C, resolve = ffi.C, assert(X4LAN_RESOLVE_STRING)
    local read, set, zone_at = C.GetObjectPositionInSector, C.SetObjectSectorPos, C.GetZoneAt

    local function ref(id)
        local value = ConvertStringToLuaID((tostring(id):gsub('ULL$', '')))
        if value and resolve.actor_u64(ConvertIDTo64Bit(value)) == id then return value end
    end

    local function typed(id, class)
        return id ~= 0 and C.IsValidComponent(id) and C.IsComponentClass(id, class)
    end

    local function spaces(actor)
        local sector = C.GetContextByClass(actor, 'sector', false)
        local zone = C.GetContextByClass(actor, 'zone', false)
        if typed(sector, 'sector') and typed(zone, 'zone')
                and C.GetContextByClass(zone, 'sector', false) == sector then
            return sector, zone
        end
    end

    local function cockpit()
        if not C.IsPlayerValid() or C.IsGamePaused() then return end
        local actor = C.GetPlayerControlledShipID()
        if not typed(actor, 'ship') or actor ~= C.GetPlayerOccupiedShipID()
                or actor ~= C.GetPlayerContainerID() then return end
        local sector, zone = spaces(actor)
        if sector then return {actor = actor, sector = sector, zone = zone} end
    end

    local function target(actor_text, captain)
        local actor = resolve.parse_hex(actor_text)
        if not actor or not typed(actor, 'ship') or not C.IsComponentOperational(actor) then return end
        local sector, zone = spaces(actor)
        if not sector then return end
        local ship, sector_ref = ref(actor), ref(sector)
        if not ship or not sector_ref then return end
        local owner, docked, docking, stored, pilot, assigned, ai = GetComponentData(
            ship, 'owner', 'isdocked', 'isdocking', 'isinternallystored', 'pilot', 'assignedpilot', 'assignedaipilot')
        if owner ~= 'player' or docked ~= false or docking ~= false or stored ~= false then return end
        if captain ~= nil then
            -- An order may have arrived since the MD idle check. Recheck
            -- the live queue and every occupied seat before each write.
            local function same_captain(person)
                return person and resolve.actor_u64(ConvertIDTo64Bit(person)) == captain
            end
            if not typed(captain, 'npc') or not same_captain(pilot) or not same_captain(ai)
                    or (assigned and not same_captain(assigned)) or C.GetNumOrders(actor) ~= 0 then return end
        elseif pilot or assigned or ai then
            return
        end
        local code = C.GetObjectIDCode(actor)
        if code == nil or code == ffi.NULL then return end
        return {actor = actor, sector = sector, zone = zone, code = ffi.string(code),
                sector_macro = GetComponentData(sector_ref, 'macro')}
    end

    local HEX_DIGITS = '0123456789abcdef'
    local function u64_decimal_to_hex(dec)
        if type(dec) ~= 'string' or not dec:match('^[0-9]+$') then return nil end
        local digits = {}
        for i = 1, #dec do digits[i] = dec:byte(i) - 48 end
        local out = {}
        while #digits > 0 do
            local rem, next_digits = 0, {}
            for i = 1, #digits do
                local cur = rem * 10 + digits[i]
                local q = math.floor(cur / 16)
                rem = cur - q * 16
                if #next_digits > 0 or q > 0 then next_digits[#next_digits + 1] = q end
            end
            out[#out + 1] = HEX_DIGITS:sub(rem + 1, rem + 1)
            digits = next_digits
        end
        if #out == 0 then return nil end
        local rev = {}
        for i = #out, 1, -1 do rev[#rev + 1] = out[i] end
        return '0x' .. table.concat(rev)
    end

    local function zone_text(id)
        if type(id) == 'string' and id ~= '' then return id end
        if id == nil or id == 0 then return nil end
        local u = resolve.actor_u64(id)
        if not u or u == 0 then return nil end
        if type(u) == 'number' then
            if finite(u) and u >= 0 and u % 1 == 0 then return ('0x%x'):format(u) end
            return nil
        end
        return u64_decimal_to_hex((tostring(u):gsub('ULL$', '')))
    end

    local function read_clock()
        local ok, seconds = pcall(options.read_clock)
        if ok and finite(seconds) and seconds >= 0 then return seconds end
    end

    if options.crossing then
        options.crossing_note=function(event,...)
            local fields={...}
            for i,value in ipairs(fields) do fields[i]=tostring(value) end
            DebugError('[X4LAN] AUTH_COMPANY_COCKPIT_CROSSING '..event..'|'..table.concat(fields,'|'))
        end
    end

    return M.new(options, {
        cockpit = cockpit,
        target = target,
        zone_text = zone_text,
        native_text = zone_text,
        game = function() return tonumber(C.GetCurrentGameTime()) end,
        read = function(actor, timed)
            timed = timed and options.read_clock ~= nil
            local read_start = timed and read_clock() or nil
            local value = read(actor)
            local read_end = timed and read_clock() or nil
            if not (read_start and read_end and read_end >= read_start) then read_start, read_end = nil, nil end
            return {x = tonumber(value.x), y = tonumber(value.y), z = tonumber(value.z),
                    yaw = tonumber(value.yaw), pitch = tonumber(value.pitch), roll = tonumber(value.roll)},
                read_start, read_end
        end,
        within_radar = function(cockpit_actor, actual, destination, radius)
            local origin = read(cockpit_actor)
            local function inside(point)
                local dx, dy, dz = point.x - origin.x, point.y - origin.y, point.z - origin.z
                return dx * dx + dy * dy + dz * dz <= radius * radius
            end
            return inside(actual) and inside(destination)
        end,
        destination_zone = function(sector, destination)
            -- The stock query can change its offset argument to zone space.
            -- Pass a throwaway copy and keep the setter in sector coordinates.
            local offset = ffi.new('UIPosRot[1]')
            offset[0].x, offset[0].y, offset[0].z = destination.x, destination.y, destination.z
            local zone = zone_at(sector, offset)
            if typed(zone, 'zone') and C.GetContextByClass(zone, 'sector', false) == sector then
                return zone
            end
        end,
        write = function(actor, sector, target_pose)
            -- GetObjectPositionInSector returns radians. SetObjectSectorPos takes degrees.
            set(actor, sector, ffi.new('UIPosRot', {
                x = target_pose.x, y = target_pose.y, z = target_pose.z,
                yaw = math.deg(target_pose.yaw), pitch = math.deg(target_pose.pitch), roll = math.deg(target_pose.roll),
            }))
            return true
        end,
    })
end

X4LAN_COMPANY_HULL_PLAYBACK_X4 = M
return M
