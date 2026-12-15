local gate_path = arg[2] or "src/authority/extensions/x4_authority_multiplayer_menu/ui/session_gate.lua"
local nonce = string.rep("a", 32)
local lease = string.rep("b", 32)
local marker = string.rep("c", 32)
local registry = string.rep("d", 32)
local registry_nonce = string.rep("e", 32)
local epoch = string.rep("f", 32)
local data = {
    menu_nonce = nonce, index = 2, participant_port = 47000, participant_lease = lease,
    ticket = {world_epoch = epoch, connection_handle = 1, baseline_id = 2, load_generation = 3,
              checkpoint_id = "checkpoint-" .. nonce, sha256 = string.rep("9", 64),
              attempt_id = string.rep("8", 32), slot = "save_009"},
    pinned = {run_id = marker, epoch = registry, nonce = registry_nonce, issued_count = 2,
              binding_bits = "11", operational_bits = "01"},
}
local windows_pve = arg[1] == "pve_windows" or (arg[1] and arg[1]:match("^invalid_pve_windows_") ~= nil)
local invalid_crossing = arg[1] and arg[1]:match("^invalid_crossing_") ~= nil
local company_travel = arg[1] == "company_travel" or arg[1] == "company_travel_windows"
local travel_menu = company_travel or arg[1] == "travel_menu" or arg[1] == "travel_menu_windows"
local travel_crossing = travel_menu or arg[1] == "travel_crossing" or arg[1] == "travel_crossing_windows"
local with_crossing = travel_crossing or arg[1] == "crossing" or arg[1] == "crossing_windows" or invalid_crossing
local invalid_company = arg[1] and arg[1]:match("^invalid_company_") ~= nil
local with_fleet = company_travel or invalid_company or arg[1] == "fleet" or arg[1] == "fleet_windows"
local with_purchase = with_fleet or arg[1] == "trade" or arg[1] == "undock"
if with_purchase then
    data.purchase = {epoch = registry, port = 47002, lease = string.rep("6", 32), index = 2, trade_view = true}
    if company_travel or arg[1] == "undock" or (arg[1] and arg[1]:match("^invalid_company_undock_")) then
        data.purchase.undock_nonce = string.rep("4", 32)
        data.purchase.undock_request = string.rep("5", 32)
        if arg[1] == "invalid_company_undock_missing" then data.purchase.undock_nonce = nil end
        if arg[1] == "invalid_company_undock_alias" then data.purchase.undock_request = data.purchase.lease end
        if arg[1] == "invalid_company_undock_token" then data.purchase.undock_request = "malformed" end
    end
    if with_fleet then
        data.purchase.sales = true
        data.fleet = {epoch = registry, port = 47003, lease = string.rep("7", 32), version = 2}
    end
    if arg[1] == "invalid_company_seat" then data.purchase.index = 1 end
    if arg[1] == "invalid_company_port" then data.purchase.port = data.participant_port end
    if arg[1] == "invalid_company_lease" then data.fleet.lease = data.purchase.lease end
    if arg[1] == "invalid_company_epoch" then data.fleet.epoch = epoch end
    if arg[1] == "invalid_company_view" then data.purchase.trade_view = nil end
    if arg[1] == "invalid_company_version" then data.fleet.version = 1 end
    if arg[1] == "invalid_company_fleet_only" then data.purchase = nil end
end
local windows_runtime = windows_pve or arg[1] == "fleet_windows" or arg[1] == "placement_windows" or arg[1] == "crossing_windows"
        or arg[1] == "disconnect_windows" or arg[1] == "options_windows"
        or arg[1] == "company_travel_windows" or arg[1] == "compensated_windows"
        or arg[1] == "travel_crossing_windows" or arg[1] == "travel_menu_windows" or arg[1] == "invalid_5000_windows"
local with_placement = travel_menu or arg[1] == "placement" or arg[1] == "placement_windows"
local invalid_placement = arg[1] and arg[1]:match("^invalid_placement_") ~= nil
local invalid_preview = arg[1] and arg[1]:match("^invalid_preview_") ~= nil
local with_preview = arg[1] == "shield_preview" or invalid_preview
local with_health = (with_preview and arg[1] ~= "invalid_preview_no_health") or arg[1] == "health" or arg[1] == "invalid_health" or arg[1] == "invalid_health_nonce" or
        (windows_pve and arg[1] ~= "invalid_pve_windows_no_health")
local target_component_trial = arg[1] == "target_component" or arg[1] == "invalid_target_component"
local invalid_pve = arg[1] and arg[1]:match("^invalid_pve_") ~= nil
local with_pve = arg[1] == "pve" or windows_pve or invalid_pve
local with_combat = company_travel or arg[1] == "fleet_windows" or with_pve or target_component_trial
        or arg[1] == "combat" or arg[1] == "invalid_combat"
        or arg[1] == "health" or arg[1] == "invalid_health_nonce"
        or (with_preview and arg[1] ~= "invalid_preview_no_combat")
local with_marker = arg[1] == "map_marker" or arg[1] == "invalid_marker"
local with_5000 = travel_crossing or arg[1] == "cockpit_flight_5000" or arg[1] == "invalid_5000_windows"
local compensated = arg[1] == "compensated" or arg[1] == "compensated_windows"
local with_flight = arg[1] == "cockpit_flight" or arg[1] == "invalid_flight" or with_5000
        or compensated or arg[1] == "invalid_compensation_value"
        or (with_crossing and arg[1] ~= "invalid_crossing_no_flight")
local with_cockpit = with_flight or arg[1] == "cockpit" or arg[1] == "map_marker" or with_combat or with_health
        or arg[1] == "invalid_compensation"
        or arg[1] == "invalid_5000" or with_placement or invalid_placement or with_crossing
local with_motion = arg[1] == "motion" or arg[1] == "invalid_visit" or with_cockpit or with_marker
if with_motion then
    data.motion = {port = 47001, lease = string.rep("1", 32), generation = string.rep("2", 32),
                   nonce = string.rep("3", 32), index = 2}
    if with_marker then data.motion.private_map_marker = true end
    if with_crossing then
        data.motion.private_cockpit_crossing = arg[1] ~= "invalid_crossing_false"
    end
    if with_placement or invalid_placement then
        data.motion.private_radar_contact, data.motion.private_radar_placement = true, true
        if arg[1] == "invalid_placement_flags" then data.motion.private_radar_contact = nil end
        if arg[1] == "invalid_placement_value" then data.motion.private_radar_placement = false end
    end
    if with_preview then data.motion.shield_preview_trial = arg[1] ~= "invalid_preview_false" end
    if with_health then data.motion.cockpit_health = true end
    if arg[1] == "invalid_health_nonce" or arg[1] == "invalid_pve_windows_health_nonce" then
        data.motion.nonce = registry_nonce
    end
    if arg[1] == "invalid_visit" then data.motion.sector_visit_trial = true end
    if compensated or arg[1] == "invalid_compensation" then data.motion.trial_arrival_compensation = true end
    if arg[1] == "invalid_compensation_value" then data.motion.trial_arrival_compensation = 1 end
    if with_flight then
        data.motion.cockpit_continuous_playback = true
        data.motion.cockpit_native_velocity = true
        data.motion.flight_trail_trial = true
        if travel_menu then data.motion.sector_visit_trial = true end
        if arg[1] == "invalid_flight" then data.motion.cockpit_native_velocity = false end
    end
    if with_cockpit then
        data.motion.cockpit_radar_playback = true
        data.motion.cockpit_max_pilots = 3
    end
    if arg[1] == "invalid_placement_no_radar" or arg[1] == "invalid_preview_no_radar" or arg[1] == "invalid_crossing_no_radar" then
        data.motion.cockpit_radar_playback, data.motion.cockpit_max_pilots = nil, nil
    end
    if with_5000 or arg[1] == "invalid_5000" then data.motion.trial_cockpit_native_velocity_5000 = true end
end
if with_combat then
    data.combat = {epoch = registry, index = 2, shield_burst = true}
    if arg[1] == "invalid_combat" then data.combat.index = 1 end
    if target_component_trial then data.combat.allow_target_component = true end
    if arg[1] == "invalid_target_component" then data.combat.allow_target_component = "true" end
    if with_pve or arg[1] == "invalid_preview_pve" then
        data.pinned.issued_count, data.pinned.binding_bits, data.pinned.operational_bits = 3, "111", "011"
        data.combat.pve_target_index = 3
        if arg[1] == "invalid_pve_string" then data.combat.pve_target_index = "3" end
        if arg[1] == "invalid_pve_fraction" then data.combat.pve_target_index = 2.5 end
        if arg[1] == "invalid_pve_boolean" then data.combat.pve_target_index = true end
        if arg[1] == "invalid_pve_own" or arg[1] == "invalid_pve_windows_own" then data.combat.pve_target_index = 2 end
        if arg[1] == "invalid_pve_bound" or arg[1] == "invalid_pve_windows_bound" then data.pinned.binding_bits = "110" end
        if arg[1] == "invalid_pve_offline" then data.pinned.operational_bits = "010" end
        if arg[1] == "invalid_pve_range" then data.combat.pve_target_index = 4 end
        if arg[1] == "invalid_pve_unknown" then data.combat.pve_target_scope = 3 end
        if arg[1] == "invalid_pve_pvp_mix" then data.combat.allow_target_component = true end
        if arg[1] == "invalid_pve_disabled" then data.combat.shield_burst = false end
        if arg[1] == "invalid_pve_no_radar" then
            data.motion.cockpit_radar_playback, data.motion.cockpit_max_pilots = nil, nil
        end
    end
end
if arg[3] then
    assert(with_placement or with_crossing)
    data = assert(loadfile(arg[3]))()
    nonce, lease, marker = data.menu_nonce, data.participant_lease, data.pinned.run_id
    registry, registry_nonce, epoch = data.pinned.epoch, data.pinned.nonce, data.ticket.world_epoch
end
local gun_bound, gun_ticks, gun_stops, gun_clears = false, 0, 0, 0
local seat_ready = true
local selected_seat
local motion_init, movement_samples = 0, 0
local motion_running, motion_closes = false, 0
local menu, paused, now = true, true, 0
local ready, descriptor_available, pause_requests = true, true, 0
local profile_id = windows_runtime and "45853" or nil
local expected_save_path = windows_runtime and "C:/Owned Test/Documents/Egosoft/X4/45853/save" or "/owned/45841/save"
local actual_save_path = windows_runtime and [[C:\Owned Test\Documents\Egosoft\X4\45853\save\]] or expected_save_path
local reads, refreshes, seat_admissions = 0, 0, 0
local logs, packets, incoming = {}, {}, {}
local notices, flight_status = {}, "joined"
local fail_receipt = false
local events, update
local engine = {
    in_startmenu = function() return menu end,
    player_valid = function() return not menu and ready end,
    refresh = function() refreshes = refreshes + 1 end,
    save_available = function(slot) return slot == "save_009" end,
    is_paused = function() return paused end,
    pause = function() pause_requests = pause_requests + 1; paused = true end,
    load = function(slot)
        assert(slot == "save_009")
        if arg[5] then
            local file = assert(io.open(arg[5], "rb"))
            local scene = file:read("*a")
            file:close()
            local marker = with_crossing and "__COCKPIT_CROSSING_NONCE__" or "__RADAR_CONTACT_ACTION_LEASE__"
            assert(scene:find(data.motion.nonce, 1, true) and not scene:find(marker, 1, true))
        end
        menu = false
    end,
}
local sock = {
    send = function(_, packet)
        if fail_receipt and packet:match("^RECEIPT|") then return false end
        packets[#packets + 1] = packet
        return true
    end,
    receive = function() return table.remove(incoming, 1) end,
    close = function() return true end,
}
local env
local company_sources = {}
local function company_source(settings, pinned, udp, pilot)
    assert(pinned.epoch == registry and type(udp.monotonic) == "function")
    local name = settings == data.purchase and "purchase" or "fleet"
    assert(data[name] == settings)
    if name == "purchase" then assert(pilot == selected_seat) end
    local source = {running = false}
    function source:prepare(chosen)
        assert(name == "fleet" and chosen == selected_seat)
        return true
    end
    function source:prepare_seat()
        assert(name == "purchase" and seat_admissions == 1 and seat_ready)
        return true
    end
    function source:set_running(value) self.running = value end
    function source:tick()
        assert(self.running == (seat_admissions == 1 and not paused and seat_ready))
        if self.running and name == "fleet" then assert(env.X4LAN_AUTHORITY_SELECTED_SEAT == selected_seat) end
    end
    function source:close()
        assert(not self.closed)
        self.closed = true
        return true
    end
    company_sources[name] = source
    return source
end
local function initialize()
    events = {}
    env = setmetatable({
        require = function(name)
            assert(name == "ffi")
            return {os = arg[1] == "invalid_crossing_platform" and "Other" or windows_runtime and "Windows" or "Linux",
                    C = {GetSaveFolderPath = function() return actual_save_path end,
                         ShowInfoLine = function(message, duration)
                             assert(duration == 5)
                             notices[#notices + 1] = message
                         end},
                    string = function(value) return value end, cdef = function() end}
        end,
        package = {loadlib = function(path, symbol)
            assert(symbol == "luaopen_x4lan_net")
            assert(path:match(windows_runtime and "x4lan_net_64%.dll$" or "x4lan_net%.so$"))
            return function()
                return {monotonic = function() return now end, open = function(address, port)
                    assert(address == "127.0.0.1" and port == 47000)
                    return sock
                end}
            end
        end},
        loadfile = function(path)
            if path:match("controller_config.lua$") then
                return function()
                    return {native_session = true, nonce = nonce, profile_id = profile_id, save_path = expected_save_path}
                end
            end
            assert(path:match("session_descriptor.lua$"))
            if not descriptor_available then return nil end
            return function() reads = reads + 1; return data end
        end,
        RegisterEvent = function(name, callback) events[name] = callback; return true end,
        AddUITriggeredEvent = function(screen, operation)
            assert(screen == "X4AuthorityCheckpointMarker" and operation == "Inspect")
            events["X4AuthorityCheckpointMarker.Inspected"](nil, marker)
            return true
        end,
        GetCurRealTime = function() return now end,
        X4AUTH_MENU_CONTROLLER = {flight_status = function()
            if flight_status then return flight_status, now end
        end},
        SetScript = function(name, callback) assert(name == "onUpdate"); update = callback end,
        DebugError = function(text) logs[#logs + 1] = text end,
        X4LAN_AUTHORITY_X4_CLIENT_LOAD_ENGINE = {new = function() return engine end},
        X4LAN_AUTHORITY_CLIENT_LOAD_BARRIER = assert(loadfile("src/authority/lua/client_load_barrier.lua"))(),
        X4LAN_AUTHORITY_CLIENT_REGISTRY_INSPECT = {new_x4 = function(pinned)
            assert(paused and pinned.nonce == registry_nonce)
            return {tick = function() return true end, ready = function() return paused end,
                    guard = function() return paused end}
        end},
        X4LAN_RECOVERY_REGISTRY_STATUS = {new = function(args)
            return {begin = function() return args.log("startup", args.expected) end,
                    tick = function() return true end, ready = function() return true end}
        end},
        X4LAN_AUTHORITY_CLIENT_SEAT = {new_x4 = function(_, index)
            assert(index == 2 and paused)
            local seat = {tick = function() return true end, admission_ready = function() return paused end,
                    ready = function() return seat_ready end}
            seat.admit = function()
                seat_admissions = seat_admissions + 1
                return true
            end
            selected_seat = seat
            return seat
        end},
        X4LAN_COMPANY_COCKPIT_HEALTH = {}, X4LAN_COMBAT_OBSERVER = {},
        X4LAN_COMPANY_COCKPIT_CROSSING = with_crossing and arg[1] ~= "invalid_crossing_assets"
            and (arg[4] and assert(loadfile(arg[4]))() or {}) or nil,
        X4LAN_COMPANY_RADAR_PLACEMENT = (not with_crossing and arg[4] and assert(loadfile(arg[4]))())
            or ((with_placement or invalid_placement) and arg[1] ~= "invalid_placement_assets" and {} or nil),
        X4LAN_REPLICA_MOTION_BINDING = assert(loadfile("src/authority/lua/replica_motion_binding.lua"))(),
        X4LAN_COMPANY_MOTION_SOURCE = {
            new_x4 = function(settings, save_path, pinned, udp, windows_profile, publisher_only, session_seat)
                assert(session_seat and session_seat == selected_seat)
                for _, key in ipairs({"cockpit_continuous_playback", "cockpit_native_velocity", "flight_trail_trial"}) do
                    assert((settings[key] == true) == with_flight)
                end
                assert(settings.trial_cockpit_native_velocity_5000 == (with_5000 and true or nil))
                assert(settings.trial_arrival_compensation == (compensated and true or nil))
                assert(settings.sector_visit_trial == (travel_menu and true or nil))
                assert(publisher_only == not with_cockpit)
                assert((settings.private_map_marker == true) == with_marker)
                assert((settings.private_radar_contact == true) == with_placement)
                assert((settings.private_radar_placement == true) == with_placement)
                assert((settings.cockpit_health == true) == with_health)
                assert(settings.private_cockpit_crossing == (with_crossing and true or nil))
                assert(settings == data.motion and pinned == data.pinned)
                if with_cockpit then
                    assert(settings.cockpit_radar_playback == true and settings.cockpit_max_pilots == 3)
                else
                    assert(settings.cockpit_radar_playback == nil and settings.cockpit_max_pilots == nil)
                end
                assert(save_path == expected_save_path and type(udp.monotonic) == "function")
                assert(windows_profile == profile_id)
                motion_init = motion_init + 1
                return {
                    active_pilot_revision = function(_, index) assert(index == 1); return 42 end,
                    set_running = function(_, running) motion_running = running end,
                    close = function()
                        motion_closes = motion_closes + 1
                        motion_running = false
                    end,
                    tick = function()
                        if motion_running then
                            assert(not paused and seat_admissions == 1)
                            movement_samples = movement_samples + 1
                        end
                    end,
                }
            end,
        },
        X4LAN_COMPANY_GUN_SOURCE = {
            bind_session = function(settings, join_nonce)
                assert(with_combat and not gun_bound and paused and seat_admissions == 0)
                assert(settings == data.combat and join_nonce == data.pinned.nonce)
                assert(settings.pve_target_index == (with_pve and 3 or nil))
                gun_bound = true
            end,
            tick = function(seat, revision)
                assert(gun_bound and not paused and seat_ready and seat == env.X4LAN_AUTHORITY_SELECTED_SEAT)
                assert(revision(1) == 42)
                gun_ticks = gun_ticks + 1
            end,
            stop = function() assert(gun_bound); gun_stops = gun_stops + 1 end,
            clear_session = function()
                assert(gun_bound)
                gun_bound, gun_clears = false, gun_clears + 1
            end,
        },
        X4LAN_COMPANY_PURCHASE_SOURCE = {new_x4 = company_source},
        X4LAN_COMPANY_FLEET_SOURCE = {new_x4 = company_source},
        X4LAN_AUTHORITY_X4_CONTROL_ENGINE = {new = function() return {} end},
        X4LAN_AUTHORITY_CONTROL_STATE = {new = function(cfg, _, emit)
            assert(cfg.world_epoch == epoch and cfg.recover_transient_pause)
            return {submit = function(_, owner, authority_epoch, id, operation)
                        assert(owner == "isolated-client" and authority_epoch == epoch)
                        if arg[1] == "delayed_pause" and id == 4 then return true end
                        paused = operation == "pause"
                        return emit({request_id = id, operation = operation, status = "confirmed"})
                    end,
                    on_update = function() return true end}
        end},
    }, {__index = _G})
    setfenv(assert(loadfile(gate_path)), env)()
end

if arg[1] == "early_pause" then
    descriptor_available = false
    initialize()
    update()
    assert(reads == 0 and pause_requests == 0)
    menu, ready, paused, descriptor_available = false, false, false, true
    now = 0.01
    update()
    assert(reads == 0 and pause_requests == 0 and next(events) == nil)
    ready = true
    now = 0.02
    update()
    assert(reads == 1 and pause_requests == 1 and paused and next(events) == nil)
    update()
    assert(logs[#logs]:find("AUTH_MARKER load INSPECTED ", 1, true))
    assert(pause_requests == 1)

    paused, actual_save_path = false, "/ordinary/profile/save"
    initialize()
    update()
    assert(pause_requests == 1 and not paused and next(events) == nil)
    assert(logs[#logs]:find("AUTH_DOWNLOAD_LOAD ERROR", 1, true))
    return
end

initialize()
update()
if invalid_pve or invalid_placement or invalid_preview or invalid_crossing or arg[1] == "invalid_target_component" or arg[1] == "invalid_combat" or arg[1] == "invalid_marker" or arg[1] == "invalid_flight"
        or arg[1] == "invalid_health" or arg[1] == "invalid_health_nonce" or arg[1] == "invalid_5000"
        or arg[1] == "invalid_compensation" or arg[1] == "invalid_compensation_value"
        or arg[1] == "invalid_5000_windows" or arg[1] == "invalid_visit" or invalid_company then
    assert(menu and reads == 1 and refreshes == 0 and not gun_bound and
           logs[#logs]:find("AUTH_DOWNLOAD_LOAD ERROR", 1, true))
    return
end
assert(reads == 1 and refreshes == 1 and not menu)
assert(logs[1]:find("AUTH_MENU_SESSION MENU_READY " .. nonce, 1, true))
assert(logs[2]:find("AUTH_DOWNLOAD_LOAD load_requested|", 1, true))
-- X4 discards the prior Lua state when the new world loads.
initialize()
now = now + 1
update()
assert(reads == 2 and refreshes == 1)
assert(logs[3]:find("AUTH_MARKER load INSPECTED ", 1, true))
update()
assert(logs[4]:find("AUTH_RECOVERY_REGISTRY ", 1, true))
assert(logs[5]:find("AUTH_DOWNLOAD_LOAD pause_observed|", 1, true))
assert(paused and seat_admissions == 0 and env.X4LAN_AUTHORITY_SELECTED_SEAT == nil)

if arg[1] and arg[1]:match("^options") then
    -- Run both real control modules against fake X4 APIs and stock-style menu calls.
    local game_time, pauses, resumes = 10, 0, 0
    local function pause() pauses = pauses + 1; paused = true end
    local function unpause() resumes = resumes + 1; paused = false end
    local ffi = env.require("ffi")
    ffi.C.IsPlayerValid, ffi.C.IsGamePaused = engine.player_valid, engine.is_paused
    ffi.C.GetCurrentGameTime = function() return game_time end
    env.require = function(name) assert(name == "ffi"); return ffi end
    env._G, env.Pause, env.Unpause = env, pause, unpause
    env.SaveGame, env.IsSavingPossible = function() error("unexpected save") end, function() return false end
    setfenv(assert(loadfile("src/authority/lua/x4_control_engine.lua")), env)()
    setfenv(assert(loadfile("src/authority/lua/control_state.lua")), env)()
    local options = {name = "OptionsMenu", isStartmenu = false}
    env.Menus = {{name = "MapMenu"}, options}
    options.onShowMenu = setfenv(function(page)
        options.paused = true
        Pause()
        return "visible", page
    end, env)
    options.cleanup = setfenv(function()
        if options.paused then Unpause(); options.paused = nil end
    end, env)
    local function open()
        local state, page = options.onShowMenu("settings")
        assert(state == "visible" and page == "settings")
        assert(env.Pause == pause and env.Unpause == unpause)
        assert(not options.paused and getfenv(options.cleanup) == env)
    end
    local function command(id, operation)
        incoming[1] = "CMD|" .. lease .. "|" .. epoch .. "|" .. id .. "|" .. operation
        update()
        now = now + 0.2
        if not paused then game_time = game_time + 0.2 end
        update()
        assert(packets[#packets] == "RECEIPT|" .. lease .. "|" .. epoch .. "|" .. id .. "|" .. operation .. "|confirmed")
    end
    update()
    assert(getfenv(options.onShowMenu) == env and paused and seat_admissions == 0)
    command(1, "resume")
    assert(seat_admissions == 1 and not paused)
    open()
    assert(not paused and pauses == 0)
    command(2, "pause")
    options.cleanup()
    assert(paused and pauses == 1 and resumes == 1, "closing ESC released a server pause")
    open()
    assert(paused and pauses == 1)
    command(3, "resume")
    options.cleanup()
    assert(not paused and resumes == 2, "ESC interfered with server resume")
    local expected = env
    if arg[1] == "options_disconnect" then
        flight_status, now = "disconnected", now + 1
    elseif arg[1] == "options_fault" then
        incoming[1] = "invalid control packet"
    else
        if arg[1] == "options_replaced" then
            expected = setmetatable({}, {__index = getfenv(options.onShowMenu)})
            setfenv(options.onShowMenu, expected)
        end
        menu = true
    end
    update()
    assert(getfenv(options.onShowMenu) == expected)
    menu = false
    options.onShowMenu("settings")
    assert(paused and pauses == 2)
    options.cleanup()
    assert(not paused and resumes == 3)
    return
end

update()
assert(packets[1] == "HELLO|" .. lease .. "|" .. epoch)
assert(motion_init == (with_motion and 1 or 0) and movement_samples == 0)
for id, operation in ipairs({"resume", "pause", "resume"}) do
    incoming[1] = "CMD|" .. lease .. "|" .. epoch .. "|" .. id .. "|" .. operation
    update()
    assert(packets[#packets] == "RECEIPT|" .. lease .. "|" .. epoch .. "|" .. id .. "|" .. operation .. "|confirmed")
    assert(motion_running == (with_motion and operation == "resume"))
    if with_purchase then assert(company_sources.purchase.running == (operation == "resume")) end
    if with_fleet then assert(company_sources.fleet.running == (operation == "resume")) end
    if with_motion then assert(movement_samples == (id < 3 and 1 or 2)) end
end
assert(seat_admissions == 1 and not paused)

if arg[1] == "delayed_pause" then
    incoming[1] = "CMD|" .. lease .. "|" .. epoch .. "|4|pause"
    update()
    now = now + 5.1
    update()
    assert(#notices == 1 and notices[1]:find("Waiting for multiplayer sync", 1, true))
    -- Simulate a hidden window. The companion ended the session while
    -- no X4 updates were available to display a message.
    flight_status, now = "disconnected", now + 32
    update()
    assert(notices[2]:find("disconnected", 1, true))
    assert(logs[#logs-1]:find("AUTH_CONNECTION_UPDATE_GAP seconds=32", 1, true))
    return
end

if arg[1] == "disconnect" or arg[1] == "disconnect_windows" or arg[1] == "receipt_failure" then
    assert(#notices == 0)
    if arg[1] == "receipt_failure" then
        fail_receipt = true
        incoming[1] = "CMD|" .. lease .. "|" .. epoch .. "|4|pause"
        now = now + 1
        update()
        assert(notices[1]:find("disconnected", 1, true))
        now = now + 4
        update()
        assert(#notices == 2, "fault handling disabled the warning")
        return
    end
    flight_status = nil
    now = now + 4
    update()
    assert(#notices == 0, "a missing heartbeat triggered an immediate warning")
    now = now + 1
    update()
    assert(notices[1]:find("unconfirmed", 1, true))
    flight_status = "joined"
    now = now + 1
    update()
    now = now + 6
    update()
    assert(#notices == 1, "warning continued after the companion recovered")
    flight_status = windows_runtime and "session_ended" or "disconnected"
    now = now + 0.3
    update()
    assert(notices[2]:find("disconnected", 1, true))
    flight_status = nil
    now = now + 1
    update()
    assert(#notices == 2, "repeated on every frame")
    now = now + 2
    update()
    assert(notices[3] == notices[2], "lost connection notice disappeared")
    menu = true
    now = now + 5
    update()
    assert(#notices == 3, "normal title return must stop cockpit notices")
    return
end

if with_combat then
    assert(gun_bound and gun_ticks == 2 and gun_stops > 0)
    seat_ready = false
    update()
    assert(gun_ticks == 2)
end
menu = true
update()
assert(not gun_bound and gun_clears == (with_combat and 1 or 0))
assert(env.X4LAN_AUTHORITY_SELECTED_SEAT == nil)
assert(not motion_running)
assert(motion_closes == (with_motion and 1 or 0))
if with_purchase then assert(company_sources.purchase.closed) end
if with_fleet then assert(company_sources.fleet.closed) end
assert(logs[#logs]:find("AUTH_MENU_SESSION MENU_READY " .. nonce, 1, true))
local count = #logs
update()
assert(#logs == count)

if with_combat then
    descriptor_available = false
    update()
    data.pinned.nonce = string.rep("0", 32)
    registry_nonce = data.pinned.nonce
    now = now + 1
    descriptor_available = true
    update()
    assert(not menu and refreshes == 2 and not gun_bound)
    seat_admissions, seat_ready, paused = 0, true, true
    initialize()
    update()
    update()
    update()
    assert(gun_bound and gun_ticks == 2)
    incoming[1] = "CMD|" .. lease .. "|" .. epoch .. "|1|resume"
    update()
    assert(gun_ticks == 3)
    incoming[1] = "invalid control packet"
    update()
    assert(not gun_bound and env.X4LAN_AUTHORITY_SELECTED_SEAT == nil)
    if with_purchase then assert(company_sources.purchase.closed and company_sources.fleet.closed) end
    assert(logs[#logs]:find("AUTH_DOWNLOAD_LOAD ERROR", 1, true))
end
