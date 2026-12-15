local callbacks, issued, diagnostics, update_diagnostics = {}, {}, {}, {}
function DebugError(value)
    if value:match('^AUTH_COMPANY_GUN_UPDATE_TIMING ') then
        update_diagnostics[#update_diagnostics + 1] = value
    else
        diagnostics[#diagnostics + 1] = value
    end
end
function RegisterEvent(name, callback)
    assert(not callbacks[name])
    callbacks[name] = callback
    return true
end
function AddUITriggeredEvent(screen, action, args)
    assert(screen == 'X4AuthorityCompanyGunDamage'
        and (action == 'Impact' or action == 'Health' or action == 'Group' or action == 'ShieldSalvo'
            or action == 'NpcShieldSalvo' or action == 'NpcShieldTail' or action == 'OppositeDirects'))
    args.action = action
    issued[#issued + 1] = args
    return true
end

dofile(arg[1])
local lease, generation, epoch = string.rep('a', 32), string.rep('b', 32), string.rep('c', 32)
local paused, now, input = true, 1, nil
local outputs, send_override = {}, nil
local receipt = {ok=true, shield=3.9999997019768, hull=6400, shieldmax=5750, hullmax=6400}
local own_health = {ok=true, owner='player', shield=100.25, hull=3500, shieldmax=2366, hullmax=3600}
local read_calls = 0
local tick = X4LAN_AUTHORITY_COMPANY_GUN_DAMAGE.new(lease, {
    pending=function() return input ~= nil end,
    receive=function()
        if type(input) == 'table' then
            local value = table.remove(input, 1)
            if #input == 0 then input = nil end
            return value
        end
        local value = input
        input = nil
        return value
    end,
    send=function(_, row)
        assert(#row <= 512)
        if send_override and not send_override(row) then return false end
        outputs[#outputs + 1] = row
        return true
    end,
}, function() return now end, function() return paused end, function(actor)
    if actor == '0x102' then
        read_calls = read_calls + 1
        return own_health
    end
    assert(actor == '0x103')
    return receipt
end, function() return 3.53 end, true)

local function identity(serial)
    return table.concat({lease, serial, generation, epoch, 1073, 1074}, '|')
end

local function input_for(serial, deadline)
    return 'GUN_IMPACT|' .. identity(serial) .. '|26|' .. deadline
end

local function received(name, value)
    callbacks['X4AuthorityCompanyGunDamage.' .. name](nil, value)
end

local function fixed_point(values)
    local chunks = {}
    for _, value in ipairs(values) do
        local block = math.floor(value / 67108864)
        local remainder = value - block * 67108864
        local whole = math.floor(remainder)
        local fraction = math.floor((remainder - whole) * 1048576)
        chunks[#chunks + 1] = string.format('%.0f,%.0f,%.0f,', block, whole, fraction)
    end
    return table.concat(chunks)
end

local function applied(serial, values, witness)
    received('Result', identity(serial) .. '|applied|0x102|0x103|0|' .. witness .. '|' .. fixed_point(values))
end

local function impact_numbers(output, serial)
    local prefix = 'GUN_RESULT|' .. identity(serial) .. '|applied|0x102|0x103|0|'
    assert(output:sub(1, #prefix) == prefix)
    local values = {}
    for value in (output:sub(#prefix + 1) .. '|'):gmatch('(.-)|') do
        values[#values + 1] = assert(tonumber(value))
    end
    return values
end

tick()
assert(#issued == 0 and #outputs == 1 and outputs[1] == 'GUN_HELLO|' .. lease)
input = input_for(1, 4)
tick()
assert(#issued == 0 and input ~= nil and #outputs == 1)
paused = false
tick()
assert(#issued == 1 and issued[1].serial == 1 and issued[1].amount == 26 and input == nil)
assert(#diagnostics == 0)
local witness = '3.51,3.52,30,6400,4,6400,5750,6400'
local native = {26, 29.9999997019768, 6400, receipt.shield, 6400, 5750, 6400}
applied(1, native, witness)
local confirmed = impact_numbers(outputs[2], 1)
assert(math.abs(confirmed[2] - native[2]) < 1e-6 and math.abs(confirmed[4] - native[4]) < 1e-6)
assert(confirmed[8] == receipt.shield and confirmed[9] == receipt.hull)
input = input_for(1, 4)
tick()
assert(#issued == 1 and #outputs == 2)

input = input_for(2, 4)
tick()
receipt.hull = 3590
applied(2, native, witness)
assert(#issued == 2 and outputs[3] == 'GUN_RESULT|' .. identity(2) .. '|unknown')
assert(#diagnostics == 1 and diagnostics[1]:find('reason=health_readback_mismatch', 1, true)
    and diagnostics[1]:find('lua_hull=3590', 1, true) and diagnostics[1]:find('elapsed_game_age=', 1, true))

input = input_for(3, 1)
tick()
assert(#issued == 2 and #outputs == 3)
input = input_for(3, 4)
tick()
received('Result', identity(3) .. '|refused|null|null|0|-|-')
assert(#issued == 3 and outputs[4] == 'GUN_RESULT|' .. identity(3) .. '|refused')

local function health_identity(serial)
    return table.concat({lease, serial, generation, epoch, 1073}, '|')
end

local function read_for(serial)
    return 'GUN_HEALTH|' .. health_identity(serial) .. '|2'
end

input = read_for(1)
tick()
assert(#issued == 4 and issued[4].action == 'Health' and issued[4].source == 1073 and issued[4].target == nil)
received('HealthResult', health_identity(2) .. '|registered|0x102')
assert(read_calls == 0 and #outputs == 4)
received('HealthResult', health_identity(1) .. '|registered|0x102')
assert(read_calls == 1 and outputs[5] == 'GUN_HEALTH_RESULT|' .. health_identity(1) ..
    '|observed|0x102|100.25|2366|3500|3600')

input = read_for(2)
tick()
own_health.owner = 'argon'
received('HealthResult', health_identity(2) .. '|registered|0x102')
assert(read_calls == 2 and outputs[6] == 'GUN_HEALTH_RESULT|' .. health_identity(2) .. '|refused')
own_health.owner = 'player'

input = read_for(3)
tick()
input = input_for(4, 4)
tick()
assert(#issued == 7 and issued[6].action == 'Health' and issued[7].action == 'Impact')
received('HealthResult', health_identity(3) .. '|registered|0x102')
assert(read_calls == 2 and #outputs == 6)
received('Result', identity(4) .. '|refused|null|null|0|-|-')
assert(outputs[7] == 'GUN_RESULT|' .. identity(4) .. '|refused')

input = {read_for(4), input_for(5, 4)}
tick()
assert(#issued == 8 and issued[8].action == 'Impact' and issued[8].serial == 5)
received('HealthResult', health_identity(4) .. '|registered|0x102')
assert(read_calls == 2 and #outputs == 7)

local limit = 9007199254740991
receipt.shield, receipt.shieldmax, receipt.hull, receipt.hullmax = 0, limit, limit - 22, limit
applied(5, {26, 4, limit, 0, limit - 22, limit, limit}, witness)
local high = impact_numbers(outputs[8], 5)
assert(high[4] == 0 and high[5] == limit - 22 and high[7] == limit and high[9] == limit - 22)

input = input_for(6, 4)
tick()
received('Result', identity(6) .. '|applied|0x102|0x103|0|' .. witness .. '|134217729,0,0,')
assert(outputs[9] == 'GUN_RESULT|' .. identity(6) .. '|unknown')


local function group_identity(serial)
    return table.concat({lease, serial, generation, epoch, 1073}, '|')
end

local function group_packet(serial, offset, count, deadline, rows)
    return table.concat({'GUN_GROUP', group_identity(serial), offset, count, deadline, rows}, '|')
end

local function shield_salvo_packet(serial, offset, count, rows)
    return (group_packet(serial, offset, count, 4, rows):gsub('^GUN_GROUP|', 'GUN_SHIELD_SALVO|'))
end

local function group_result(serial, row, shield_salvo)
    received(shield_salvo and 'ShieldSalvoResult' or 'GroupResult', group_identity(serial) .. '|' .. row)
end

local ordered = group_packet(7, 1, 3, 4, '1074,26|943,26|1074,26')
input = ordered
tick()
assert(#issued == 10 and issued[10].action == 'Group' and issued[10].count == 3
    and issued[10].target1 == 1074 and issued[10].target2 == 943 and issued[10].target3 == 1074
    and issued[10].amount1 == 26 and issued[10].amount2 == 26 and issued[10].amount3 == 26)
local function group_row(serial, ordinal, target, actor, hp, age, shield_salvo)
    local row = table.concat({'row', ordinal, target, age or '3.51', '0x104', actor, fixed_point(hp)}, '|')
    assert(#group_identity(serial) + 1 + #row <= 512)
    group_result(serial, row, shield_salvo)
end
receipt.shield, receipt.hull, receipt.shieldmax, receipt.hullmax = 0, 3578, 2366, 3600
own_health.shield, own_health.hull = 2340, 3600
group_row(7, 1, 1074, '0x103', {26,30,3600,4,3600,2366,3600})
group_row(7, 2, 943, '0x102', {26,2366,3600,2340,3600,2366,3600})
group_row(7, 3, 1074, '0x103', {26,4,3600,0,3578,2366,3600})
assert(#outputs == 9 and read_calls == 2)
group_result(7, 'complete')
local prefix = 'GUN_GROUP_RESULT|' .. group_identity(7) .. '|'
assert(outputs[10] == prefix
    .. 'row|1|1074|3.51|applied|0x104|0x103|0|26|30|3600|4|3600|2366|3600|0|3578|2366|3600\n'
    .. 'row|2|943|3.51|applied|0x104|0x102|0|26|2366|3600|2340|3600|2366|3600|2340|3600|2366|3600\n'
    .. 'row|3|1074|3.51|applied|0x104|0x103|0|26|4|3600|0|3578|2366|3600|0|3578|2366|3600')
assert(outputs[11] == prefix .. 'complete' and read_calls == 3)
input = {ordered, group_packet(7, 1, 3, 4, '943,26|1074,26|1074,26')}
tick()
assert(#issued == 10 and #outputs == 11)

local eight = ('1074,26|'):rep(7) .. '1074,26'
input = group_packet(8, 1, 9, 4, eight)
tick()
assert(#issued == 10)
input = group_packet(8, 9, 9, 4, '943,26')
tick()
assert(#issued == 11 and issued[11].target9 == 943)
group_row(8, 1, 1074, '0x103', {26,30,3600,4,3600,2366,3600})
group_result(8, 'complete')
assert(outputs[12] == 'GUN_GROUP_RESULT|' .. group_identity(8) .. '|unknown' and #outputs == 12)

input = group_packet(9, 1, 3, 4, '1074,26|943,26|1074,26')
tick()
group_result(9, 'refused')
assert(outputs[13] == 'GUN_GROUP_RESULT|' .. group_identity(9) .. '|refused' and #issued == 12)

-- Lethal single hit with post-wreck zero-maxima Lua readback (e.g. callback >7.8 ms after impact)
-- must confirm cleanly, and a follow-up hit on the registered wreck (non-null actor ids) must refuse.
input = input_for(10, 4)
tick()
receipt = {ok=true, shield=0, hull=0, shieldmax=0, hullmax=0}
received('Result', identity(10) .. '|applied|0x102|0x103|1|' .. witness .. '|'
    .. fixed_point({26, 0, 10, 0, 0, 5750, 6400}))
local wreck_confirmed = impact_numbers(outputs[14]:gsub('|1|', '|0|', 1), 10)
assert(outputs[14]:find('|applied|0x102|0x103|1|26|0|10|0|0|5750|6400|0|0|0|0$', 1) ~= nil)
assert(wreck_confirmed[8] == 0 and wreck_confirmed[9] == 0 and wreck_confirmed[10] == 0 and wreck_confirmed[11] == 0)

-- Second queued hit on the same registered wreck returns MD refused with resolved actor IDs.
input = input_for(11, 4)
tick()
received('Result', identity(11) .. '|refused|0x102|0x103|0|-|-')
assert(outputs[15] == 'GUN_RESULT|' .. identity(11) .. '|refused')

-- Non-lethal hit or partial zero maxima MUST still fail closed as unknown.
input = input_for(12, 4)
tick()
receipt = {ok=true, shield=0, hull=0, shieldmax=0, hullmax=0}
received('Result', identity(12) .. '|applied|0x102|0x103|0|' .. witness .. '|'
    .. fixed_point({26, 0, 100, 0, 74, 5750, 6400}))
assert(outputs[16] == 'GUN_RESULT|' .. identity(12) .. '|unknown')

input = input_for(13, 4)
tick()
receipt = {ok=true, shield=0, hull=0, shieldmax=5750, hullmax=0}
received('Result', identity(13) .. '|applied|0x102|0x103|1|' .. witness .. '|'
    .. fixed_point({26, 0, 10, 0, 0, 5750, 6400}))
assert(outputs[17] == 'GUN_RESULT|' .. identity(13) .. '|unknown')

receipt = {ok=true, shield=4, hull=3600, shieldmax=2366, hullmax=3600}
local function wire_row(ordinal, age)
    return 'row|' .. ordinal .. '|1074|' .. age .. '|applied|0x104|0x103|0|26|30|3600|4|3600|2366|3600|4|3600|2366|3600'
end
local function group_with_ages(serial, ages)
    input = group_packet(serial, 1, #ages, 4, ('1074,26|'):rep(#ages - 1) .. '1074,26')
    tick()
    for ordinal, age in ipairs(ages) do
        group_row(serial, ordinal, 1074, '0x103', {26,30,3600,4,3600,2366,3600}, age)
    end
    group_result(serial, 'complete')
end
local function group_prefix(serial)
    return 'GUN_GROUP_RESULT|' .. group_identity(serial) .. '|'
end

local first = #outputs
local base = group_prefix(14)
local padding = 512 - #base - #wire_row(1, '3.51') - 1 - #wire_row(2, '3.51')
local long_age = ('0'):rep(padding) .. '3.51'
group_with_ages(14, {long_age, '3.51', '3.51'})
assert(#outputs == first + 3 and #outputs[first + 1] == 512)
assert(outputs[first + 1] == base .. wire_row(1, long_age) .. '\n' .. wire_row(2, '3.51'))
assert(outputs[first + 2] == base .. wire_row(3, '3.51'))
assert(outputs[first + 3] == base .. 'complete')

local too_large_age = ('0'):rep(513 - #group_prefix(15) - #wire_row(1, '3.51')) .. '3.51'
first = #outputs
group_with_ages(15, {too_large_age})
assert(#outputs == first + 1 and outputs[first + 1] == group_prefix(15) .. 'unknown')

-- Exercise a partially sent group, including an interruption before the standalone complete.
for offset, failure in ipairs({'send', 'pause', 'deadline', 'complete_send'}) do
    local serial = 15 + offset
    base = group_prefix(serial)
    first = #outputs
    if failure == 'send' then
        send_override = function(row) return row ~= base .. wire_row(3, '3.51') end
    elseif failure == 'complete_send' then
        send_override = function(row) return row ~= base .. 'complete' end
    else
        local interrupt_on = failure == 'pause' and base .. wire_row(3, '3.51')
            or base .. wire_row(1, long_age) .. '\n' .. wire_row(2, '3.51')
        send_override = function(row)
            if row == interrupt_on then
                if failure == 'pause' then paused = true else now = 4 end
            end
            return true
        end
    end
    group_with_ages(serial, {long_age, '3.51', '3.51'})
    send_override, paused, now = nil, false, 1
    local expected_rows = (failure == 'pause' or failure == 'complete_send') and 2 or 1
    assert(#outputs == first + expected_rows + 1)
    assert(outputs[#outputs] == base .. 'unknown')
end

local prior_dispatches = #issued
input = shield_salvo_packet(20, 1, 2, '1074,26|1074,26')
tick()
assert(#issued == prior_dispatches)

-- The private trial uses the host monotonic clock for dispatches and getters.
assert(#update_diagnostics == 0)
callbacks, outputs, diagnostics, now = {}, {}, {}, 0.75
local receive_override
local npc_owner = 'antigone'
local npc_shield = 2340
local with_capture = X4LAN_AUTHORITY_COMPANY_GUN_DAMAGE.new(lease, {
    pending=function() return input ~= nil end,
    receive=function()
        if receive_override then receive_override() end
        local value = input
        input = nil
        return value
    end,
    send=function(_, row)
        assert(#row <= 512)
        outputs[#outputs + 1] = row
        return true
    end,
}, function() return now end, function() return paused end, function(actor)
    now = now + 0.125
    if actor == '0x102' then
        return {ok=true, owner=npc_owner, shield=npc_shield, hull=3600, shieldmax=2366, hullmax=3600}
    end
    assert(actor == '0x103')
    return {ok=true, shield=4, hull=3600, shieldmax=2366, hullmax=3600}
end, function()
    now = now + 0.125
    return 3.53
end, true, true, true, true)
with_capture()
now = 0.875
input = input_for(1, 4)
with_capture()
assert(#diagnostics == 1 and diagnostics[1] == 'AUTH_COMPANY_GUN_DISPATCH_TIME serial=1 count=1 mono=0.875')
now = 0.9375
with_capture()
now = 1
with_capture()
assert(#update_diagnostics == 0)
applied(1, {26,30,3600,4,3600,2366,3600}, '1')
local values = impact_numbers(outputs[#outputs], 1)
assert(#values == 12 and values[12] == 1.125 and now == 1.25)
assert(#update_diagnostics == 1 and update_diagnostics[1] ==
    'AUTH_COMPANY_GUN_UPDATE_TIMING serial=1 previous_update_mono=0.75 dispatch_update_mono=0.875'
    .. ' last_readback_mono=1.125 updates_after_dispatch=2')
input = group_packet(2, 1, 2, 4, '1074,26|943,26')
with_capture()
assert(#diagnostics == 2 and diagnostics[2] == 'AUTH_COMPANY_GUN_DISPATCH_TIME serial=2 count=2 mono=1.25')
group_row(2, 1, 1074, '0x103', {26,30,3600,4,3600,2366,3600})
group_row(2, 2, 943, '0x102', {26,2366,3600,2340,3600,2366,3600})
group_result(2, 'complete')
local bundled = outputs[#outputs - 1]
assert(bundled:match('row|1|1074|[^\n]+|1%.375\nrow|2|943|[^\n]+|1%.25$'))
assert(now == 1.5 and outputs[#outputs] == group_prefix(2) .. 'complete')
assert(#update_diagnostics == 2 and update_diagnostics[2] ==
    'AUTH_COMPANY_GUN_UPDATE_TIMING serial=2 previous_update_mono=1 dispatch_update_mono=1.25'
    .. ' last_readback_mono=1.375 updates_after_dispatch=0')

-- A legal legacy row at the packet limit still settles without an optional timestamp.
local limit_prefix = group_prefix(3)
local limit_age = ('0'):rep(512 - #limit_prefix - #wire_row(1, '3.51')) .. '3.51'
input = group_packet(3, 1, 1, 4, '1074,26')
with_capture()
group_row(3, 1, 1074, '0x103', {26,30,3600,4,3600,2366,3600}, limit_age)
group_result(3, 'complete')
local untimed = outputs[#outputs - 1]
assert(#untimed == 512 and untimed == limit_prefix .. wire_row(1, limit_age))
assert(outputs[#outputs] == limit_prefix .. 'complete')

input = group_packet(4, 1, 9, 4, eight)
with_capture()
assert(#diagnostics == 3)
input = group_packet(4, 9, 9, 4, '943,26')
with_capture()
assert(#diagnostics == 4 and diagnostics[4] == 'AUTH_COMPANY_GUN_DISPATCH_TIME serial=4 count=9 mono=1.625')
group_result(4, 'refused')

receive_override = function() now = nil end
input = input_for(5, 4)
with_capture()
receive_override, now = nil, 1.625
assert(#diagnostics == 4 and issued[#issued].action == 'Impact' and issued[#issued].serial == 5)
received('Result', identity(5) .. '|refused|null|null|0|-|-')

prior_dispatches = #issued
for _, bad in ipairs({
    shield_salvo_packet(6, 1, 1, '1074,26'),
    shield_salvo_packet(6, 1, 2, '1074,26|943,26'),
    shield_salvo_packet(6, 1, 2, '1074,26|1074,36'),
}) do
    input = bad
    with_capture()
    assert(#issued == prior_dispatches)
end
input = shield_salvo_packet(6, 1, 9, eight)
with_capture()
assert(#issued == prior_dispatches)
input = group_packet(6, 9, 9, 4, '1074,26')
with_capture()
assert(#issued == prior_dispatches)
input = shield_salvo_packet(6, 9, 9, '943,26')
with_capture()
assert(#issued == prior_dispatches)
input = shield_salvo_packet(6, 9, 9, '1074,26')
with_capture()
assert(#issued == prior_dispatches + 1 and issued[#issued].action == 'ShieldSalvo' and issued[#issued].count == 9)
assert(diagnostics[#diagnostics] == 'AUTH_COMPANY_GUN_DISPATCH_TIME serial=6 count=9 mono=1.625 mode=shield_salvo')
local previous_output = #outputs
group_result(6, 'refused')
assert(#outputs == previous_output)
group_result(6, 'refused', true)
assert(outputs[#outputs] == group_prefix(6) .. 'refused')

input = shield_salvo_packet(7, 1, 2, '1074,26|1074,26')
with_capture()
group_row(7, 1, 1074, '0x103', {26,56,3600,30,3600,2366,3600}, nil, true)
group_row(7, 2, 1074, '0x103', {26,30,3600,4,3600,2366,3600}, nil, true)
group_result(7, 'complete', true)
assert(outputs[#outputs] == group_prefix(7) .. 'complete')

input = shield_salvo_packet(8, 1, 2, '1074,26|1074,26')
with_capture()
group_row(8, 1, 1074, '0x103', {26,56,3600,30,3600,2366,3600}, nil, true)
group_row(8, 2, 1074, '0x103', {26,30,3600,4,3599,2366,3600}, nil, true)
assert(outputs[#outputs] == group_prefix(8) .. 'unknown')

local function npc_packet(serial, count, rows)
    return (group_packet(serial, 1, count, 4, rows):gsub('^GUN_GROUP|', 'GUN_NPC_SHIELD_SALVO|'))
end

local function npc_result(serial, row)
    received('NpcShieldSalvoResult', group_identity(serial) .. '|' .. row)
end

local function npc_tail_packet(serial, offset, count, rows)
    return (group_packet(serial, offset or 1, count or 1, 4, rows or '943,26')
        :gsub('^GUN_GROUP|', 'GUN_NPC_SHIELD_TAIL|'))
end

local function npc_tail_result(serial, row)
    received('NpcShieldTailResult', group_identity(serial) .. '|' .. row)
end

prior_dispatches = #issued
for _, bad in ipairs({
    npc_packet(9, 33, eight),
    npc_packet(9, 2, '943,26|1074,26'),
    npc_packet(9, 1, '943,25'),
}) do
    input = bad
    with_capture()
    assert(#issued == prior_dispatches)
end
input = npc_packet(9, 1, '943,26')
with_capture()
assert(#issued == prior_dispatches + 1 and issued[#issued].action == 'NpcShieldSalvo'
    and issued[#issued].target1 == 943 and issued[#issued].count == 1)
assert(diagnostics[#diagnostics]:match('serial=9 count=1 mono=[0-9.]+ mode=npc_shield_salvo$'))
previous_output = #outputs
group_result(9, 'refused', true)
assert(#outputs == previous_output)
local npc_row = 'row|1|943|3.51|0x104|0x102|' .. fixed_point({26,2366,3600,2340,3600,2366,3600})
npc_result(9, npc_row)
npc_result(9, 'complete')
assert(outputs[#outputs] == group_prefix(9) .. 'complete')

input = read_for(1)
with_capture()
assert(issued[#issued].action == 'Health')
input = npc_tail_packet(10)
with_capture()
local native_tail = issued[#issued]
assert(native_tail.action == 'NpcShieldTail' and native_tail.anchor_source == '0x104'
    and native_tail.anchor_target == '0x102' and native_tail.anchor_whole == 3600
    and native_tail.anchor_block == 0 and native_tail.anchor_fraction == 0)
previous_output = #outputs
received('HealthResult', health_identity(1) .. '|registered|0x102')
npc_result(10, 'refused')
assert(#outputs == previous_output)
npc_tail_result(10, 'refused')
assert(outputs[#outputs] == group_prefix(10) .. 'refused')

prior_dispatches = #issued
input = npc_tail_packet(11)
with_capture()
assert(#issued == prior_dispatches and outputs[#outputs] == group_prefix(11) .. 'refused')

input = npc_packet(12, 1, '943,26')
with_capture()
npc_owner = 'player'
npc_result(12, npc_row)
npc_result(12, 'complete')
assert(outputs[#outputs] == group_prefix(12) .. 'unknown')

npc_owner = 'antigone'
input = npc_packet(13, 1, '943,26')
with_capture()
npc_result(13, npc_row)
npc_result(13, 'complete')
assert(outputs[#outputs] == group_prefix(13) .. 'complete')
input = input_for(14, 4)
with_capture()
received('Result', identity(14) .. '|refused|null|null|0|-|-')
prior_dispatches = #issued
input = npc_tail_packet(15)
with_capture()
assert(#issued == prior_dispatches and outputs[#outputs] == group_prefix(15) .. 'refused')

local npc_eight = ('943,26|'):rep(7) .. '943,26'
input = npc_tail_packet(16, 1, 35, npc_eight)
with_capture()
assert(#issued == prior_dispatches and outputs[#outputs] == group_prefix(16) .. 'refused')

for _, bad in ipairs({
    npc_tail_packet(17, 1, 64, npc_eight),
    group_packet(17, 1, 35, 4, npc_eight),
    shield_salvo_packet(17, 1, 35, npc_eight),
    npc_packet(17, 35, npc_eight),
}) do
    input = bad
    with_capture()
    assert(#issued == prior_dispatches)
end

for n, count in ipairs({35, 63}) do
    local anchor_serial = 17 + (n - 1) * 2
    local tail_serial = anchor_serial + 1
    npc_shield = 2340
    input = npc_packet(anchor_serial, 1, '943,26')
    with_capture()
    npc_result(anchor_serial, npc_row)
    npc_result(anchor_serial, 'complete')
    assert(outputs[#outputs] == group_prefix(anchor_serial) .. 'complete')
    prior_dispatches = #issued
    for offset = 1, count, 8 do
        local chunk_size = math.min(count - offset + 1, 8)
        input = npc_tail_packet(tail_serial, offset, count, ('943,26|'):rep(chunk_size - 1) .. '943,26')
        with_capture()
        assert(#issued == prior_dispatches + (offset + 7 >= count and 1 or 0))
    end
    assert(issued[#issued].action == 'NpcShieldTail' and issued[#issued].count == count
        and issued[#issued]['target' .. count] == 943 and issued[#issued].anchor_source == '0x104')
    local first_output = #outputs + 1
    for position = 1, count do
        local hp = 2340 - 26 * position
        npc_tail_result(tail_serial, ('row|%d|943|3.51|0x104|0x102|'):format(position)
            .. fixed_point({26,hp + 26,3600,hp,3600,2366,3600}))
    end
    npc_shield = 2340 - 26 * count
    npc_tail_result(tail_serial, 'complete')
    assert(outputs[#outputs] == group_prefix(tail_serial) .. 'complete')
    local position = 0
    for i = first_output, #outputs - 1 do
        assert(outputs[i]:sub(1, #group_prefix(tail_serial)) == group_prefix(tail_serial))
        for matched in outputs[i]:gmatch('row|(%d+)|943|') do
            position = position + 1
            assert(tonumber(matched) == position)
        end
    end
    assert(position == count)
    assert(diagnostics[#diagnostics]:match('AUTH_COMPANY_GUN_TAIL_TIMING serial=' .. tail_serial
        .. ' count=' .. count .. ' first_row_s='))
end

prior_dispatches = #issued
input = npc_tail_packet(21, 1, 35, ('1074,26|'):rep(7) .. '1074,26')
with_capture()
assert(#issued == prior_dispatches and outputs[#outputs] == group_prefix(21) .. 'refused')

callbacks, outputs, diagnostics, now = {}, {}, {}, 1
local final_actors = {}
local reciprocal_tick = X4LAN_AUTHORITY_COMPANY_GUN_DAMAGE.new(lease, {
    pending=function() return input ~= nil end,
    receive=function() local value = input; input = nil; return value end,
    send=function(_, output) outputs[#outputs + 1] = output; return true end,
}, function() return now end, function() return false end, function(actor)
    final_actors[#final_actors + 1] = actor
    assert(actor == '0x102' or actor == '0x103')
    return {ok=true, owner='player', shield=actor == '0x102' and 24 or 4,
            hull=3600, shieldmax=2366, hullmax=3600}
end, function() return 5 end, true, true, false, false, true)
local reciprocal_result = callbacks['X4AuthorityCompanyGunDamage.OppositeDirectsResult']
local peer_generation = string.rep('d', 32)
local reciprocal_identity = table.concat({lease, '1', generation, epoch, '1073'}, '|')
local reciprocal_packet = 'GUN_OPPOSITE_DIRECTS|' .. reciprocal_identity .. '|' .. peer_generation .. '|1074|4'
prior_dispatches = #issued
input = reciprocal_packet
reciprocal_tick()
assert(#issued == prior_dispatches + 1 and issued[#issued].action == 'OppositeDirects')
assert(issued[#issued].source == 1073 and issued[#issued].peer == 1074
       and issued[#issued].peer_generation == peer_generation)
reciprocal_result(nil, reciprocal_identity .. '|row|1|1074|5|0x102|0x103|'
    .. fixed_point({26,30,3600,4,3600,2366,3600}))
reciprocal_result(nil, reciprocal_identity .. '|row|2|1073|5|0x103|0x102|'
    .. fixed_point({26,50,3600,24,3600,2366,3600}))
assert(#final_actors == 0)
reciprocal_result(nil, reciprocal_identity .. '|complete')
assert(#final_actors == 2 and final_actors[1] == '0x102' and final_actors[2] == '0x103')
assert(outputs[#outputs] == 'GUN_GROUP_RESULT|' .. reciprocal_identity .. '|complete')
input = reciprocal_packet
reciprocal_tick()
assert(#issued == prior_dispatches + 1)

-- Two protected tails share one MD cue. Each hit retains its FIFO row and
-- each actor gets one independent read after both directions have settled.
do
    local function packet(first, second)
        return 'GUN_OPPOSITE_BURSTS|' .. reciprocal_identity .. '|' .. peer_generation
            .. '|1074|4|' .. first .. '|' .. second
    end
    local prefix = 'GUN_GROUP_RESULT|' .. reciprocal_identity .. '|'
    local function start(first, second, disabled, fail_read)
        callbacks, outputs, diagnostics, now = {}, {}, {}, 1
        local reads = {}
        local pump = X4LAN_AUTHORITY_COMPANY_GUN_DAMAGE.new(lease, {
            pending=function() return input ~= nil end,
            receive=function() local value = input; input = nil; return value end,
            send=function(_, output)
                assert(#output <= 512)
                if output:sub(1, #prefix) == prefix then outputs[#outputs + 1] = output:sub(#prefix + 1) end
                return true
            end,
        }, function() return now end, function() return false end, function(actor)
            reads[#reads + 1] = actor
            assert(actor == '0x102' or actor == '0x103')
            return {ok=true, owner='player', hull=3600, shieldmax=2366, hullmax=3600,
                shield=1000 - 26 * (actor == '0x103' and first or second) + (actor == fail_read and 1 or 0)}
        end, function() return 5 end, true, true, disabled ~= 'salvos', false, disabled ~= 'directs', nil,
            disabled ~= 'bursts')
        input = packet(first, second)
        pump()
        return pump, reads
    end
    local function result(row)
        received('OppositeDirectsResult', reciprocal_identity .. '|' .. row)
    end
    local function hit(i, first, change)
        local before = 1000 - 26 * ((i <= first and i or i - first) - 1)
        local hp = {26, before, 3600, before - 26, 3600, 2366, 3600}
        local row = {'row', i, i <= first and 1074 or 1073, 5,
                     i <= first and '0x102' or '0x103', i <= first and '0x103' or '0x102'}
        if change then change(row, hp) end
        row[7] = fixed_point(hp)
        result(table.concat(row, '|'))
    end
    local initial = #issued
    for _, disabled in ipairs({'salvos', 'directs', 'bursts'}) do start(1, 1, disabled) end
    for _, bad in ipairs({'0','33','01','1.5','-1','1|1'}) do start(bad, 2); start(2, bad) end
    local check_packet = start(0, 0)
    for _, bad in ipairs({packet(1, 2):gsub(peer_generation, generation),
                          packet(1, 2):gsub('1074', '1073'), (packet(1, 2):gsub('|4|', '|1|'))}) do
        input = bad
        check_packet()
    end
    assert(#issued == initial)
    for _, counts in ipairs({{1,1}, {3,2}, {32,32}}) do
        local first, second = unpack(counts)
        local before = #issued
        local pump, reads = start(first, second)
        local args = issued[#issued]
        assert(#issued == before + 1 and args.action == 'OppositeDirects' and args.count == first + second)
        assert(args.first_count == first and args.second_count == second and args.peer_generation == peer_generation)
        assert(diagnostics[#diagnostics]:match('mode=opposite_bursts$'))
        for i = 1, first + second do hit(i, first) end
        assert(#reads == 0 and #outputs == 0)
        result('complete')
        assert(#reads == 2 and reads[1] == '0x102' and reads[2] == '0x103')
        assert(table.remove(outputs) == 'complete')
        local ordinal = 0
        for row in table.concat(outputs, '\n'):gmatch('[^\n]+') do
            ordinal = ordinal + 1
            local target = ordinal <= first and 1074 or 1073
            local actors = ordinal <= first and '0x102|0x103' or '0x103|0x102'
            assert(row:find('row|' .. ordinal .. '|' .. target .. '|5|applied|' .. actors .. '|0|26|', 1, true) == 1)
        end
        assert(ordinal == first + second)
        input = packet(first, second)
        pump()
        assert(#issued == before + 1)
    end
    for _, actor in ipairs({'0x102','0x103'}) do
        start(2, 2, nil, actor)
        for i = 1, 4 do hit(i, 2) end
        result('complete')
        assert(#outputs == 1 and outputs[1] == 'unknown')
    end
    for _, case in ipairs({
        {1, function(_, hp) hp[2], hp[4] = 52, 26 end}, -- would exhaust first shield
        {1, function(row) row[4] = '1e500' end},
        {2, function(_, hp) hp[2], hp[4] = 972, 946 end},
        {2, function(row) row[4] = 6 end},
        {3, function(row) row[5], row[6] = '0x102', '0x103' end},
        {3, function(_, hp) hp[5] = 3599 end},
        {4, function(_, hp) hp[2], hp[4] = 26, 0 end},
        {4, function(_, hp) hp[6] = 2300 end},
        {4, function(_, hp) hp[2], hp[4] = 975, 949 end},
    }) do
        local pump, reads = start(2, 2)
        for i = 1, case[1] - 1 do hit(i, 2) end
        hit(case[1], 2, case[2])
        result('refused')
        assert(#outputs == 1 and outputs[1] == 'unknown' and #reads == 0)
        local before = #issued
        input = packet(2, 2)
        pump()
        assert(#issued == before)
    end
    start(1, 2)
    result('refused')
    assert(outputs[1] == 'refused')
    start(1, 2)
    hit(1, 1)
    result('refused')
    assert(outputs[1] == 'unknown')
    local timeout = start(1, 2)
    now = 4
    timeout()
    result('refused')
    assert(#outputs == 1 and outputs[1] == 'unknown')
end

-- Two pilots can land direct hits on the same NPC before either tail arrives.
for _, shared in ipairs({false, true}) do
    callbacks, outputs, now, paused = {}, {}, 1, false
    local shield, serial = 2366, 0
    local pump = X4LAN_AUTHORITY_COMPANY_GUN_DAMAGE.new(lease, {
        pending=function() return input ~= nil end,
        receive=function() local value = input; input = nil; return value end,
        send=function(_, output) outputs[#outputs + 1] = output; return true end,
    }, function() return now end, function() return paused end, function(actor)
        assert(actor == '0x102')
        return {ok=true, owner='antigone', shield=shield, hull=3600, shieldmax=2366, hullmax=3600}
    end, function() return 3.53 end, true, true, true, true, false, nil, false, shared)
    local a = {index=1073, generation=generation, actor='0x104'}
    local b = {index=1074, generation=peer_generation, actor='0x105'}
    local function hit(pilot, tail, expected, changed_generation, changed_actor)
        serial = serial + 1
        local binding = table.concat({lease, serial, changed_generation or pilot.generation, epoch, pilot.index}, '|')
        local command = tail and 'GUN_NPC_SHIELD_TAIL' or 'GUN_NPC_SHIELD_SALVO'
        local action = tail and 'NpcShieldTail' or 'NpcShieldSalvo'
        local before = #issued
        input = command .. '|' .. binding .. '|1|1|4|943,26'
        pump()
        if expected == 'refused' then
            assert(#issued == before)
        else
            local args = issued[#issued]
            assert(#issued == before + 1 and args.action == action and args.source == pilot.index
                and args.generation == pilot.generation and args.target1 == 943)
            if tail then
                assert(args.anchor_source == pilot.actor and args.anchor_target == '0x102')
                local partner = pilot == a and b or a
                assert(args.partner_source == (shared and partner.actor or nil))
            end
            shield = shield - 26
            received(action .. 'Result', binding .. '|row|1|943|3.51|' .. (changed_actor or pilot.actor)
                .. '|0x102|' .. fixed_point({26,shield + 26,3600,shield,3600,2366,3600}))
            received(action .. 'Result', binding .. '|complete')
        end
        assert(outputs[#outputs] == 'GUN_GROUP_RESULT|' .. binding .. '|' .. (expected or 'complete'))
    end
    hit(a)
    hit(b)
    if shared then
        hit(a, true)
        hit(b, true)
        hit(a)
        hit(a, true, 'refused', string.rep('e', 32))
        hit(a, true, 'refused')
        hit(a)
        hit(a, true, 'unknown', nil, b.actor)
        hit(a)
        hit(b)
        paused = true
        pump()
        paused = false
        hit(a, true, 'refused')
        hit(b, true, 'refused')
    else
        hit(a, true, 'refused')
        hit(b)
        hit(b, true)
    end
end
