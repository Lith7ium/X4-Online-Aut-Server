-- Drive the actual cockpit reader with a model of the local X4 component
-- queries. No ship movement or engine calls are available in this fixture.
local observer = dofile(_ROOT .. '/src/authority/lua/company_cockpit_observer.lua')
local epoch = ('a'):rep(32)
local pinned = {epoch = epoch, issued_count = 1078, nonce = ('f'):rep(32)}
local function yes() return true end
local function no() return false end
local function cockpit() return 11 end
local distance, visible, docked = 1593, true, false
local pilot, assigned, captain = 71, 71, 71
local engine = {
    IsPlayerValid = yes, IsGamePaused = no, IsValidComponent = yes,
    IsComponentClass = yes, IsComponentOperational = yes,
    GetPlayerControlledShipID = cockpit, GetPlayerOccupiedShipID = cockpit,
    GetPlayerContainerID = cockpit, GetContextByClass = function() return 22 end,
    GetObjectIDCode = function() return 'BBS-493' end,
    GetDistanceBetween = function() return distance end,
}
package.loaded.ffi = {C = engine, typeof = yes, cdef = yes, string = tostring}
Menus = {{name = 'MapMenu', shown = false}}
X4LAN_RESOLVE_STRING = {parse_hex = tonumber, actor_u64 = tonumber}
ConvertStringToLuaID, ConvertIDTo64Bit = tonumber, tonumber
function GetPlayerTarget() return nil end
function GetComponentData(ref, field)
    if ref == 11 and field == 'maxradarrange' then return 40000 end
    if ref == 22 and field == 'macro' then return 'sector_macro' end
    assert(ref == 42 and field == 'owner')
    return 'player', true, visible, false, docked, false, pilot, assigned, captain
end

local received, issued, now = nil, nil, 1
function RegisterEvent(_, callback) received = callback; return true end
function AddUITriggeredEvent(_, _, args) issued = args; return true end
local multi = observer.new_multi_x4(pinned, 1078, yes, {
    clock = function() return now end, observe_crewed_pilots = true, track_idle_pilots = true,
})
local reader = multi.readers.cockpit
assert(multi:set_pilot_roster({1077}))
local function observe(mode)
    now = now + 1
    issued = nil
    reader:tick()
    assert(issued.observe_crewed_pilots and issued.pilot1 == 1077)
    received(nil, issued.request_id .. '|' .. epoch .. '|MULTI|1|1077,0x2a,sector_macro,BBS-493,' .. mode)
    return reader:current()
end
assert(not observe('radar'))
assert(observe('crewed').observation_only)
assert(issued.track_idle_pilots)
assert(observe('idle:0x48').observation_only) -- captain changed between MD and UI
local idle = observe('idle:0x47')
assert(idle.idle_captain == 71 and not idle.observation_only)
assert(reader:matches_idle_captain(1077, 71))
now = now + .26
assert(reader:current() and not reader:matches_idle_captain(1077, 71))
assert(observe('idle:0x47').idle_captain == 71)
assert(multi:set_pilot_roster({}) and not reader:current())
assert(multi:set_pilot_roster({1077}))
assert(observe('idle:0x47').idle_captain == 71)
assert(observe('crewed').observation_only and not reader:matches_idle_captain(1077, 71))
pilot, assigned, captain = 72, 72, 72
assert(not reader:current()) -- The prior observation belonged to another captain.
assert(observe('crewed').observation_only)
assigned = 73
assert(not reader:current() and not observe('crewed'))
assigned, visible = 72, false
assert(not observe('crewed'))
visible, distance = true, 40001
assert(not observe('crewed'))
distance, docked = 1593, true
assert(not observe('crewed'))
docked, captain, assigned, pilot = false, nil, nil, nil
assert(not observe('crewed'))
assert(not observe('radar').observation_only)
