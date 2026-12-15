-- Opt-in isolated server pose trial. The existing X4 update owner calls tick().
local M = {}
local SCREEN = 'X4AuthorityCompanyShipPose'
local HELLO_INTERVAL = 0.5
local MD_TIMEOUT = 2
-- Same-sector dispatch can take more than two seconds on a software
-- renderer. Wait only for this request, inside the host's seven-second
-- response window. Verification still needs its own independent read.
local APPLY_TIMEOUT = 4
local VERIFY_TIMEOUT = 4
local action_timeouts = {inspect = 10, apply = APPLY_TIMEOUT, verify = VERIFY_TIMEOUT}
local success_status = {inspect = 'INSPECTED', apply = 'DISPATCHED', verify = 'OBSERVED',
                        locate = 'LOCATED', transfer = 'DISPATCHED'}
local resolves_actor = {inspect = true, locate = true}
local writes_pose = {apply = true, transfer = true}
local DOCKING_OR_STORED = 'DOCKING_OR_STORED'
local POSITION_LIMIT = 10000000

local function token(value)
    return type(value) == 'string' and #value == 32 and value:match('^[0-9a-f]+$') ~= nil
end

local function actor_id(value)
    return #value <= 18 and value:match('^0[xX][0-9a-fA-F]+$') ~= nil
end

local function finite(value)
    return type(value) == 'number' and value > -math.huge and value < math.huge
end

local function number(value)
    return string.format('%.17g', value)
end

local function fields(value, count, optional_count)
    if type(value) ~= 'string' or #value > 768 then return nil end
    local row = {}
    for field in value:gmatch('[^|]+') do row[#row + 1] = field end
    if (#row ~= count and #row ~= optional_count) or table.concat(row, '|') ~= value then return nil end
    return row
end

local function valid_angles(yaw, pitch, roll)
    return finite(yaw) and finite(pitch) and finite(roll)
        and math.max(math.abs(yaw), math.abs(pitch), math.abs(roll)) <= 2 * math.pi
end

local function request_fields(value, lease, epoch, trial_attitude)
    if type(value) ~= 'string' or #value > 768 then return nil end
    local base, yaw, pitch, roll = value:match('^(.-)|attitude|([^|]+)|([^|]+)|([^|]+)$')
    if base then
        yaw, pitch, roll = tonumber(yaw), tonumber(pitch), tonumber(roll)
        if not trial_attitude or not valid_angles(yaw, pitch, roll) then return nil end
        value = base
    end
    local read_radar = type(value) == 'string' and value:sub(-6) == '|radar'
    if read_radar then value = value:sub(1, -7) end
    local row = fields(value, 12, 13)
    if not row or row[1] ~= 'P' or row[2] ~= lease or row[5] ~= epoch then return nil end
    local action, request, index, generation, frame, actor = row[3], row[4], row[6], row[7], row[8], row[9]
    if not success_status[action] or (read_radar and writes_pose[action]) then return nil end
    local needs_angles = trial_attitude and (writes_pose[action] == true or action == 'locate')
    if needs_angles ~= (base ~= nil) then return nil end
    if not token(request) or not token(generation) or #index > 6 or not index:match('^[1-9]%d*$')
            or tonumber(index) > 200000 or #frame > 128 or not frame:match('^[a-z0-9_]+$') then return nil end
    if (resolves_actor[action] and actor ~= '0') or (not resolves_actor[action] and not actor_id(actor)) then return nil end
    -- A saved NPC seed is a signed 64-bit integer. Do not round it through Lua numbers.
    local captain_seed = row[13]
    if captain_seed and captain_seed ~= '0' then
        local sign, digits = captain_seed:match('^(%-?)([1-9]%d*)$')
        local bound = sign == '-' and '9223372036854775808' or '9223372036854775807'
        if not digits or #digits > #bound or (#digits == #bound and digits > bound) then return nil end
    end
    local x, y, z = tonumber(row[10]), tonumber(row[11]), tonumber(row[12])
    for _, axis in ipairs({x or false, y or false, z or false}) do
        if not finite(axis) or math.abs(axis) > POSITION_LIMIT then return nil end
    end
    return {
        action = action, request_id = request, epoch = epoch, index = tonumber(index),
        generation = generation, frame = frame, actor = actor, x = x, y = y, z = z, captain_seed = captain_seed,
        read_radar = read_radar or nil,
        -- The getter and pilot protocol use radians. The MD warp uses degrees.
        yaw = yaw and math.deg(yaw), pitch = pitch and math.deg(pitch), roll = roll and math.deg(roll),
    }
end

local function binding(args, actor)
    return table.concat({args.epoch, tostring(args.index), args.generation, args.frame, actor, args.captain_seed or '-'}, '|')
end

function M.new(config, engine, net)
    assert(token(config.lease) and token(config.epoch))
    local prefix = 'P|' .. config.lease .. '|'
    local allow_apply = config.allow_apply == true
    local trial_attitude = config.trial_company_attitude == true
    local next_hello = 0
    local timing_left = config.inspect_timing == true and 12 or 0
    local slow_dispatch_logs_left = 4
    local pending, inspected, located, retained_transfer, last_request
    local closed, write_fault = false, false
    local api = {}

    local function refuse(args, status, actor)
        net:send(prefix .. 'RESULT|' .. table.concat({
            args.request_id, args.epoch, tostring(args.index), args.generation,
            args.action, status, actor or '0', args.frame, '0', '0', '0', '0', '0', '0', '-',
        }, '|'))
    end

    local function fail_pending(status)
        local args = pending.args
        if writes_pose[args.action] or (args.action == 'inspect' and status == 'BRIDGE_MD_TIMEOUT') then
            write_fault = true
        end
        pending = nil
        refuse(args, status)
    end

    local function timeout_pending(reason, now)
        local args, elapsed = pending.args, now - pending.started
        fail_pending('BRIDGE_MD_TIMEOUT')
        if engine.log then
            pcall(engine.log, string.format(
                '[X4LAN] AUTH_COMPANY_POSE_TIMEOUT reason=%s action=%s index=%d elapsed_s=%.6g',
                reason, args.action, args.index, elapsed))
        end
    end

    local function reply(_, value)
        if closed or not pending or type(value) ~= 'string'
                or value:sub(1, 33) ~= pending.args.request_id .. '|' then return end
        local now = engine.clock()
        local args = pending.args
        if now >= pending.deadline then
            timeout_pending('matching_prefix_after_deadline', now)
            return
        end
        local row = fields(value, 11, args.read_radar and 12 or nil)
        if not row or row[2] ~= args.epoch or row[3] ~= tostring(args.index) or row[4] ~= args.generation
                or row[5] ~= args.action or not row[6]:match('^[A-Z_]+$')
                or #row[8] > 128 or not row[8]:match('^[a-z0-9_]+$')
                or (row[8] ~= args.frame and not (args.action == 'locate' and row[6] == 'LOCATED'))
                or (row[12] and row[6] ~= success_status[args.action]) then
            fail_pending('BRIDGE_MD_INVALID')
            return
        end
        local suffix = '|0|0|0|-'
        if row[12] then value = table.concat(row, '|', 1, 11) end
        if row[6] == success_status[args.action] then
            if not actor_id(row[7]) or (not resolves_actor[args.action] and row[7] ~= args.actor)
                    or not finite(tonumber(row[9])) or not finite(tonumber(row[10]))
                    or not finite(tonumber(row[11])) then
                fail_pending('BRIDGE_MD_INVALID')
                return
            end
            local read = not writes_pose[args.action]
            local timed_read = args.action == 'verify' or args.action == 'inspect'
            local read_start = args.read_radar and timed_read and engine.clock()
            local live, x, y, z, code, yaw, pitch, roll = engine.actor(args, row[7], read, row[8])
            local finished
            if timed_read then
                finished = engine.clock()
                if finished >= pending.deadline then
                    timeout_pending(args.action .. '_readback_deadline', finished)
                    return
                end
            end
            if not live and args.action == 'transfer' then
                -- The relocation may still be pending when MD acknowledges dispatch.
                live = engine.actor(args, row[7], false, args.source_frame)
            end
            if not live or (read and (not finite(x) or not finite(y) or not finite(z)
                    or type(code) ~= 'string' or not code:match('^[A-Z0-9][A-Z0-9][A-Z0-9]%-[A-Z0-9][A-Z0-9][A-Z0-9]$'))) then
                fail_pending('BRIDGE_LOCAL_REFUSED')
                return
            end
            if read then
                suffix = '|' .. number(x) .. '|' .. number(y) .. '|' .. number(z) .. '|' .. code
                if args.read_radar then
                    local radius = tonumber(row[12])
                    suffix = suffix .. '|' .. (finite(radius) and radius > 0 and number(radius) or '-')
                    if timed_read then
                        if not finite(read_start) or not finite(finished)
                                or read_start < now or finished < read_start then
                            fail_pending('BRIDGE_LOCAL_REFUSED')
                            return
                        end
                        suffix = suffix .. '|' .. number(read_start) .. '|' .. number(finished)
                    end
                end
                if trial_attitude then
                    if not valid_angles(yaw, pitch, roll) then
                        fail_pending('BRIDGE_LOCAL_REFUSED')
                        return
                    end
                    suffix = suffix .. '|attitude|' .. number(yaw) .. '|' .. number(pitch) .. '|' .. number(roll)
                end
            end
            if args.action == 'transfer' and args.captain_seed then
                retained_transfer = {key = binding(args, row[7]), source = args.source_frame,
                                     deadline = engine.clock() + VERIFY_TIMEOUT}
            elseif args.action == 'verify' then
                retained_transfer = nil
            end
            if args.action == 'locate' then
                local dx, dy, dz = x - tonumber(row[9]), y - tonumber(row[10]), z - tonumber(row[11])
                if dx*dx + dy*dy + dz*dz > 1 then
                    fail_pending('BRIDGE_LOCAL_REFUSED')
                    return
                end
                located = {key = binding(args, row[7]), source = row[8], request = args}
            end
            if resolves_actor[args.action] and row[8] == args.frame then
                inspected = binding(args, row[7])
            end
        else
            local unavailable_before_write = writes_pose[args.action]
                and (row[6] == DOCKING_OR_STORED or row[6] == 'PILOT_PRESENT')
            local expected_actor = unavailable_before_write and args.actor or '0'
            if row[7] ~= expected_actor or row[9] ~= '0' or row[10] ~= '0' or row[11] ~= '0' then
                fail_pending('BRIDGE_MD_INVALID')
                return
            end
            if unavailable_before_write then inspected = nil end
        end
        local issue_at = pending.inspect_issue_at
        local elapsed = now - pending.started
        pending = nil
        local sent = net:send(prefix .. 'RESULT|' .. value .. suffix)
        if args.action == 'apply' and row[6] == success_status.apply and sent
                and elapsed >= MD_TIMEOUT and slow_dispatch_logs_left > 0 and engine.log then
            slow_dispatch_logs_left = slow_dispatch_logs_left - 1
            pcall(engine.log, string.format(
                '[X4LAN] AUTH_COMPANY_POSE_SLOW_DISPATCH index=%d elapsed_s=%.6g', args.index, elapsed))
        end
        if issue_at and row[6] == success_status.inspect and sent then
            local sent_at = engine.clock()
            timing_left = timing_left - 1
            if engine.log then
                pcall(engine.log, string.format(
                    '[X4LAN] AUTH_COMPANY_POSE_INSPECT_TIMING request_id=%s index=%d md_issue_monotonic_s=%.17g'
                        .. ' md_callback_monotonic_s=%.17g udp_sent_monotonic_s=%.17g',
                    args.request_id, args.index, issue_at, now, sent_at))
            end
        end
    end

    local function update()
        if not engine.ready() then
            inspected, located, retained_transfer = nil, nil, nil
            if pending then fail_pending('BRIDGE_LOCAL_REFUSED') end
            return
        end
        local now = engine.clock()
        assert(finite(now) and now >= 0)
        if now >= next_hello then
            net:send(prefix .. 'HELLO')
            next_hello = now + HELLO_INTERVAL
        end
        if pending then
            if now >= pending.deadline then
                timeout_pending('tick_deadline', now)
            end
            return
        end
        local args = request_fields(net:receive(), config.lease, config.epoch, trial_attitude)
        if not args or args.request_id == last_request then return end
        last_request = args.request_id
        local candidate = located
        located = nil
        if resolves_actor[args.action] or args.action == 'transfer' then inspected = nil end
        if args.action == 'transfer' then
            if not candidate or candidate.key ~= binding(args, args.actor) or candidate.source == args.frame
                    or candidate.request.yaw ~= args.yaw or candidate.request.pitch ~= args.pitch
                    or candidate.request.roll ~= args.roll
                    or candidate.request.x ~= args.x or candidate.request.y ~= args.y or candidate.request.z ~= args.z then
                refuse(args, 'BRIDGE_LOCAL_REFUSED')
                return
            end
            args.locate_id, args.source_frame = candidate.request.request_id, candidate.source
        end
        if (writes_pose[args.action] and (not allow_apply or write_fault or engine.paused()))
                or (args.action == 'apply' and inspected ~= binding(args, args.actor)) then
            refuse(args, 'BRIDGE_LOCAL_REFUSED')
            return
        end
        if args.action ~= 'verify' then retained_transfer = nil end
        if not resolves_actor[args.action] then
            local live, reason = engine.actor(args, args.actor, false, args.source_frame or args.frame)
            if not live and args.action == 'verify' and retained_transfer
                    and now < retained_transfer.deadline
                    and retained_transfer.key == binding(args, args.actor) then
                -- After dispatch only, MD may check the unchanged captain in
                -- the known source sector while the warp is still pending.
                live = engine.actor(args, args.actor, false, retained_transfer.source)
            end
            if not live then
                if writes_pose[args.action] and reason == DOCKING_OR_STORED then
                    inspected = nil
                    refuse(args, DOCKING_OR_STORED, args.actor)
                else
                    refuse(args, 'BRIDGE_LOCAL_REFUSED')
                end
                return
            end
        end
        pending = {args = args, started = now, deadline = now + (action_timeouts[args.action] or MD_TIMEOUT)}
        if timing_left > 0 and args.action == 'inspect' then
            pending.inspect_issue_at = engine.clock()
        end
        if not engine.issue(args) and pending then
            pending = nil
            refuse(args, 'BRIDGE_ISSUE_FAILED')
        end
    end

    function api:close()
        if closed then return end
        closed = true
        pending, inspected, located, retained_transfer = nil, nil, nil, nil
        net:close()
    end

    function api:tick()
        if not closed and not pcall(update) then self:close() end
    end

    local ok = engine.register(function(...)
        if not pcall(reply, ...) then api:close() end
    end)
    if not ok then api:close() end
    assert(ok, 'server pose event registration failed')
    return api
end

function M.new_x4(config, registry_ready, profile_path, udp)
    assert(type(registry_ready) == 'function' and token(config.epoch) and token(config.lease))
    assert(type(config.port) == 'number' and config.port % 1 == 0 and config.port > 0 and config.port <= 65535)
    local ffi = require('ffi')
    if not pcall(ffi.typeof, 'UniverseID') then ffi.cdef('typedef uint64_t UniverseID;') end
    if not pcall(ffi.typeof, 'UIPosRot') then
        ffi.cdef('typedef struct { float x,y,z,yaw,pitch,roll; } UIPosRot;')
    end
    ffi.cdef[[
        bool IsGamePaused(void); bool IsPlayerValid(void); const char* GetSaveFolderPath(void);
        bool IsValidComponent(UniverseID); bool IsComponentOperational(UniverseID);
        bool IsComponentClass(UniverseID,const char*);
        UniverseID GetContextByClass(UniverseID,const char*,bool);
        UniverseID GetPlayerContainerID(void); UniverseID GetPlayerOccupiedShipID(void);
        UniverseID GetPlayerControlledShipID(void); UIPosRot GetObjectPositionInSector(UniverseID);
        const char* GetObjectIDCode(UniverseID);
    ]]
    local C = ffi.C
    local resolve = assert(X4LAN_RESOLVE_STRING)
    local normalize = X4LAN_REPLICA_MOTION_BINDING.normalize_profile_save_path
    local expected = assert(normalize(profile_path))
    local function ready()
        if registry_ready() ~= true or not C.IsPlayerValid() then return false end
        local path = C.GetSaveFolderPath()
        return path ~= nil and path ~= ffi.NULL and normalize(ffi.string(path)) == expected
    end

    local function to_lua_id(id)
        local key = tostring(id):gsub('ULL$', '')
        local ref = ConvertStringToLuaID(key)
        if not ref or tostring(ConvertIDTo64Bit(ref)):gsub('ULL$', '') ~= key then return nil end
        return ref
    end

    local function live_context(id, frame)
        if not ready() or not C.IsValidComponent(id) or not C.IsComponentOperational(id)
                or not C.IsComponentClass(id, 'ship') then return nil end
        local occupied, controlled, container = C.GetPlayerOccupiedShipID(),
            C.GetPlayerControlledShipID(), C.GetPlayerContainerID()
        if id == occupied or id == controlled or id == container
                or container == 0 or not C.IsValidComponent(container)
                or C.GetContextByClass(container, 'ship', true) == id then return nil end
        local sector = C.GetContextByClass(id, 'sector', false)
        if sector == 0 or not C.IsValidComponent(sector) or not C.IsComponentClass(sector, 'sector') then return nil end
        local ship_ref, sector_ref = to_lua_id(id), to_lua_id(sector)
        if not ship_ref or not sector_ref or GetComponentData(sector_ref, 'macro') ~= frame then return nil end
        local owner, docked, docking, stored = GetComponentData(ship_ref,
            'owner', 'isdocked', 'isdocking', 'isinternallystored')
        if owner ~= 'player' or type(docked) ~= 'boolean' or type(docking) ~= 'boolean'
                or type(stored) ~= 'boolean' then return nil end
        if docked == true or docking == true or stored == true then return nil, DOCKING_OR_STORED end
        return sector
    end

    udp = udp or X4LAN_LOCAL_UDP_MODULE.load(ffi.os, package.loadlib)
    local net = assert(udp.open('127.0.0.1', config.port))
    return M.new(config, {
        ready = ready, clock = udp.monotonic, paused = function() return C.IsGamePaused() end,
        log = DebugError,
        actor = function(args, actor, read, frame)
            local id = resolve.parse_hex(actor)
            if not id then return false end
            local sector, reason = live_context(id, frame)
            if not sector then return false, reason end
            if not read then return true end
            local value = C.GetObjectPositionInSector(id)
            local ptr = C.GetObjectIDCode(id)
            if ptr == nil or ptr == ffi.NULL then return false end
            local code = ffi.string(ptr)
            if live_context(id, frame) ~= sector then return false end
            return true, tonumber(value.x), tonumber(value.y), tonumber(value.z), code,
                tonumber(value.yaw), tonumber(value.pitch), tonumber(value.roll)
        end,
        issue = function(args) return AddUITriggeredEvent(SCREEN, 'Request', args) ~= false end,
        register = function(callback) return RegisterEvent(SCREEN .. '.Result', callback) ~= false end,
    }, net)
end

X4LAN_AUTHORITY_COMPANY_SHIP_POSE = M
return M
