-- Single-radar trial. The local pose clock and MD game clock are independent.
local M = {}
local SCREEN = 'X4AuthorityNpcShieldSync'
local MAX_AGE = 0.25
local TEST_SECTOR = 'cluster_06_sector001_macro'

local function positive(text)
    if not text:match('^[%d%.eE+%-]+$') then return end
    local value = tonumber(text)
    if value and value > 0 and value <= 1e12 then return value end
end

local function near(actual, expected)
    -- X4 sets a percentage and reports absolute points.
    return math.abs(actual - expected) <= math.max(0.0001, expected * 2e-7)
end

function M.new(options)
    local reader, clock = assert(options.reader), assert(options.clock)
    local shooter_window = options.shooter_window
    assert(shooter_window == nil or type(shooter_window) == 'function')
    local issue, register = options.issue or AddUITriggeredEvent, options.register or RegisterEvent
    local trace = options.trace or DebugError
    local latest, active
    local request, closed = 0, false
    local api = {}

    local function report(status, attempt, actual)
        trace(('[X4LAN] AUTH_NPC_SHIELD %s index=943 request=%d sequence=%.0f before=%.17g server=%.17g local=%.17g')
            :format(status, attempt.request, attempt.sequence, attempt.before, attempt.shield, actual or -1))
    end

    function api:withdraw(generation)
        if generation and (not latest or latest.generation ~= generation) then return end
        local attempt = active
        latest, active = nil, nil
        if attempt then
            pcall(issue, SCREEN, 'Clear', {lease=options.lease, request=attempt.request})
            report('withdrawn', attempt)
        end
    end

    -- The stream validates the datagram and sends SEENHP before arming this pose.
    function api:pose(binding, row, received_at)
        if closed then return end
        local sequence = tonumber(row[7])
        if latest and latest.generation == row[6] and sequence <= latest.sequence then return end
        self:withdraw()
        if binding.index ~= 943 or binding.code ~= 'MFQ-419' or binding.epoch ~= options.epoch
                or binding.sector_macro ~= TEST_SECTOR or row[2] ~= 'cockpit' then return end
        latest = {actor=binding.actor, window=tonumber(row[3]), generation=row[6], sequence=sequence,
                  received_at=received_at, expires_at=received_at + MAX_AGE}
    end

    local function current(now)
        return not closed and latest and now and now >= latest.received_at and now < latest.expires_at
            and options.available() and reader:matches(options.epoch, TEST_SECTOR, 943, latest.actor, 'MFQ-419')
            and (not shooter_window or not latest.confirmed_through
                or shooter_window(options.epoch, 943, latest.actor, latest.confirmed_through) == latest.gun_window)
    end

    local function read_matching(attempt)
        local shield, maxshield, hull, maxhull = reader:health_values()
        if shield and shield > 0 and maxshield == attempt.maxshield
                and hull == attempt.hull and maxhull == attempt.maxhull then return shield end
    end

    local function dispatch(action, fields)
        local ok, sent = pcall(issue, SCREEN, action, fields)
        if not ok or sent == false then api:withdraw() end
    end

    function api:receive(row)
        if not latest or latest.used or #row ~= (shooter_window and 13 or 12) or row[1] ~= 'NPC_SHIELD'
                or row[2] ~= 'cockpit' or row[3] ~= ('%.0f'):format(latest.window)
                or row[4] ~= options.epoch or row[5] ~= '943' or row[6] ~= latest.generation
                or row[7] ~= ('%.0f'):format(latest.sequence) or row[8] ~= TEST_SECTOR then return end
        if shooter_window then
            local confirmed = tonumber(row[13])
            if not row[13]:match('^[1-9]%d*$') or not confirmed or confirmed > 9007199254740991 then return end
            local window = shooter_window(options.epoch, 943, latest.actor, confirmed)
            if not window then self:withdraw() return end
            latest.confirmed_through, latest.gun_window = confirmed, window
        end
        local now = clock()
        if not current(now) then self:withdraw() return end
        local shield, maxshield = positive(row[9]), positive(row[10])
        local hull, maxhull = positive(row[11]), positive(row[12])
        if not (shield and maxshield and hull and maxhull and shield <= maxshield and hull <= maxhull)
                or request >= 2147483647 then return end
        latest.used = true
        local proposal = {lease=options.lease, epoch=options.epoch, index=943, actor=latest.actor,
            sector=TEST_SECTOR, window=latest.window, generation=latest.generation, sequence=latest.sequence,
            gun_window=latest.gun_window,
            shield=shield, maxshield=maxshield, hull=hull, maxhull=maxhull}
        local before = read_matching(proposal)
        if not before or near(before, shield) then return end
        request = request + 1
        proposal.request, proposal.validity = request, math.min(MAX_AGE, latest.expires_at - now)
        active = {request=request, sequence=latest.sequence, before=before, shield=shield,
                  maxshield=maxshield, hull=hull, maxhull=maxhull}
        dispatch('Prepare', proposal)
    end

    assert(register(SCREEN .. '.Result', function(_, message)
        if not active or type(message) ~= 'string' or #message > 128 then return end
        local lease, serial, status = message:match('^([0-9a-f]+)|(%d+)|([a-z_]+)$')
        if lease ~= options.lease or serial ~= tostring(active.request) then return end
        local now = clock()
        if not current(now) then api:withdraw() return end
        if status == 'prepare_rejected' or status == 'apply_rejected' then
            report(status, active)
            active = nil
        elseif status == 'prepared' and not active.writing then
            if not read_matching(active) then api:withdraw() return end
            active.writing = true
            dispatch('Apply', {lease=lease, request=active.request, window=latest.window,
                generation=latest.generation, sequence=latest.sequence,
                validity=math.min(MAX_AGE, latest.expires_at - now)})
        elseif status == 'applied' and active.writing then
            local actual = read_matching(active)
            local matched = actual and near(actual, active.shield)
            report(matched and 'confirmed' or 'readback_mismatch', active, actual)
            active = nil
        end
    end) ~= false)

    function api:tick(running)
        if latest and (not running or not current(clock())) then self:withdraw() end
    end

    function api:close()
        closed = true
        self:withdraw()
    end
    return api
end

X4LAN_NPC_SHIELD_SYNC = M
return M
