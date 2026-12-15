-- One opt-in cockpit contact placement backed by native MD receipts.
local M = {}
local SCREEN = 'X4AuthorityCompanyRadarContactAction'
local MAX_COUNTER, MAX_REQUEST = 9007199254740991, 2147483647
local MAX_RANGE, MAX_POSITION = 100000000, 10000000
local OFFER_TTL, SCOPE_TTL = .5, .25
local VERIFY_DELAY, VERIFY_TIMEOUT, VERIFY_ERROR = .7, 2, 3
local EARLY_VERIFY_DELAY = .050
local MAX_VELOCITY = 5000

local function token(value)
    return type(value) == 'string' and #value == 32 and value:match('^[0-9a-f]+$') ~= nil
end

local function counter(value, maximum)
    if not value:match('^[1-9]%d*$') or #value > 16 then return nil end
    local parsed = tonumber(value)
    return parsed and parsed <= maximum and parsed or nil
end

local function number(value, limit)
    if not value:match('^[%d%.eE+%-]+$') or #value > 30 then return nil end
    local parsed = tonumber(value)
    return parsed and parsed >= -limit and parsed <= limit and parsed or nil
end

local function point(row, first)
    local x, y, z = number(row[first], MAX_POSITION), number(row[first + 1], MAX_POSITION),
        number(row[first + 2], MAX_POSITION)
    if x and y and z then return {x = x, y = y, z = z} end
end

local function distance_squared(a, b)
    return (a.x - b.x)^2 + (a.y - b.y)^2 + (a.z - b.z)^2
end

local function bounded(value, limit)
    return type(value) == 'number' and value >= -limit and value <= limit
end

local function vector(value, limit)
    return type(value) == 'table' and bounded(value.x, limit)
        and bounded(value.y, limit) and bounded(value.z, limit)
end

local function valid_sector(value)
    return #value > 0 and #value <= 128 and value:match('^[%w_]+$') ~= nil
end

local function read_native(row, request, options)
    local transit = row[3] == 'TRANSIT_CANDIDATE'
    if #row ~= (transit and 20 or 23) or row[6] ~= options.epoch or row[7] ~= tostring(options.own_index)
            or row[10] ~= request.sector or row[15] ~= tostring(request.index) or row[17] ~= request.code then return nil end
    local own, target, sector = options.parse_actor(row[8]), options.parse_actor(row[16]), options.parse_actor(row[9])
    local first, radius, age = point(row, 11), number(row[14], MAX_RANGE), number(row[#row], 1e12)
    if own ~= request.own or not target or target == own or not sector or not first
            or not radius or radius <= 0 or not age or age < 0 then return nil end
    if transit then
        local retired = request.transit
        if not retired or retired.actor ~= row[16] or retired.zone ~= row[18]
                or retired.lease ~= counter(row[19], MAX_COUNTER) or age <= retired.game_time then return nil end
        -- No source coordinates exist in a superhighway. Verification after
        -- the move still requires a complete ordinary sector receipt.
        return {target = target, target_text = row[16], sector = sector, own_position = first, radius = radius, age = age}
    end
    local target_sector, second = options.parse_actor(row[18]), point(row, 20)
    if not valid_sector(row[19]) or not target_sector or not second
            or (target_sector == sector) ~= (row[19] == request.sector) then return nil end
    return {target = target, target_text = row[16], sector = sector, target_sector = target_sector,
            own_position = first, position = second, radius = radius, age = age}
end

local function later_visit(request, retired, epoch)
    -- A newer sequence by itself can still be a delayed outbound update.
    -- The first sample of the new visit must be newer than the retired track.
    return retired.epoch == epoch and retired.index == request.index and retired.code == request.code
        and retired.generation == request.generation and request.visit_start ~= nil
        and request.sector_revision >= (retired.sector_macro == request.sector and 2 or 1)
        and bounded(retired.sequence, MAX_COUNTER) and retired.sequence > 0
        and request.visit_start > retired.sequence and request.visit_start <= request.sequence
end

function M.new(options)
    assert(token(options.epoch) and token(options.lease))
    assert(options.early_verify_trial == nil or type(options.early_verify_trial) == 'boolean')
    local pending, draining_read, last_clock, fenced
    local unverified_dispatch
    local request_id, frame = 0, 0
    local attempted, attempts = {}, 0
    local arrivals, claims = {}, {}

    local api = {}

    -- Private trial only. Keep room for Read results even when a visible target
    -- keeps being offered. Never include a lease, generation or native payload.
    local remaining, rejected_offers = 64, 16
    local function witness(stage, reason, request, now)
        if not options.witness_sink or remaining == 0 then return end
        if stage == 'lua_offer' and reason ~= 'eligible' then
            if rejected_offers == 0 then return end
            rejected_offers = rejected_offers - 1
        end
        remaining = remaining - 1
        pcall(function()
            options.witness_sink(('%s|%s|%.17g|%s|%d|%.0f|%.0f'):format(stage, reason, now or options.clock(),
                request.id or '-', request.index, request.sequence, request.sector_revision))
        end)
    end

    local function clear_claim(arrival)
        if arrival.claim then
            claims[arrival.claim] = nil
            arrival.claim, arrival.sample = nil, nil
        end
    end

    local function clear_arrival(index)
        local arrival = arrivals[index]
        if arrival then
            clear_claim(arrival)
            arrivals[index] = nil
        end
    end

    local function clear_arrivals()
        arrivals, claims = {}, {}
    end

    local function finish(status, receipt_received, reason)
        local request = pending
        pending = nil
        if not request then return end
        if not request.dispatched_at then
            if request.control == 'Read' and not receipt_received then draining_read = request end
            if reason then
                local stage = receipt_received and 'md_read_receipt' or request.initial and 'md_read_gate'
                    or request.id and 'md_read_wait' or 'lua_gate'
                witness(stage, reason, request, last_clock)
            end
            return
        end
        if status ~= 'verified' then
            fenced = true
            clear_arrivals()
            -- X4 may still move this actor after the reply path has closed.
            if options.playback_released then unverified_dispatch = request end
        end
        options.report(status, request)
    end

    local function clock()
        local time = options.clock()
        if type(time) ~= 'number' or not (time >= 0 and time < math.huge)
                or (last_clock and time < last_clock) then
            fenced = true
            clear_arrivals()
            finish('uncertain', false, 'clock_invalid')
            return nil
        end
        last_clock = time
        return time
    end

    local function guard(request, now)
        if not now then return nil, 'clock_invalid' end
        if options.available() ~= true then return nil, 'unavailable' end
        if options.roster(request.index, request.roster_revision) ~= true then return nil, 'roster_changed' end
        local scope = options.scope()
        if not scope then return nil, 'scope_missing' end
        if scope.own_index ~= options.own_index or scope.sector_macro ~= request.sector
                or scope.revision ~= request.scope_revision then return nil, 'scope_changed' end
        if not scope.own_actor then return nil, 'helm_missing' end
        if not bounded(scope.requested_at, 1e12) or now < scope.requested_at
                or now - scope.requested_at > SCOPE_TTL then return nil, 'scope_stale' end
        if request.own and request.own ~= scope.own_actor then return nil, 'helm_changed' end
        return scope
    end

    local function receive(_, payload)
        local request = pending or draining_read
        if not request or type(payload) ~= 'string' or #payload > 1024 then return end
        local fields = {}
        for value in (payload .. '|'):gmatch('([^|]*)|') do fields[#fields + 1] = value end
        if fields[1] ~= tostring(request.id) or fields[2] ~= request.control
                or fields[4] ~= request.generation or fields[5] ~= ('%.0f'):format(request.sector_revision) then return end
        if request == draining_read then draining_read = nil; return end
        local now = clock()
        local scope, reason = guard(request, now)
        -- A receipt can run before the update that enforces the dispatch deadline.
        if not scope or (not request.dispatched_at and now >= request.expires)
                or (request.dispatched_at and now - request.dispatched_at > VERIFY_TIMEOUT) then
            finish('uncertain', true, reason or 'expired')
            return
        end
        if request.control == 'Read' and fields[3] == (request.transit and 'TRANSIT_CANDIDATE' or 'CANDIDATE') then
            local read = read_native(fields, request, options)
            if not read then
                reason = 'invalid_candidate'
            elseif distance_squared(read.own_position, request.position) > math.min(read.radius, scope.radar_range_m)^2 then
                reason = 'destination_out_of_range'
            elseif read.target_sector == read.sector and distance_squared(read.own_position, read.position) <= read.radius^2 then
                reason = 'already_in_range'
            end
            if reason then
                finish('refused', true, reason)
                return
            end
            request.initial, request.control = read, nil
            witness('md_read_receipt', 'candidate', request, now)
        elseif request.control == 'Dispatch' and #fields == 5 and fields[3] == 'DISPATCHED' then
            request.control, request.acknowledged = nil, true
            if options.early_verify_trial == true and request.initial.target_sector ~= request.initial.sector then
                request.early_verify_after = now + EARLY_VERIFY_DELAY
                request.early_verify_frame = frame
            end
        elseif request.control == 'Verify' and request.early_verify_pending
                and #fields == 5 and fields[3] == 'UNCONFIRMED' then
            -- Only a correlated native response permits the original scheduled read.
            request.control, request.early_verify_pending = nil, nil
        elseif request.control == 'Verify' and fields[3] == 'VERIFIED' then
            local read = read_native(fields, request, options)
            if read and read.target == request.initial.target and read.sector == request.initial.sector
                    and read.target_sector == read.sector
                    and read.age > request.initial.age and distance_squared(read.position, request.position) <= VERIFY_ERROR^2 then
                request.measured = read.position
                -- A verified tube exit is also a first contact in this sector.
                if request.transit or request.initial.target_sector ~= read.sector then
                    arrivals[request.index] = {request = request, verified_at = now, confirmed = read,
                                               newest_sequence = request.sequence}
                    if options.on_arrival then options.on_arrival(request.index) end
                end
                finish('verified')
            else
                finish('uncertain')
            end
        else
            finish('uncertain', true, fields[3] == 'REFUSED' and 'native_refused'
                or fields[3] == 'DUPLICATE' and 'native_duplicate' or 'invalid_receipt')
        end
    end

    local function issue(request, control)
        request.control = control
        local ok, sent = pcall(options.issue, control, request.args)
        if control ~= 'Verify' then
            witness(control == 'Read' and 'md_read_issue' or 'md_dispatch_issue',
                not ok and 'issue_error' or sent == true and 'submitted' or 'issue_failed', request, last_clock)
        end
        if (not ok or sent ~= true) and pending == request then finish('uncertain') end
    end

    local function playback_block(request)
        if options.visible(request.index) then return 'visible' end
        if options.playback_released and options.playback_released(
                request.index, request.initial and request.initial.target_text) ~= true then return 'playback_held' end
    end

    function api:offer(row)
        if (#row ~= 14 and #row ~= 15) or row[1] ~= 'RADAR_CONTACT' or row[2] ~= options.epoch
                or not row[4]:match('^[A-Z0-9][A-Z0-9][A-Z0-9]%-[A-Z0-9][A-Z0-9][A-Z0-9]$')
                or not token(row[5]) or not valid_sector(row[6]) then return end
        local index, sequence = counter(row[3], options.count), counter(row[8], MAX_COUNTER)
        local sector_revision = row[7] == '0' and 0 or counter(row[7], MAX_COUNTER)
        local move, scope_revision = point(row, 9), counter(row[12], MAX_COUNTER)
        local expires, roster_revision = number(row[13], 1e12), counter(row[14], MAX_COUNTER)
        local visit_start = row[15] and counter(row[15], MAX_COUNTER)
        local busy = pending and 'pending' or draining_read and 'draining_read' or fenced and 'fenced'
        local now = not busy and clock()
        if not index or index == options.own_index or not sector_revision or not sequence or not move
                or not scope_revision or not expires or not roster_revision then return end
        if row[15] and (not visit_start or sector_revision == 0 or visit_start > sequence) then return end
        local request = {index = index, code = row[4], generation = row[5], sector = row[6],
            sector_revision = sector_revision, sequence = sequence, visit_start = visit_start,
            position = move, scope_revision = scope_revision,
            expires = expires, roster_revision = roster_revision}
        local key = index .. '|' .. request.generation
        local scope, reason
        if busy then reason = busy
        elseif not now then reason = 'clock_invalid'
        elseif expires <= now then reason = 'expired'
        elseif expires - now > OFFER_TTL then reason = 'invalid_deadline'
        elseif attempts >= 64 then reason = 'attempt_limit'
        else
            scope, reason = guard(request, now)
            reason = reason or playback_block(request)
            if not reason and sector_revision <= (attempted[key] or -1) then reason = 'already_attempted' end
            if not reason and options.retired_transit then
                request.transit = options.retired_transit(index)
                if request.transit and not later_visit(request, request.transit, options.epoch) then
                    reason = 'unproven_visit'
                end
            end
        end
        if reason then witness('lua_offer', reason, request, now); return end
        request.own, request.key = scope.own_actor, key
        clear_arrival(index)
        pending = request
        witness('lua_offer', 'eligible', request, now)
        return true
    end

    function api:holds(index, actor)
        local request = pending or unverified_dispatch
        if not request then return false end
        if not options.playback_released then
            return request.dispatched_at ~= nil and request.index == index
        end
        if request.index == index then return true end
        -- Once Read resolves the actor, a different observer slot can name it too.
        return actor ~= nil and request.initial ~= nil and options.parse_actor(actor) == request.initial.target
    end

    -- A pending move or a reserved arrival must finish through its own
    -- verification path before ordinary cockpit playback can take over.
    function api:allows_visible_alignment(binding)
        return not fenced and not arrivals[binding.index] and not self:holds(binding.index, binding.actor)
            and options.visible(binding.index) == true
    end

    local function live_arrival(arrival, now)
        local request = arrival.request
        return not fenced and now and now >= arrival.verified_at and now - arrival.verified_at <= VERIFY_TIMEOUT
            and guard(request, now) or nil
    end

    local function fresh_sample(arrival, received_at, now)
        -- received_at is the local observer receipt, never the remote capture clock.
        return bounded(received_at, 1e12) and received_at >= arrival.verified_at
            and now >= received_at and now - received_at <= SCOPE_TTL
    end

    local function radar_contains(arrival, sample, scope)
        local confirmed, request = arrival.confirmed, arrival.request
        if not options.radar_check or not bounded(scope.radar_range_m, MAX_RANGE) or scope.radar_range_m <= 0
                or options.visible(request.index) ~= true then return false end
        return options.radar_check(scope.own_actor, confirmed.target, confirmed.sector,
                                   sample, math.min(confirmed.radius, scope.radar_range_m)) == true
    end

    function api:arrival(binding, sample, received_at)
        if type(binding) ~= 'table' or not bounded(binding.index, options.count) then return nil end
        local arrival = arrivals[binding.index]
        if not arrival then return nil end
        local request, now = arrival.request, clock()
        local scope = live_arrival(arrival, now)
        if not scope or binding.epoch ~= options.epoch or binding.code ~= request.code
                or binding.sector_macro ~= request.sector or type(binding.actor) ~= 'string'
                or options.parse_actor(binding.actor) ~= arrival.confirmed.target
                or (binding.generation ~= nil and binding.generation ~= request.generation) then
            clear_arrival(request.index)
            return nil
        end
        if type(sample) ~= 'table' or sample.index ~= request.index or sample.epoch ~= options.epoch
                or sample.sector_macro ~= request.sector then return nil end
        if sample.generation ~= request.generation then
            clear_arrival(request.index)
            return nil
        end
        local sequence, rate = sample.sequence, sample.real_velocity
        if not bounded(sequence, MAX_COUNTER) or sequence % 1 ~= 0 or sequence <= request.sequence
                or sequence < arrival.newest_sequence or not fresh_sample(arrival, received_at, now)
                or not vector(sample, MAX_POSITION) or (rate ~= nil and not vector(rate, MAX_VELOCITY)) then return nil end
        if sequence > arrival.newest_sequence then
            clear_claim(arrival)
            arrival.newest_sequence = sequence
            arrival.sample = {x = sample.x, y = sample.y, z = sample.z, received_at = received_at,
                              rate = rate and {x = rate.x, y = rate.y, z = rate.z} or nil}
            arrival.claim = {}
            claims[arrival.claim] = arrival
        end
        local remembered = arrival.sample
        if not remembered or remembered.received_at ~= received_at or distance_squared(remembered, sample) ~= 0
                or (remembered.rate == nil) ~= (rate == nil)
                or (rate and distance_squared(remembered.rate, rate) ~= 0) then return nil end
        if not radar_contains(arrival, remembered, scope) then
            clear_arrival(request.index)
            return nil
        end
        return arrival.claim
    end

    function api:consume_arrival(proof)
        local arrival = claims[proof]
        if not arrival then return false end
        local now = clock()
        local scope = live_arrival(arrival, now)
        local usable = scope ~= nil and fresh_sample(arrival, arrival.sample.received_at, now)
            and radar_contains(arrival, arrival.sample, scope)
        -- A position-only proof tells playback to wait for velocity. It cannot authorize a setter.
        if usable and arrival.sample.rate == nil then return false end
        clear_arrival(arrival.request.index)
        return usable
    end

    function api:withdraw_arrival(index, generation)
        local arrival = arrivals[index]
        if not arrival or arrival.request.generation ~= generation then return false end
        clear_arrival(index)
        return true
    end

    function api:gap()
        clear_arrivals()
        finish('uncertain', false, 'gap')
    end

    function api:tick(running)
        frame = frame + 1
        if not running then
            clear_arrivals()
        elseif next(arrivals) then
            local now = clock()
            for index, arrival in pairs(arrivals) do
                if not live_arrival(arrival, now) then clear_arrival(index) end
            end
        end
        if not pending then return end
        local request = pending
        local now = clock()
        if not running then finish('uncertain', false, 'stopped'); return end
        local scope, reason = guard(request, now)
        if not scope then finish('uncertain', false, reason); return end
        if request.dispatched_at then
            if now - request.dispatched_at > VERIFY_TIMEOUT then finish('uncertain')
            elseif request.acknowledged and not request.control and frame > request.dispatch_frame then
                if now - request.dispatched_at >= VERIFY_DELAY then
                    issue(request, 'Verify')
                elseif request.early_verify_after and now >= request.early_verify_after
                        and frame > request.early_verify_frame then
                    request.early_verify_after = nil
                    request.early_verify_pending = true
                    issue(request, 'Verify')
                end
            end
            return
        end
        local blocked = now >= request.expires and 'expired' or playback_block(request)
        if options.retired_transit and options.retired_transit(request.index) ~= request.transit then
            blocked = 'transit_changed'
        end
        if blocked then
            finish('refused', false, blocked)
            return
        end
        if not request.id then
            if request_id >= MAX_REQUEST then fenced = true; finish('refused', false, 'request_limit'); return end
            request_id = request_id + 1
            request.id = request_id
            request.args = {lease = options.lease, request_id = request.id, epoch = options.epoch,
                count = options.count, own = options.own_index, target = request.index, target_code = request.code,
                destination = request.sector, generation = request.generation,
                sector_revision = request.sector_revision, x = request.position.x, y = request.position.y, z = request.position.z}
            local retired = request.transit
            if retired then
                local args = request.args
                args.retired_slot, args.retired_lease = retired.slot, retired.lease
                args.retired_actor, args.retired_zone = retired.actor, retired.zone
                args.retired_sequence, args.visit_start, args.sequence = retired.sequence, request.visit_start, request.sequence
            end
            issue(request, 'Read')
        elseif request.initial and not request.control then
            if request.transit and (not options.consume_transit
                    or options.consume_transit(request.index, request.transit) ~= true) then
                finish('refused', false, 'transit_changed')
                return
            end
            witness('md_read_gate', 'eligible', request, now)
            attempts = attempts + 1
            attempted[request.key] = request.sector_revision
            request.dispatched_at, request.dispatch_frame = now, frame
            issue(request, 'Dispatch')
        end
    end

    assert(options.register(receive) == true, 'private placement event unavailable')
    return api
end

function M.new_x4(options)
    options.parse_actor = assert(X4LAN_RESOLVE_STRING).parse_hex
    local ffi = require('ffi')
    if not pcall(ffi.typeof, 'UniverseID') then ffi.cdef('typedef uint64_t UniverseID;') end
    if not pcall(ffi.typeof, 'UIPosRot') then
        ffi.cdef('typedef struct { float x, y, z, yaw, pitch, roll; } UIPosRot;')
    end
    ffi.cdef[[
        bool IsValidComponent(UniverseID);
        UniverseID GetContextByClass(UniverseID, const char*, bool);
        UIPosRot GetObjectPositionInSector(UniverseID);
    ]]
    local C = ffi.C
    options.radar_check = function(own, target, sector, destination, radius)
        if not C.IsValidComponent(own) or not C.IsValidComponent(target)
                or C.GetContextByClass(own, 'sector', false) ~= sector
                or C.GetContextByClass(target, 'sector', false) ~= sector then return false end
        local cockpit = C.GetObjectPositionInSector(own)
        local remote = C.GetObjectPositionInSector(target)
        return distance_squared(cockpit, remote) <= radius^2 and distance_squared(cockpit, destination) <= radius^2
    end

    options.issue = function(control, args) return AddUITriggeredEvent(SCREEN, control, args) ~= false end
    options.register = function(callback) return RegisterEvent(SCREEN .. '.Result', callback) ~= false end
    options.witness_sink = function(row) DebugError('[X4LAN] PRIVATE_GATE_RADAR_STAGE ' .. row) end
    options.report = function(status, request)
        local result = request.measured
        DebugError(('[X4LAN] AUTH_PRIVATE_RADAR_PLACEMENT %s epoch=%s own=%d index=%d ship=%s generation=%s sector=%s ' ..
            'sector_revision=%.0f sequence=%.0f requested=%.9g,%.9g,%.9g actual=%s'):format(
            status, options.epoch, options.own_index, request.index, request.code, request.generation,
            request.sector, request.sector_revision, request.sequence,
            request.position.x, request.position.y, request.position.z,
            result and ('%.9g,%.9g,%.9g'):format(result.x, result.y, result.z) or '-'))
    end
    return M.new(options)
end

X4LAN_COMPANY_RADAR_PLACEMENT = M
return M
