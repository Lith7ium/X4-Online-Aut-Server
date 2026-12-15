-- Provider only. The activated world bridge calls tick on its own update.
-- Keep at most one MD read outstanding. Log only first observations, never
-- the raw reply or an untrusted string from a malformed page.
local M = {}
local SCREEN = 'X4AuthorityCompanyMapReader'
local PAGE_DELAY, SWEEP_DELAY, TIMEOUT = 0.5, 4, 5
local LIMIT = 4096

local function token(s)
    return type(s) == 'string' and #s == 32 and s:match('^[0-9a-f]+$')
end

local function valid_row(row)
    local sector, code, macro = row:match('^([A-Za-z0-9_]+),([^,]+),([^,]+)$')
    if not sector or #sector > 128 then return false end
    if code == '-' then return macro == '-' end
    return code:match('^%u%u%u%-%d%d%d$')
        and #macro <= 128 and macro:match('^[A-Za-z0-9_]+$')
end

local function parse(value, request, epoch, cursor)
    local fields = {}
    for part in value:gmatch('[^|]+') do
        if #fields == 13 then return end
        fields[#fields + 1] = part
    end
    if #fields < 5 or table.concat(fields, '|') ~= value or fields[1] ~= request
            or fields[2] ~= epoch or fields[3] ~= 'OK' or fields[4] ~= tostring(cursor) then return end
    local next_cursor = cursor + 8
    if fields[5] == '0' then next_cursor = 0
    elseif next_cursor > 65535 or fields[5] ~= tostring(next_cursor) then return end
    for i = 6, #fields do
        if not valid_row(fields[i]) then return end
    end
    return next_cursor, fields
end

function M.new_x4(config, running)
    local epoch, nonce = config.epoch, config.nonce
    assert(token(epoch) and token(nonce) and epoch ~= nonce and type(running) == 'function')
    local prefix = '[X4LAN] AUTH_COMPANY_MAP ' .. nonce .. '|' .. epoch .. '|'
    local seen, count, serial, cursor = {}, 0, 0, 0
    local pending, deadline, registered, stopped
    local last_time, due = 0, 0
    local api = {}

    local function stop()
        if stopped then return end
        stopped, pending = true, nil
        pcall(DebugError, prefix .. 'STOP')
    end

    local function clock()
        local now = GetCurRealTime()
        assert(type(now) == 'number' and now >= last_time and now < math.huge)
        last_time = now
        return now
    end

    local function receive(value)
        if not pending or type(value) ~= 'string' or #value > 2304
                or value:sub(1, #pending + 1) ~= pending .. '|' then return end
        local request, now = pending, clock()
        pending, due = nil, now + SWEEP_DELAY
        if now >= deadline or running() ~= true then cursor = 0; return end
        local next_cursor, fields = parse(value, request, epoch, cursor)
        if not fields then cursor = 0; return end
        cursor = next_cursor
        if cursor ~= 0 then due = now + PAGE_DELAY end
        for i = 6, #fields do
            local row = fields[i]
            if not seen[row] then
                count = count + 1
                seen[row] = true
                DebugError(prefix .. count .. '|' .. row)
                if count == LIMIT then stopped = true; return end
            end
        end
    end

    local function tick()
        if running() ~= true then
            pending, cursor = nil, 0
            return
        end
        local now = clock()
        if pending then
            if now >= deadline then pending, cursor, due = nil, 0, now + SWEEP_DELAY end
            return
        end
        if now < due then return end
        if not registered then
            assert(RegisterEvent(SCREEN .. '.Result', function(_, value)
                if not pcall(receive, value) then stop() end
            end) ~= false)
            registered = true
        end
        serial = serial + 1
        pending, deadline = nonce .. '-' .. serial, now + TIMEOUT
        assert(AddUITriggeredEvent(SCREEN, 'Read', {request_id=pending, epoch=epoch, cursor=cursor}) ~= false)
    end

    function api:tick()
        if not stopped and not pcall(tick) then stop() end
    end
    return api
end

X4LAN_AUTHORITY_COMPANY_MAP_READER = M
return M
