-- Optional loopback companion for an explicitly prepared private profile.
-- Protected stock profiles still load the menu without opening a socket.
if type(package) ~= "table" or type(package.loadlib) ~= "function" then return end

local DIR = "./extensions/x4_authority_multiplayer_menu/"
local ok, config = pcall(function() return assert(loadfile(DIR .. "ui/controller_config.lua"))() end)
if not ok or type(config) ~= "table" or type(config.nonce) ~= "string" or
    #config.nonce ~= 32 or config.nonce:find("[^0-9a-f]") or
    type(config.port) ~= "number" or config.port < 1 or config.port > 65535 or
    config.port ~= math.floor(config.port) then return end

local paths = {Linux = "native/x4lan_net.so", Windows = "native/x4lan_net_64.dll"}
local opened, udp = pcall(function()
    local relative = assert(paths[require("ffi").os])
    return assert(package.loadlib(DIR .. relative, "luaopen_x4lan_net"))()
end)
if not opened or type(udp) ~= "table" then return end
local connected, socket = pcall(udp.open, "127.0.0.1", config.port)
if not connected then return end
local clock = type(udp.monotonic) == "function" and udp.monotonic or GetCurRealTime

local LIMIT = 768
local PREFIX = "X4MENU1|" .. config.nonce .. "|"
local sequence, pending, last, received_at = 0, nil, nil, nil

local function hex(text)
    return (text:gsub(".", function(byte) return string.format("%02x", string.byte(byte)) end))
end

local function split(text, delimiter)
    local result, from = {}, 1
    while true do
        local next_separator = text:find(delimiter, from, true)
        if not next_separator then
            result[#result + 1] = text:sub(from)
            return result
        end
        result[#result + 1] = text:sub(from, next_separator - 1)
        from = next_separator + 1
    end
end

local function read_reply(packet, seq)
    if type(packet) ~= "string" or #packet > LIMIT or packet:sub(1, #PREFIX) ~= PREFIX then return end
    local fields = split(packet:sub(#PREFIX + 1), "|")
    if #fields ~= 8 or fields[1] ~= tostring(seq) or fields[2] ~= "state" or
        not fields[7]:match("^%d+$") or not fields[8]:match("^%d+$") then return end
    local page, total_pages = tonumber(fields[7]), tonumber(fields[8])
    if page >= total_pages or total_pages > 200000 then return end
    local state = {status = fields[3], fingerprint = fields[4], servers = {}, ships = {},
                   page = page, total_pages = total_pages}
    for _, endpoint in ipairs(split(fields[5], ";")) do
        local host, port = endpoint:match("^([A-Za-z0-9._:%-]+),(%d+)$")
        if host then state.servers[#state.servers + 1] = {host = host, port = tonumber(port)} end
    end
    for _, ship in ipairs(split(fields[6], ";")) do
        local index, code = ship:match("^(%d+),(%u%u%u%-%d%d%d)$")
        if index then state.ships[#state.ships + 1] = {index = tonumber(index), code = code} end
    end
    return state
end

local function request(operation, args)
    if pending and pending.operation ~= "state" then return false end
    if sequence >= 2147483647 then return false end
    local next_sequence = sequence + 1
    local fields = {PREFIX .. next_sequence, operation}
    for _, value in ipairs(args) do
        if type(value) ~= "string" or value:find("[|%c]") then return false end
        fields[#fields + 1] = value
    end
    local packet = table.concat(fields, "|")
    if #packet > LIMIT or socket:send(packet) ~= true then return false end
    sequence = next_sequence
    local now = clock()
    pending = {sequence = sequence, operation = operation, packet = packet, started = now, sent_at = now}
    return true
end

local function send(operation, data)
    if operation == "add" then
        return request(operation, {data.host, tostring(data.port), data.previous_host or "",
                                   data.previous_port and tostring(data.previous_port) or ""})
    elseif operation == "delete" then
        return request(operation, {data.host, tostring(data.port)})
    elseif operation == "connect" then
        local password = data.password or ""
        if type(password) ~= "string" or #password > 128 then return false end
        return request(operation, {data.host, tostring(data.port), hex(password)})
    elseif operation == "trust" then
        return request(operation, {data.fingerprint})
    elseif operation == "select_ship" then
        return request(operation, {tostring(data.index)})
    elseif operation == "cancel" then
        return request(operation, {})
    end
    return false
end

local function poll(page)
    for _ = 1, 8 do
        local packet = socket:receive()
        if not packet then break end
        if pending then
            local state = read_reply(packet, pending.sequence)
            if state then
                last, received_at, pending = state, clock(), nil
            end
        end
    end
    local now = clock()
    if pending then
        if now - pending.started >= 3 then
            pending = nil
            last, received_at = nil, nil
        elseif now - pending.sent_at >= 0.5 then
            socket:send(pending.packet)
            pending.sent_at = now
        end
    elseif not last or last.page ~= page or now - received_at >= 0.5 then
        request("state", {tostring(page)})
    end
    if last and now - received_at < 3 then return last end
    return {status = "disconnected", page = 0, total_pages = 1}
end

-- The menu paints "disconnected" while it waits for its first reply.
-- In flight only a real reply can confirm the end of a session.
local function flight_status()
    local state = poll(0)
    if state == last then return state.status, received_at end
end

X4AUTH_MENU_CONTROLLER = {poll = poll, send = send, flight_status = flight_status}
