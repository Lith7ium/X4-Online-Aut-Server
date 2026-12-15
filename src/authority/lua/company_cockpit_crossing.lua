-- One guarded MD warp at a time per private cockpit installation. A dispatched reply
-- acknowledges the cue only. Each subsequent position proof needs its own
-- MD sample and a separate, nearby native FFI read.
local M = {}
local SCREEN = 'X4AuthorityCompanyCockpitCrossing'
local WALL_DEADLINE_S, GAME_DEADLINE_S = .75, .75
local CLOCK_ROUNDING_S, MAX_NATIVE_CHECK_S, MAX_FFI_AGE_S = .005, .025, .035
local MAX_DISPATCH_DISTANCE_M, MAX_POSITION_ERROR_M = 5, 5
local SAME_WARP_POSE_M = .1
local MAX_ADMISSION_TO_DISPATCH_S, MAX_DISPATCH_RECEIPT_AGE_S = .035, .035
local MIN_DIRECTION_COSINE = math.cos(math.rad(12))
local BASIS_TOLERANCE = .0001  -- Allow rounding of the MD direction cosines.
local MIN_CROSSING_SPEED_MPS, MAX_FIXED_STEP_MPS = 100, 605
local TRIAL_TRAVEL_LIMIT_MPS = 5000
-- Bounds of the private high-speed restore experiment. X4 can apply the
-- loss accumulated since the held entry when acknowledging a velocity SET.
local MAX_DECAY_SPAN_S, MAX_DECAY_MPS, MAX_DECAY_RESIDUAL_MPS = .070, 45, 1
local MIN_LOSS_PER_SECOND, MAX_LOSS_PER_SECOND = .18, .22

local function finite(value)
    return type(value) == 'number' and value == value and math.abs(value) < math.huge
end

local function vector(value)
    return type(value) == 'table' and finite(value.x) and finite(value.y) and finite(value.z)
end

local function distance(left, right)
    return math.sqrt((left.x - right.x)^2 + (left.y - right.y)^2 + (left.z - right.z)^2)
end

local function speed(velocity)
    return math.sqrt(velocity.x^2 + velocity.y^2 + velocity.z^2)
end

local function dot(left, right)
    return left.x * right.x + left.y * right.y + left.z * right.z
end

local function same_direction(left, right)
    return dot(left, right) >= speed(left) * speed(right) * MIN_DIRECTION_COSINE
end

local function parse_vector(text)
    local x, y, z = (text or ''):match('^([^,]+),([^,]+),([^,]+)$')
    local result = {x = tonumber(x), y = tonumber(y), z = tonumber(z)}
    if vector(result) then return result end
end

local function sector_velocity(fields)
    local native = parse_vector(fields[11])
    local right, up, forward = parse_vector(fields[12]), parse_vector(fields[13]), parse_vector(fields[14])
    if not (native and right and up and forward) then return end
    -- Check the sampled rotation, including handedness, before using it for restoration.
    if math.abs(dot(right, right) - 1) > BASIS_TOLERANCE or math.abs(dot(up, up) - 1) > BASIS_TOLERANCE
            or math.abs(dot(right, up)) > BASIS_TOLERANCE then return end
    local cross = {
        x = right.y * up.z - right.z * up.y,
        y = right.z * up.x - right.x * up.z,
        z = right.x * up.y - right.y * up.x,
    }
    if distance(cross, forward) > BASIS_TOLERANCE then return end
    return {
        x = native.x * right.x + native.y * up.x + native.z * forward.x,
        y = native.x * right.y + native.y * up.y + native.z * forward.y,
        z = native.x * right.z + native.y * up.z + native.z * forward.z,
    }
end

local function project(point, velocity, elapsed)
    elapsed = math.max(0, elapsed)
    return {
        x = point.x + velocity.x * elapsed,
        y = point.y + velocity.y * elapsed,
        z = point.z + velocity.z * elapsed,
    }
end

local function token(value)
    return type(value) == 'string' and #value == 32 and value:match('^[0-9a-f]+$') ~= nil
end

function M.new(options)
    if type(options) ~= 'table' or options.enabled ~= true or not token(options.nonce) then return end
    local clock, game, issue = options.clock, options.game, options.issue
    assert(type(clock) == 'function' and type(game) == 'function' and type(issue) == 'function')
    local last_request = 0
    local blocked, current, incoming = false, nil, nil
    local speed_limit = options.trial_5000 == true and TRIAL_TRAVEL_LIMIT_MPS or MAX_FIXED_STEP_MPS
    local function accepts_rate(velocity)
        if not vector(velocity) then return false end
        local magnitude = speed(velocity)
        return magnitude >= MIN_CROSSING_SPEED_MPS and magnitude <= speed_limit
    end
    local api = {accepts_rate = accepts_rate}

    local function witness(event, ...)
        if options.witness then pcall(options.witness, event, ...) end
    end

    local function clear()
        current, incoming = nil, nil
    end

    local function cancel(handle, reason)
        if current == handle then
            witness('ended', reason)
            clear()
        end
        return nil, reason
    end

    function api:receive(text)
        if not current or incoming or not current.awaiting or type(text) ~= 'string' or #text > 1024 then return end
        local fields = {}
        for value in (text .. '|'):gmatch('([^|]*)|') do fields[#fields + 1] = value end
        if fields[1] ~= tostring(current.args.request) or fields[2] ~= current.awaiting
                or fields[4] ~= current.args.generation then return end
        incoming = fields
    end

    local function send(handle, operation)
        handle.awaiting = operation
        local ok, sent = pcall(issue, operation, handle.args)
        return ok and sent == true
    end

    function api:begin(args, live, source_rate, acknowledged_rate)
        if blocked or last_request >= 2147483647 or not token(args.epoch) or not token(args.generation) then
            return nil, 'not_dispatched', 'crossing_lease_unavailable'
        end
        local read_started, game_before = clock(), game()
        local actual, live_reason = live()
        local now, game_time = clock(), game()
        local function refused(reason)
            return nil, 'not_dispatched', reason, {
                elapsed = finite(read_started) and finite(now) and now - read_started or nil,
                game_step = finite(game_before) and finite(game_time) and game_time - game_before or nil,
            }
        end
        if not finite(read_started) or not finite(now) or not finite(game_before) or not finite(game_time)
                or now < read_started or now - read_started > MAX_NATIVE_CHECK_S
                or game_time < game_before or game_time - game_before > CLOCK_ROUNDING_S then
            return refused('crossing_admission_timing')
        end
        if not accepts_rate(source_rate) or not accepts_rate(acknowledged_rate)
                or not same_direction(source_rate, acknowledged_rate)
                or (speed(source_rate) > MAX_FIXED_STEP_MPS) ~= (speed(acknowledged_rate) > MAX_FIXED_STEP_MPS) then
            return refused('crossing_admission_rate')
        end
        if not actual or not vector(actual.pose) or actual.zone ~= args.from_zone or not vector(args) then
            return refused(live_reason or 'crossing_admission_readback')
        end
        if distance(args, actual.pose) > MAX_DISPATCH_DISTANCE_M then
            return refused('crossing_admission_distance')
        end
        local work = {
            args = {
                nonce = options.nonce, request = last_request + 1, epoch = args.epoch, generation = args.generation,
                own = args.own, index = args.index, actor = args.actor, code = args.code,
                sector = args.sector, frame = args.frame, from_zone = args.from_zone, to_zone = args.to_zone,
                x = args.x, y = args.y, z = args.z, at_sample = 0,
            },
            live = live, issued_wall = now, issued_game = game_time, origin = actual.pose, proofs = 0,
            source_rate = source_rate, acknowledged_rate = acknowledged_rate,
        }
        -- Above the fixed-step limit a single frame of native motion can
        -- outrun the requested point. MD must validate that motion before
        -- reparenting the actor at its current position in the target zone.
        if speed(acknowledged_rate) > MAX_FIXED_STEP_MPS then
            local request = work.args
            request.at_sample, request.game_time = 1, game_time
            request.origin_x, request.origin_y, request.origin_z = actual.pose.x, actual.pose.y, actual.pose.z
            request.rate_x, request.rate_y, request.rate_z = acknowledged_rate.x, acknowledged_rate.y, acknowledged_rate.z
        end
        blocked = true
        last_request = work.args.request
        current = work
        work.issue_ok = send(work, 'Dispatch')
        witness('queued', now, game_time, args.actor, args.from_zone, args.to_zone, args.x, args.y, args.z, work.issue_ok)
        return work
    end

    function api:cancel(handle)
        if current == handle then clear() end
    end

    -- Retention is an alternative to issuing another SET. Neither the
    -- dispatch reading nor a single destination reading proves retention.
    function api:retained_velocity(handle, command, tolerance)
        if not current or handle ~= current or handle.proofs ~= 2 or not handle.held_motion
                or handle.args.at_sample ~= 1 or not accepts_rate(command)
                or not finite(tolerance) or tolerance <= 0 then return end
        local first, last = handle.first_velocity, handle.reference.velocity
        local labels = {'pilot', 'command', 'receipt'}
        for i, expected in ipairs({handle.source_rate, command, handle.acknowledged_rate}) do
            local initial_error, final_error = distance(first, expected), distance(last, expected)
            if initial_error > tolerance or final_error > tolerance then
                witness('retention_mismatch', labels[i], initial_error, final_error)
                return
            end
        end
        return last, handle.reference.age
    end

    -- Check a receipt only. Never change the ship's velocity or manufacture
    -- an acknowledgement. Use the two native observation times, since MD
    -- timestamps are rounded to milliseconds.
    function api:matches_travel_decay(handle, receipt)
        if options.trial_5000 ~= true or not current or handle ~= current or handle.proofs ~= 2
                or not handle.held_motion or not handle.entry_game or not vector(receipt)
                or not finite(receipt.game_time) then return false end
        local first, last = handle.first_velocity, handle.reference.velocity
        local start, finish = handle.first_game, handle.last_game
        local interval, span = finish - start, receipt.game_time - handle.entry_game
        if start < handle.entry_game or start - handle.entry_game > MAX_FFI_AGE_S
                or interval <= 0 or interval > MAX_FFI_AGE_S or span <= 0 or span > MAX_DECAY_SPAN_S
                or receipt.game_time < handle.reference.age then return false end
        local command = handle.rate
        local requested, initial = speed(command), speed(first)
        if requested < 2500 or initial < 2500 or distance(command, receipt) > MAX_DECAY_MPS
                or distance(command, first) > MAX_DECAY_MPS or distance(command, last) > MAX_DECAY_MPS then
            return false
        end
        local loss = (initial - speed(last)) / interval
        local fraction = loss / initial
        if fraction < MIN_LOSS_PER_SECOND or fraction > MAX_LOSS_PER_SECOND then return false end
        local function reduced(rate, factor)
            return {x=rate.x * factor, y=rate.y * factor, z=rate.z * factor}
        end
        -- A turn or a lateral impulse is not forward deceleration.
        if distance(last, reduced(first, 1 - fraction * interval)) > .1 then return false end
        local expected = reduced(command, 1 - loss * span / requested)
        local residual = distance(receipt, expected)
        if residual > MAX_DECAY_RESIDUAL_MPS then return false end
        witness('restore_decay', span, loss, residual)
        return true
    end

    -- A failed or uncertain operation keeps the bridge blocked. Only
    -- the owner that checked the destination velocity can release a ticket.
    function api:confirm_restoration(handle)
        if not current or handle ~= current or current.proofs ~= 2 then return false end
        clear()
        blocked = false
        return true
    end

    local function observe_travel_entry(work, live, game_time)
        if work.args.at_sample ~= 1 or work.entry_checked then return end
        work.entry_checked = true
        local reference = work.reference
        local elapsed = game_time - reference.age
        local separation = distance(live.pose, reference.position)
        -- Reparenting may use one update without advancing the actor.
        -- Only an independent read of that same point under the new
        -- parent can establish a later start for the velocity projection.
        local held = live.zone == work.args.to_zone and separation <= SAME_WARP_POSE_M
            and elapsed > 0 and elapsed <= MAX_FFI_AGE_S
        if held then
            -- Use two native clock readings for the missed displacement.
            -- The timestamp in the MD receipt is rounded to milliseconds.
            local duration = game_time - work.next_verify_game
            work.entry_game = game_time
            local rate = reference.velocity
            work.held_motion = {x = rate.x * duration, y = rate.y * duration, z = rate.z * duration}
            reference.age = game_time
        end
        witness('travel_entry', work.args.request, live.zone, game_time, elapsed, separation, held)
    end

    function api:poll(work)
        if current ~= work or not work.issue_ok then return cancel(work, 'crossing_dispatch_unknown') end
        local read_started = clock()
        local checked, live = pcall(work.live)
        local now, game_time = clock(), game()
        if not finite(read_started) or not finite(now) or not finite(game_time)
                or now < read_started or now - read_started > MAX_NATIVE_CHECK_S
                or now < work.issued_wall or game_time < work.issued_game
                or now - work.issued_wall >= WALL_DEADLINE_S or game_time - work.issued_game >= GAME_DEADLINE_S then
            return cancel(work, 'crossing_timeout')
        end
        if not checked or not live or not vector(live.pose)
                or (live.zone ~= work.args.from_zone and live.zone ~= work.args.to_zone) then
            return cancel(work, 'crossing_binding_lost')
        end
        if work.next_verify_game and game_time > work.next_verify_game then
            observe_travel_entry(work, live, game_time)
        end
        local fields = incoming
        if fields then
            incoming = nil
            local operation = work.awaiting
            work.awaiting = nil
            if fields[3] == 'pending' and operation == 'Verify' and #fields == 4 then
                work.next_verify_game = game_time
                return false
            end
            if operation == 'Dispatch' and fields[3] == 'refused' and #fields == 4 then
                return cancel(work, 'crossing_pre_dispatch_refused')
            end
            local at_sample = work.args.at_sample == 1
            local dispatch_status = at_sample and 'dispatched_here' or 'dispatched'
            local dispatched = operation == 'Dispatch' and fields[3] == dispatch_status
            local verified = operation == 'Verify' and fields[3] == 'read'
            local args = work.args
            if (not dispatched and not verified) or #fields ~= 14 or fields[5] ~= args.actor
                    or fields[6] ~= args.sector or fields[7] ~= args.frame
                    or fields[8] ~= (dispatched and args.from_zone or args.to_zone) then
                return cancel(work, 'crossing_receipt_mismatch')
            end
            local age = tonumber(fields[9])
            local position, velocity = parse_vector(fields[10]), sector_velocity(fields)
            if not finite(age) or age < work.issued_game - CLOCK_ROUNDING_S
                    or age > game_time + CLOCK_ROUNDING_S or (work.last_age and age <= work.last_age)
                    or not position or not accepts_rate(velocity)
                    or (not at_sample and speed(velocity) > MAX_FIXED_STEP_MPS) then
                return cancel(work, 'crossing_invalid_readback')
            end
            work.last_age = age
            if dispatched then
                local elapsed = age - work.issued_game
                local receipt_age = game_time - age
                local unprojected_distance = distance(position, work.origin)
                local projected_distance = distance(position, project(work.origin, work.acknowledged_rate, elapsed))
                local destination = at_sample and position or args
                local target_distance = distance(position, destination)
                local source_aligned = same_direction(work.source_rate, velocity)
                local native_aligned = same_direction(work.acknowledged_rate, velocity)
                -- The MD cue already authorizes the real warp only within 5 m
                -- of its fresh pre-warp pose. The independent Lua check also
                -- proves how the observed actor got from admission to that pose.
                witness('dispatch_bounds', elapsed, receipt_age, unprojected_distance, projected_distance,
                    target_distance, source_aligned, native_aligned)
                if elapsed > MAX_ADMISSION_TO_DISPATCH_S or receipt_age > MAX_DISPATCH_RECEIPT_AGE_S then
                    return cancel(work, 'crossing_dispatch_stale')
                end
                if not source_aligned or not native_aligned then
                    return cancel(work, 'crossing_dispatch_direction_mismatch')
                end
                if target_distance > MAX_DISPATCH_DISTANCE_M then
                    return cancel(work, 'crossing_dispatch_target_distance')
                end
                if projected_distance > MAX_POSITION_ERROR_M then
                    return cancel(work, 'crossing_dispatch_path_mismatch')
                end
                witness('dispatch', age, position.x, position.y, position.z, velocity.x, velocity.y, velocity.z)
                work.rate = velocity
                work.reference = {position = destination, velocity = velocity, age = age}
            else
                local elapsed = game_time - age
                if live.zone ~= args.to_zone or elapsed > MAX_FFI_AGE_S
                        or (at_sample and game_time <= work.next_verify_game) then
                    return cancel(work, 'crossing_ffi_stale')
                end
                local reference = work.reference
                local pose_error = distance(live.pose, project(position, velocity, elapsed))
                local path_error = distance(position, project(reference.position, reference.velocity, age - reference.age))
                if pose_error > MAX_POSITION_ERROR_M or path_error > MAX_POSITION_ERROR_M then
                    return cancel(work, 'crossing_position_mismatch')
                end
                work.proofs = work.proofs + 1
                if work.proofs == 1 then work.first_velocity, work.first_game = velocity, game_time end
                work.last_game = game_time
                witness('pair', work.proofs, age, game_time, position.x, position.y, position.z,
                    live.pose.x, live.pose.y, live.pose.z, velocity.x, velocity.y, velocity.z, pose_error, path_error)
                work.reference = {position = position, velocity = velocity, age = age}
                if work.proofs == 2 then
                    return true, work.rate, {pose = live.pose, velocity = velocity, game = game_time,
                        held_motion = work.held_motion, position_error = pose_error}
                end
            end
            -- At travel speed an idle frame between each request lets the
            -- ship decelerate before restoration. Queue the next read now.
            -- Both MD and the native clock must advance for it to count.
            work.next_verify_game = game_time
            if at_sample and not send(work, 'Verify') then
                return cancel(work, 'crossing_verify_enqueue_failed')
            end
            return false
        end
        if not work.awaiting and work.next_verify_game and game_time > work.next_verify_game then
            if not send(work, 'Verify') then return cancel(work, 'crossing_verify_enqueue_failed') end
        end
        return false
    end

    return api
end

-- Each enabled slot has one reusable fixed-size history. The first active
-- failure in the installed experiment drains only its slot, once.
function M.new_flight_trace(emit)
    local limit, horizon = 768, 3
    local flushed = false
    return function(slot)
        local trace, rows = {}, {}
        local head, count, latest = 0, 0, nil
        local index, serial, generation
        local function safe_label(value)
            if type(value) == 'string' and #value <= 64 and not token(value)
                    and value:match('^[a-z][a-z_]+$') then return value end
            return '-'
        end
        local function number(value)
            if finite(value) and value >= 0 and value <= 1e16 then return value end
        end
        local function format(value)
            return value and ('%.6f'):format(value) or '-'
        end
        function trace:bind(binding)
            if flushed then return end
            if index ~= binding.index or serial ~= binding.serial or generation ~= binding.generation then
                index, serial, generation = binding.index, binding.serial, binding.generation
                head, count, latest = 0, 0, nil
            end
        end
        function trace:add(kind, now, sequence, arrival)
            if flushed or not index or not number(now) then return end
            latest = math.max(now, latest or now)
            head = head % limit + 1
            local row = rows[head]
            if not row then row = {}; rows[head] = row end
            row[1], row[2], row[3], row[4] = kind, now, number(sequence), number(arrival)
            count = math.min(count + 1, limit)
        end
        function trace:flush(reason, stage)
            if flushed or count == 0 then return end
            flushed = true
            local after = latest - horizon
            local batch = {}
            local oldest = (head - count) % limit
            pcall(emit, 'begin', slot, index, serial, safe_label(reason), safe_label(stage))
            for offset = 1, count do
                local row = rows[(oldest + offset - 1) % limit + 1]
                if row[2] >= after then
                    batch[#batch + 1] = table.concat({row[1], format(row[2]), format(row[3]), format(row[4])}, ',')
                    if #batch == 12 then
                        pcall(emit, 'rows', slot, index, serial, table.concat(batch, ';'))
                        batch = {}
                    end
                end
            end
            if #batch > 0 then pcall(emit, 'rows', slot, index, serial, table.concat(batch, ';')) end
            pcall(emit, 'end', slot, index, serial)
        end
        return trace
    end
end

function M.new_x4(options)
    local configured = {
        enabled = options.enabled, nonce = options.nonce, clock = options.clock, game = options.game,
        trial_5000 = options.trial_5000,
        issue = function(operation, args) return AddUITriggeredEvent(SCREEN, operation, args) ~= false end,
        witness = function(event, ...)
            local fields = {...}
            for i, value in ipairs(fields) do fields[i] = tostring(value) end
            local label = event == 'travel_entry' and 'AUTH_COCKPIT_TRAVEL_ENTRY '
                or 'AUTH_COMPANY_COCKPIT_CROSSING ' .. event .. '|'
            DebugError('[X4LAN] ' .. label .. table.concat(fields, '|'))
        end,
    }
    local bridge = M.new(configured)
    if bridge then
        RegisterEvent(SCREEN .. '.Result', function(_, text) bridge:receive(text) end)
    end
    return bridge
end

X4LAN_COMPANY_COCKPIT_CROSSING = M
return M
