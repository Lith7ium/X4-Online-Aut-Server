-- Prepared private profiles only. The controller owns process continuity,
-- verified file bytes, the TLS offer, and all authority over a session.
if type(package) ~= "table" or type(package.loadlib) ~= "function" then return end
local DIR = "./extensions/x4_authority_multiplayer_menu/"
local ok, config = pcall(function() return assert(loadfile(DIR .. "ui/controller_config.lua"))() end)
if not ok or type(config) ~= "table" or config.native_session ~= true then return end

local ffi = require("ffi")
ffi.cdef[[
    const char* GetSaveFolderPath(void);
    void ShowInfoLine(const char*, uint32_t);
]]
local profile_id = tostring(config.profile_id or "45841")
local windows_company_profile = ffi.os == "Windows" and profile_id ~= "45841"
assert(profile_id == "45841" or
       (windows_company_profile and profile_id:match("^4585[01345678]$")))
local function normalized(path)
    if windows_company_profile then
        return X4LAN_REPLICA_MOTION_BINDING.normalize_profile_save_path(path, profile_id)
    end
    return path:gsub("\\", "/"):gsub("/+$", "")
end
local expected = assert(normalized(config.save_path))
local suffix = "/" .. profile_id .. "/save"
assert(expected:sub(-#suffix) == suffix)
local function verify_profile()
    local path = ffi.C.GetSaveFolderPath()
    assert(path ~= nil and normalized(ffi.string(path)) == expected)
end

local function hex(value, length)
    return type(value) == "string" and #value == length and not value:find("[^0-9a-f]")
end

local function integer(value, maximum)
    return type(value) == "number" and value >= 1 and value <= maximum and value == math.floor(value)
end

assert(hex(config.nonce, 32))
local function check_company_channels(value)
    if value.purchase == nil and value.fleet == nil then return end
    local ports = {[value.participant_port] = true}
    local leases = {[value.participant_lease] = true}
    local function channel(settings)
        assert(type(settings) == "table" and integer(settings.port, 65535) and hex(settings.lease, 32))
        assert(not ports[settings.port] and not leases[settings.lease])
        ports[settings.port], leases[settings.lease] = true, true
    end
    if value.motion then channel(value.motion) end
    local purchase = value.purchase
    channel(purchase)
    assert(purchase.epoch == value.pinned.epoch and purchase.index == value.index and purchase.trade_view == true)
    assert(purchase.sales == nil or purchase.sales == true)
    local allowed = {epoch = true, index = true, port = true, lease = true, trade_view = true, sales = true}
    if purchase.undock_nonce ~= nil or purchase.undock_request ~= nil then
        assert(hex(purchase.undock_nonce, 32) and hex(purchase.undock_request, 32))
        assert(purchase.undock_nonce ~= purchase.undock_request)
        assert(not leases[purchase.undock_nonce] and not leases[purchase.undock_request])
        leases[purchase.undock_nonce], leases[purchase.undock_request] = true, true
        allowed.undock_nonce, allowed.undock_request = true, true
    end
    for key in pairs(purchase) do assert(allowed[key]) end
    if value.fleet ~= nil then
        channel(value.fleet)
        assert(value.fleet.epoch == purchase.epoch and value.fleet.version == 2)
        local fields = {epoch = true, port = true, lease = true, version = true}
        for key in pairs(value.fleet) do assert(fields[key]) end
    end
end

local function descriptor()
    local chunk = loadfile(DIR .. "ui/session_descriptor.lua")
    if not chunk then return end
    -- This fixed path is written by the owning local controller from
    -- allowlisted values and contains neither network text nor credentials.
    local value = chunk()
    assert(type(value) == "table" and hex(config.nonce, 32) and value.menu_nonce == config.nonce)
    local ticket, pinned = value.ticket, value.pinned
    assert(type(ticket) == "table" and ticket.slot == "save_009" and hex(ticket.world_epoch, 32))
    assert(type(pinned) == "table" and hex(pinned.run_id, 32) and hex(pinned.epoch, 32) and hex(pinned.nonce, 32))
    assert(integer(pinned.issued_count, 200000) and integer(value.index, pinned.issued_count))
    assert(type(pinned.binding_bits) == "string" and #pinned.binding_bits == pinned.issued_count)
    assert(type(pinned.operational_bits) == "string" and #pinned.operational_bits == pinned.issued_count)
    assert(pinned.binding_bits:sub(value.index, value.index) == "1" and
           pinned.operational_bits:sub(value.index, value.index) == "1")
    assert(integer(value.participant_port, 65535) and hex(value.participant_lease, 32))
    if value.motion ~= nil then
        local motion = value.motion
        assert(type(motion) == "table" and motion.index == value.index and
               integer(motion.port, 65535) and motion.port ~= value.participant_port)
        assert(hex(motion.lease, 32) and hex(motion.generation, 32) and hex(motion.nonce, 32))
        local allowed = {port = true, lease = true, generation = true, nonce = true, index = true,
                         cockpit_radar_playback = true, cockpit_max_pilots = true, private_map_marker = true,
                         cockpit_continuous_playback = true, cockpit_native_velocity = true, flight_trail_trial = true,
                         private_radar_contact = true, private_radar_placement = true, private_cockpit_crossing = true,
                         cockpit_health = true, trace_cockpit_health = true, shield_preview_trial = true,
                         trial_cockpit_native_velocity_5000 = true, trial_arrival_compensation = true,
                         sector_visit_trial = true}
        for key in pairs(motion) do assert(allowed[key]) end
        if motion.sector_visit_trial ~= nil then
            assert(motion.sector_visit_trial == true and motion.flight_trail_trial == true)
        end
        if motion.trace_cockpit_health ~= nil then
            assert(motion.trace_cockpit_health == true and motion.cockpit_health == true)
        end
        if motion.shield_preview_trial ~= nil then
            assert(motion.shield_preview_trial == true and motion.cockpit_health == true and
                   type(value.combat) == "table" and value.combat.pve_target_index == nil)
        end
        if motion.cockpit_health ~= nil then
            assert(motion.cockpit_health == true and value.combat and motion.cockpit_radar_playback == true)
            assert(motion.nonce ~= value.menu_nonce and motion.nonce ~= value.participant_lease and
                   motion.nonce ~= pinned.nonce and motion.nonce ~= pinned.epoch and motion.nonce ~= pinned.run_id and
                   motion.nonce ~= motion.lease and motion.nonce ~= motion.generation)
            assert(type(X4LAN_COMPANY_COCKPIT_HEALTH) == "table" and type(X4LAN_COMBAT_OBSERVER) == "table")
        end
        if motion.private_radar_contact ~= nil or motion.private_radar_placement ~= nil then
            assert(motion.private_radar_contact == true and motion.private_radar_placement == true
                   and motion.cockpit_radar_playback == true and type(X4LAN_COMPANY_RADAR_PLACEMENT) == "table")
        end
        if motion.private_map_marker ~= nil then
            assert(motion.private_map_marker == true and motion.cockpit_radar_playback == true)
        end
        if motion.trial_arrival_compensation ~= nil then
            assert(motion.trial_arrival_compensation == true and motion.flight_trail_trial == true)
        end
        if motion.cockpit_continuous_playback ~= nil or motion.cockpit_native_velocity ~= nil
                or motion.flight_trail_trial ~= nil or motion.trial_cockpit_native_velocity_5000 ~= nil then
            assert(motion.cockpit_radar_playback == true and motion.cockpit_continuous_playback == true
                   and motion.cockpit_native_velocity == true and motion.flight_trail_trial == true)
        end
        if motion.private_cockpit_crossing ~= nil then
            assert((ffi.os == "Linux" or ffi.os == "Windows") and motion.private_cockpit_crossing == true
                   and motion.cockpit_radar_playback == true and motion.cockpit_continuous_playback == true
                   and motion.cockpit_native_velocity == true and motion.flight_trail_trial == true
                   and type(X4LAN_COMPANY_COCKPIT_CROSSING) == "table")
        end
        if motion.trial_cockpit_native_velocity_5000 ~= nil then
            -- The Windows travel trial requires the nonce-bound crossing overlay.
            -- The Linux straight-flight experiment can also run independently.
            assert(motion.trial_cockpit_native_velocity_5000 == true and
                   (ffi.os == "Linux" or (ffi.os == "Windows" and motion.private_cockpit_crossing == true)))
        end
        if motion.cockpit_radar_playback ~= nil or motion.cockpit_max_pilots ~= nil then
            assert(motion.cockpit_radar_playback == true and integer(motion.cockpit_max_pilots, 3))
        end
    end
    if value.combat ~= nil then
        local combat = value.combat
        assert(type(combat) == "table" and combat.epoch == pinned.epoch and
               combat.index == value.index and combat.shield_burst == true and
               value.motion and value.motion.cockpit_radar_playback == true)
        assert(combat.allow_target_component == nil or combat.allow_target_component == true)
        local allowed = {epoch = true, index = true, shield_burst = true, allow_target_component = true,
                         pve_target_index = true}
        for key in pairs(combat) do assert(allowed[key]) end
        local target = combat.pve_target_index
        if target ~= nil then
            assert((ffi.os == "Linux" or (ffi.os == "Windows" and value.motion.cockpit_health == true)) and
                   combat.allow_target_component == nil and
                   integer(target, pinned.issued_count) and target ~= value.index and
                   pinned.binding_bits:sub(target, target) == "1" and
                   pinned.operational_bits:sub(target, target) == "1")
        end
    end
    check_company_channels(value)
    return value
end

local engine = assert(X4LAN_AUTHORITY_X4_CLIENT_LOAD_ENGINE.new({enabled = true}))
local data, barrier, inspect, status, seat, control, transport, motion, gun
local purchase, fleet
local phase, next_inspect, marker_waiting, next_hello = "waiting", 0, false, 0
local next_descriptor = 0
local menu_seen, marker_registered = false, false
local failed, marker_observed, running, admitted = false, false, false, false
local clock = GetCurRealTime
local connection_watch, pending_control
local notices = {
    disconnected = "Multiplayer disconnected. Progress is local only. Return to the start menu and rejoin.",
    unconfirmed = "Multiplayer connection unconfirmed. Progress may not reach the server.",
    waiting = "Waiting for multiplayer sync. Progress is unconfirmed.",
}

-- X4 9.00's OptionsMenu marks its own pause just before calling Pause().
-- Clear that mark too, so cleanup cannot unpause a server hold. Only the
-- opening handler sees this environment. Other UI and control calls stay native.
local options_guard
local function bind_options()
    for _, menu in ipairs(Menus or {}) do
        if type(menu) == "table" and menu.name == "OptionsMenu" and type(menu.onShowMenu) == "function" then
            local show = menu.onShowMenu
            local original = getfenv(show)
            local guard = {show = show, original = original}
            local function pause(...)
                if options_guard ~= guard or menu.isStartmenu or not menu.paused or engine.in_startmenu() then
                    return original.Pause(...)
                end
                menu.paused = nil
                DebugError("[X4LAN] AUTH_MENU_SESSION OPTIONS_PAUSE_SUPPRESSED")
            end
            guard.scope = setmetatable({Pause = pause}, {__index = original, __newindex = original})
            setfenv(show, guard.scope)
            options_guard = guard
            return true
        end
    end
end

local function release_options()
    local guard = options_guard
    options_guard = nil
    if guard and getfenv(guard.show) == guard.scope then setfenv(guard.show, guard.original) end
end

-- This monitor must keep running if the participant socket or its update
-- loop fails. The menu companion remains available after a remote disconnect.
local function update_connection_notice()
    local watch = connection_watch
    if not watch then return end
    local now = clock()
    if now < watch.next_poll then return end
    watch.next_poll = now + 0.25
    if engine.in_startmenu() then
        connection_watch = nil
        return
    end
    -- One entry on return identifies gaps in X4's UI updates, even when
    -- the launcher and its network thread stayed live in the background.
    if now - watch.last_poll >= 5 then
        DebugError(("[X4LAN] AUTH_CONNECTION_UPDATE_GAP seconds=%.2f"):format(now - watch.last_poll))
    end
    watch.last_poll = now
    if failed then watch.ended = true end
    local adapter = X4AUTH_MENU_CONTROLLER
    if not watch.ended and adapter and type(adapter.flight_status) == "function" then
        local ok, state, received_at = pcall(adapter.flight_status)
        if ok and received_at and received_at >= watch.started then
            watch.last_reply = received_at
            watch.ended = state == "disconnected" or state == "session_ended" or state == "refused"
        end
    end
    local warning
    if watch.ended then
        release_options()
        warning = "disconnected"
    elseif now - watch.last_reply >= 5 then
        warning = "unconfirmed"
    elseif pending_control and now - pending_control.started >= 5 then
        warning = "waiting"
    end
    if warning ~= watch.warning then
        watch.warning, watch.next_notice = warning, now
        DebugError("[X4LAN] AUTH_CONNECTION_NOTICE " .. (warning or "cleared"))
    end
    if warning and now >= watch.next_notice then
        watch.next_notice = now + 3
        ffi.C.ShowInfoLine(notices[warning], 5)
    end
end
local fields = {"world_epoch", "connection_handle", "baseline_id", "load_generation",
                "checkpoint_id", "sha256", "attempt_id", "slot"}

local function emit(kind, ticket)
    local values = {kind}
    for _, key in ipairs(fields) do values[#values + 1] = tostring(ticket[key]) end
    DebugError("[X4LAN] AUTH_DOWNLOAD_LOAD " .. table.concat(values, "|"))
end

local function release_seat()
    if X4LAN_AUTHORITY_SELECTED_SEAT == seat then X4LAN_AUTHORITY_SELECTED_SEAT = nil end
    if not gun then return end
    gun.clear_session()
    gun = nil
end

local function close_company_channel(source)
    if not source then return true end
    local ok, closed = pcall(source.close, source)
    return ok and closed == true
end

local function close_participant()
    release_options()
    local seat_released = pcall(release_seat)
    local fleet_closed = close_company_channel(fleet)
    local purchase_closed = close_company_channel(purchase)
    fleet, purchase = nil, nil
    local motion_closed = not motion or pcall(motion.close, motion)
    local transport_closed = not transport or pcall(transport.close, transport)
    motion, transport = nil, nil
    return seat_released and motion_closed and transport_closed and fleet_closed and purchase_closed
end

local function fault()
    close_participant()
    if not failed then DebugError("[X4LAN] AUTH_DOWNLOAD_LOAD ERROR") end
    failed = true
end

local function request(screen, operation, payload)
    return AddUITriggeredEvent(screen, operation, payload) ~= false
end

local function register_marker()
    assert(RegisterEvent("X4AuthorityCheckpointMarker.Inspected", function(_, marker)
        if not marker_waiting or marker_observed or not barrier.hold_paused() or marker ~= data.pinned.run_id then
            fault()
            return
        end
        marker_waiting, marker_observed = false, true
        DebugError("[X4LAN] AUTH_MARKER load INSPECTED " .. marker)
    end) ~= false)
    assert(RegisterEvent("X4AuthorityCheckpointMarker.Missing", function()
        if not marker_waiting or marker_observed then fault(); return end
        marker_waiting = false
        next_inspect = GetCurRealTime() + 0.5
    end) ~= false)
end

local function observe()
    if not barrier.hold_paused() then return end
    if not marker_registered then
        register_marker()
        marker_registered = true
    end
    if not marker_observed then
        local now = GetCurRealTime()
        if not marker_waiting and now >= next_inspect then
            marker_waiting = true
            assert(request("X4AuthorityCheckpointMarker", "Inspect", {}))
        end
        return
    end
    local pinned = data.pinned
    if not inspect then
        inspect = assert(X4LAN_AUTHORITY_CLIENT_REGISTRY_INSPECT.new_x4(pinned, engine, fault, 300))
    end
    assert(inspect:tick())
    if not inspect:ready() then return end
    if not status then
        status = assert(X4LAN_RECOVERY_REGISTRY_STATUS.new({
            nonce = pinned.nonce, expected = pinned.epoch .. "|" .. pinned.issued_count,
            clock = GetCurRealTime, paused = engine.is_paused, issue = request,
            register = function(callback)
                return RegisterEvent("X4AuthorityShipRegistry.Correlated", callback) ~= false
            end,
            log = function(marker, observed)
                assert(inspect:guard())
                DebugError("[X4LAN] AUTH_RECOVERY_REGISTRY " .. pinned.nonce .. "|" .. marker .. "|" .. observed)
                return true
            end,
            fault = fault,
            store = function() return false end,
        }))
        assert(status:begin())
    end
    assert(status:tick() and inspect:guard())
    if not status:ready() then return end
    if not seat then seat = assert(X4LAN_AUTHORITY_CLIENT_SEAT.new_x4(pinned, data.index, inspect, fault)) end
    assert(seat:tick())
    if not seat:admission_ready() then return end
    assert(barrier.update())
    phase = "participant"
end

local function participant()
    local epoch = data.ticket.world_epoch
    local lease = data.participant_lease
    if not transport then
        local libraries = {Linux = "native/x4lan_net.so", Windows = "native/x4lan_net_64.dll"}
        local module = assert(package.loadlib(DIR .. assert(libraries[ffi.os]), "luaopen_x4lan_net"))()
        clock = module.monotonic or GetCurRealTime
        transport = assert(module.open("127.0.0.1", data.participant_port))
        if data.motion then
            assert(type(module.monotonic) == "function")
            motion = assert(X4LAN_COMPANY_MOTION_SOURCE.new_x4(
                data.motion, expected, data.pinned, module, windows_company_profile and profile_id or nil,
                data.motion.cockpit_radar_playback ~= true, seat))
        end
        if data.combat then
            gun = assert(X4LAN_COMPANY_GUN_SOURCE)
            gun.bind_session(data.combat, data.pinned.nonce)
        end
        if data.purchase then
            assert(type(module.monotonic) == "function")
            purchase = assert(X4LAN_COMPANY_PURCHASE_SOURCE.new_x4(data.purchase, data.pinned, module, seat))
            if data.fleet then
                fleet = assert(X4LAN_COMPANY_FLEET_SOURCE.new_x4(data.fleet, data.pinned, module))
                assert(fleet:prepare(seat))
            end
        end
        local native = assert(X4LAN_AUTHORITY_X4_CONTROL_ENGINE.new({
            enabled = true, test_profile = profile_id, authority_load_save_path = expected,
            authority_windows_company_profile = windows_company_profile,
        }))
        control = assert(X4LAN_AUTHORITY_CONTROL_STATE.new({
            enabled = true, owner = "isolated-client", world_epoch = epoch, timeout_seconds = 120,
            recover_transient_pause = true,
        }, native, function(row)
            if row.operation == "resume" and row.status == "confirmed" then
                if not admitted then
                    if gun or fleet then assert(X4LAN_AUTHORITY_SELECTED_SEAT == nil) end
                    assert(seat:admit())
                    if gun or fleet then X4LAN_AUTHORITY_SELECTED_SEAT = seat end
                    admitted = true
                    local ok, bound = pcall(bind_options)
                    if not ok or not bound then DebugError("[X4LAN] AUTH_MENU_SESSION OPTIONS_GUARD_UNAVAILABLE") end
                    local now = clock()
                    connection_watch = {started = now, last_reply = now, last_poll = now, next_poll = now}
                end
                running = true
            end
            local sent = transport:send("RECEIPT|" .. lease .. "|" .. epoch .. "|" ..
                string.format("%.0f", row.request_id) .. "|" .. row.operation .. "|" .. row.status)
            DebugError(("[X4LAN] AUTH_PARTICIPANT_CONTROL %s %d %s sent=%s elapsed=%.3f"):format(
                row.operation, row.request_id, row.status, tostring(sent == true), clock() - pending_control.started))
            pending_control = nil
            return assert(sent == true, "local participant receipt send failed")
        end))
    end
    local now = GetCurRealTime()
    if now >= next_hello then
        assert(transport:send("HELLO|" .. lease .. "|" .. epoch))
        next_hello = now + 0.25
    end
    for _ = 1, 16 do
        local packet = transport:receive()
        if not packet then break end
        local command_lease, command_epoch, id, operation =
            packet:match("^CMD|([0-9a-f]+)|([0-9a-f]+)|([1-9]%d*)|([a-z]+)$")
        assert(command_lease == lease and command_epoch == epoch and #id <= 16)
        assert(operation == "pause" or operation == "resume")
        pending_control = {started = clock()}
        DebugError(("[X4LAN] AUTH_PARTICIPANT_CONTROL %s %s received paused=%s"):format(
            operation, id, tostring(engine.is_paused())))
        if operation == "pause" then
            running = false
            if gun then gun.stop() end
            if motion then motion:set_running(false) end
            if purchase then purchase:set_running(false) end
            if fleet then fleet:set_running(false) end
        end
        assert(control:submit("isolated-client", epoch, tonumber(id), operation))
    end
    assert(control:on_update())
    if running then assert(seat:tick()) end
    local helm_running = running and admitted and seat:ready()
    if purchase then
        if helm_running then assert(purchase:prepare_seat()) end
        purchase:set_running(helm_running)
        purchase:tick()
    end
    if fleet then
        fleet:set_running(helm_running)
        fleet:tick()
    end
    if motion then
        motion:set_running(helm_running)
        motion:tick()
    end
    if gun then
        if helm_running and not engine.is_paused() and X4LAN_AUTHORITY_SELECTED_SEAT == seat then
            gun.tick(seat, function(index) return motion:active_pilot_revision(index) end)
        else
            gun.stop()
        end
    end
end

local function update()
    local in_menu = engine.in_startmenu()
    if in_menu and not menu_seen then
        menu_seen = true
        DebugError("[X4LAN] AUTH_MENU_SESSION MENU_READY " .. config.nonce)
    elseif not in_menu then
        menu_seen = false
    end
    if phase == "participant" and in_menu then
        phase = "ended"
        connection_watch, pending_control = nil, nil
        assert(close_participant(), "Company participant cleanup failed")
        return
    end
    if phase == "ended" and in_menu then
        -- Wait for the companion to retire the previous descriptor before
        -- rearming the menu in a retained Lua context.
        if loadfile(DIR .. "ui/session_descriptor.lua") then return end
        data, barrier, inspect, status, seat, control, transport, motion = nil, nil, nil, nil, nil, nil, nil, nil
        marker_observed, marker_waiting, running, admitted = false, false, false, false
        phase, next_inspect, next_hello = "waiting", 0, 0
    end
    if not data then
        if in_menu then
            local now = GetCurRealTime()
            if now < next_descriptor then return end
            next_descriptor = now + 0.25
        elseif not engine.player_valid() then
            return
        end
        data = descriptor()
        if not data then return end
        verify_profile()
        barrier = assert(X4LAN_AUTHORITY_CLIENT_LOAD_BARRIER.new({
            enabled = true, ticket = data.ticket,
        }, engine, emit))
        if in_menu then
            engine.refresh()
            phase = "menu"
        else
            barrier.observe_pause()
            phase = "world"
        end
    end
    if phase == "menu" then
        assert(engine.in_startmenu())
        local available, refusal = engine.save_available(data.ticket.slot)
        assert(not refusal)
        if available then
            verify_profile()
            phase = "loading"
            assert(not barrier.begin())
        end
    elseif phase == "world" then
        observe()
    elseif phase == "participant" then
        assert(engine.player_valid() and not engine.in_startmenu())
        participant()
    end
end

SetScript("onUpdate", function()
    if not failed and not pcall(update) then fault() end
    if connection_watch and not pcall(update_connection_notice) and not connection_watch.notice_error then
        connection_watch.notice_error = true
        DebugError("[X4LAN] AUTH_CONNECTION_NOTICE display_failed")
    end
end)
