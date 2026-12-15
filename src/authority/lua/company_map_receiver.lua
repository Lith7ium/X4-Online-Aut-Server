-- One local map addition in flight. MD verifies the controlled Company seat,
-- resolves the exact sector/station, and checks knowledge after the change.
local M = {}
local SCREEN = 'X4AuthorityCompanyMapReceiver'
local RESULT = SCREEN .. '.Result'

local function macro(value)
    return #value <= 128 and value:match('^[A-Za-z0-9_]+$')
end

local function station(code, name)
    if code == '-' then return name == '-' end
    return code:match('^[A-Z][A-Z][A-Z]%-[0-9][0-9][0-9]$') and macro(name)
end

function M.new(epoch, own, nonce, authorized, send)
    assert(type(epoch) == 'string' and #epoch == 32 and epoch:match('^[0-9a-f]+$') and epoch ~= nonce)
    assert(type(nonce) == 'string' and #nonce == 32 and nonce:match('^[0-9a-f]+$'))
    assert(type(own) == 'number' and own == math.floor(own) and own >= 1 and own <= 200000)
    local current, registered, closed
    local api = {}

    local function reply()
        if not closed and current.status and authorized() then
            send('MAP_RESULT|' .. current.body .. '|' .. current.status)
        end
    end

    local function result(_, payload)
        if closed or not current or current.status or type(payload) ~= 'string' or #payload > 400
                or payload:sub(1, #current.id + 1) ~= current.id .. '|' then return end
        local status = payload:match('^[^|]+|[^|]+|([A-Z]+)|')
        if (status ~= 'APPLIED' and status ~= 'KNOWN' and status ~= 'UNCONFIRMED')
                or payload ~= current.id .. '|' .. epoch .. '|' .. status .. '|' .. current.target then
            status = 'REFUSED'
        end
        current.status = status
        pcall(reply)
    end

    function api:receive(row, serial, now)
        if closed or #row ~= 7 or row[2] ~= epoch or row[3] ~= tostring(own)
                or not serial or (current and serial < current.serial)
                or not macro(row[5]) or not station(row[6], row[7]) or not authorized() then return end
        local body = table.concat(row, '|', 2)
        if current and current.serial == serial then
            if body ~= current.body then current.status = 'REFUSED' end
            -- A lost result datagram does not require another MD write.
            if current.status then reply(); return end
            if now < current.retry_at then return end
        else
            -- Do not issue a burst of native requests after a delayed UI frame.
            if current and now < current.sent_at + 0.04 then return end
            current = {serial = serial, id = nonce .. '-' .. row[4], body = body,
                       target = row[3] .. '|' .. table.concat(row, '|', 5), attempts = 0, sent_at = now}
        end
        if registered == nil then
            local ok, value = pcall(RegisterEvent, RESULT, result)
            registered = ok and value ~= false
        end
        if not registered then current.status = 'REFUSED'; reply(); return end
        if current.attempts >= 3 then current.status = 'UNCONFIRMED'; reply(); return end
        current.sent_at, current.retry_at, current.attempts = now, now + 0.4, current.attempts + 1
        local ok, value = pcall(AddUITriggeredEvent, SCREEN, 'Apply', {
            request_id = current.id, epoch = epoch, own = own,
            sector = row[5], code = row[6], macro = row[7],
        })
        if not current.status and (not ok or value == false) then current.status = 'REFUSED'; reply() end
    end

    function api:close()
        if closed then return end
        closed, current = true, nil
        if registered ~= nil then pcall(UnregisterEvent, RESULT, result) end
    end
    return api
end

X4LAN_COMPANY_MAP_RECEIVER = M
return M
