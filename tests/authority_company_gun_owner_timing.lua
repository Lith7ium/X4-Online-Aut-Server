-- Exercise the generated provider callback with an in-memory engine and clock.
local bridge_path, damage_path, mode = arg[1], arg[2], arg[3]
local enabled = mode == 'timed'
dofile(damage_path)
local damage = X4LAN_AUTHORITY_COMPANY_GUN_DAMAGE
local callback, clock, game_wall = nil, 0, 0
local ready, valid, fail_recovery, fail_bridge = false, false, false, false
local rows, errors, registrations, polls, updates = {}, {}, 0, 0, 0
local probe, synchronous_read
function DebugError(message)
    if message:match('^AUTH_COMPANY_GUN_OWNER_TIMING ') then
        rows[#rows + 1] = message
    else
        errors[#errors + 1] = message
    end
end
function SetScript(event, run)
    assert(event == 'onUpdate')
    registrations = registrations + 1
    callback = run
end
function X4LAN_AUTHORITY_RECOVERY_UPDATE()
    clock = clock + .125
    if fail_recovery then error('recovery failed', 0) end
end
function GetCurRealTime() return game_wall end
function GetSaveList() return {} end
function RegisterEvent() return true end

package.loaded.ffi = {cdef=function() end, C={
    IsPlayerValid=function() return valid end,
    IsGamePaused=function() return false end,
    IsSaveListLoadingComplete=function() return true end,
    ReloadSaveList=function() end,
}}
package.loadlib = function()
    return function()
        return {open=function()
            return {send=function() return true end, pending=function() return false end}
        end, monotonic=function() return clock end}
    end
end
X4LAN_AUTHORITY_X4_CONTROL_ENGINE = {
    new=function() return {game_time=function() return game_wall end} end,
    register_save_event=function() return true end,
}
X4LAN_AUTHORITY_LOCAL_CONTROL_BRIDGE = {new=function()
    return {update=function()
        updates = updates + 1
        clock = clock + .125
        if fail_bridge then error('bridge failed', 0) end
        return true
    end}
end}
X4LAN_TEST_REGISTRY = {ready=function() return ready end}
X4LAN_COMBAT_OBSERVER = {read_lua_health=function() end}
X4LAN_AUTHORITY_COMPANY_GUN_DAMAGE = {
    new_bridge_timing=damage.new_bridge_timing,
    new=function(_,_,_,_,_,_,ordered,timed,paired,npc,opposite,bridge_probe)
        assert(not ordered and timed == (mode ~= 'ordinary' or nil))
        if enabled then
            assert(paired == false and npc == false and opposite == false and bridge_probe)
        else
            assert(paired == nil and npc == nil and opposite == nil and bridge_probe == nil)
        end
        probe = bridge_probe
        return function()
            polls = polls + 1
            if probe then probe:dispatch(polls, clock) end
            clock = clock + .25
            if probe and synchronous_read then probe:readback(polls, clock) end
        end
    end,
}

dofile(bridge_path)
assert(registrations == 0, 'disabled bridge registered an engine callback')
X4LAN_CONFIG = {authority_world_bridge=true, test_profile='45841',
    authority_control_port=1, authority_control_lease='lease', authority_world_epoch='epoch'}
dofile(bridge_path)
assert(registrations == 1)
callback()
valid = true
callback()
game_wall = 4
callback()
assert(updates == 1 and polls == 0 and #rows == 0)
valid = false
clock = 5
callback()
assert(updates == 1 and polls == 0 and #rows == 0)
valid, ready = true, true
clock = 7
callback()
assert(updates == 2 and polls == 1)
if enabled then
    assert(#rows == 1 and rows[1]:find('previous_owner_entry_mono=5 previous_owner_exit_mono=5.125', 1, true))
    assert(rows[1]:find('owner_entry_mono=7 poll_entry_mono=7.25 poll_exit_mono=7.5 owner_exit_mono=7.5', 1, true))
    probe:readback(1, 8)
    assert(#rows == 2 and rows[2]:find('event=readback mono=8 owner_update=-', 1, true))
    assert(rows[2]:find('previous_owner_exit_mono=7.5 owner_updates_after_dispatch=0', 1, true))
else
    assert(#rows == 0)
end

synchronous_read = true
clock = 9
callback()
if enabled then
    assert(#rows == 4 and rows[3]:find('previous_poll_entry_mono=7.25 previous_poll_exit_mono=7.5', 1, true))
    assert(rows[4]:find('serial=2 event=readback mono=9.5 owner_update=', 1, true))
    assert(not rows[4]:find('owner_update=-', 1, true))
    assert(rows[4]:find('owner_entry_mono=9 owner_exit_mono=9.5', 1, true))
end
fail_recovery = true
local ok, err = pcall(callback)
assert(not ok and err == 'recovery failed' and updates == 3 and polls == 2)
fail_recovery, fail_bridge = false, true
callback()
assert(#errors == 1 and errors[1]:find('AUTH_WORLD_BRIDGE ERROR bridge failed', 1, true))
callback()
assert(#errors == 1 and updates == 4 and polls == 2 and registrations == 1)
assert(#rows == (enabled and 4 or 0))
