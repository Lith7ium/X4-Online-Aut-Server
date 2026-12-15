-- Exercise the local stream and callbacks with a simulated X4 radar and MD.
local stream_module = dofile('src/authority/lua/company_observer_stream.lua')
local sync_module = dofile('src/authority/lua/npc_shield_sync.lua')
local epoch, generation, lease = ('a'):rep(32), ('b'):rep(32), ('c'):rep(32)
local sector = 'cluster_06_sector001_macro'
local binding = {index=943, epoch=epoch, actor='0x12', code='MFQ-419', sector_macro=sector}
local now, visible, shield, hull = 10, true, 5750, 6400
local function clock() return now end
local radar = {
    tick=function() return visible and binding or nil end,
    close=function() end,
    matches=function(_, received_epoch, scope, index, actor, code)
        return visible and received_epoch == epoch and scope == sector and index == 943
            and actor == binding.actor and code == binding.code
    end,
    read_health=function() return table.concat({shield, 5750, hull, 6400}, '|') end,
    health_values=function() return shield, 5750, hull, 6400 end,
}
local incoming, outgoing, events, traces = {}, {}, {}, {}
local function new_stream()
    return stream_module.new({cockpit=radar, map={tick=function() end, close=function() end}}, epoch, {
        send=function(_, packet) outgoing[#outgoing + 1] = packet return true end,
        receive=function() return table.remove(incoming, 1) end,
    }, 'C|', clock)
end
local stream = new_stream()
local callback
local sync_options = {
    clock=clock, reader=radar, lease=lease, epoch=epoch, available=function() return true end,
    register=function(name, fn) assert(name == 'X4AuthorityNpcShieldSync.Result') callback=fn end,
    issue=function(screen, action, fields)
        assert(screen == 'X4AuthorityNpcShieldSync' and fields.lease == lease)
        events[#events + 1] = {action=action, fields=fields}
    end,
    trace=function(message) traces[#traces + 1] = message end,
}
stream:attach_npc_shield(sync_module.new(sync_options))
local function deliver(...)
    incoming[1] = 'C|' .. table.concat({...}, '|')
    stream:tick(true)
end
local function pose(sequence)
    deliver('REMOTE', 'cockpit', 1, epoch, 943, generation, sequence, sector, 1, 2, 3, 0, 0, 0, 2, 3, now)
    assert(outgoing[#outgoing]:match('^C|SEENHP|cockpit|'))
end
local function offer(sequence, value, slot)
    deliver('NPC_SHIELD', slot or 'cockpit', 1, epoch, 943, generation, sequence, sector, value, 5750, 6400, 6400)
end
local function respond(status, request)
    callback(nil, lease .. '|' .. (request or events[#events].fields.request) .. '|' .. status)
end
local function expect(action)
    assert(events[#events].action == action, events[#events].action)
    return events[#events].fields
end

offer(1, 5724)
pose(1)
offer(1, 5724, 'map')
offer(1, 0)
offer(2, 5724)
assert(#events == 0)
offer(1, 5724)
local first = expect('Prepare')
assert(first.shield == 5724 and first.actor == binding.actor and first.validity <= 0.25)
callback(nil, ('d'):rep(32) .. '|1|prepared')
respond('prepared', 2)
assert(#events == 1)
respond('prepared')
assert(expect('Apply').sequence == 1)
shield = 5724
respond('applied')
assert(traces[#traces]:match('confirmed .*local=5724'))
respond('prepared')
offer(1, 5724)
pose(2)
offer(2, 5724)
assert(#events == 2)

pose(3)
offer(3, 5750)
respond('prepared')
respond('applied') -- MD said applied, but the live getter still disagrees.
assert(traces[#traces]:match('readback_mismatch'))
pose(4)
offer(4, 5750)
respond('prepared')
shield = 5750
respond('applied')
assert(traces[#traces]:match('confirmed .*local=5750'))

pose(5)
offer(5, 5724)
now = now + 0.25
respond('prepared')
expect('Clear')
pose(6)
offer(6, 5724)
hull = 6399
respond('prepared')
expect('Clear')
hull = 6400
pose(7)
offer(7, 5724)
local obsolete = expect('Prepare').request
pose(8)
respond('prepared', obsolete)
expect('Clear')
offer(8, 5724)
deliver('END', 'cockpit', 1, epoch, 943, generation, sector)
respond('prepared')
expect('Clear')
pose(9)
offer(9, 5724)
visible = false
respond('prepared')
expect('Clear')
visible = true
pose(10)
offer(10, 5724)
stream:tick(false)
expect('Clear')
stream:close()
respond('prepared')
expect('Clear')

-- A shooting pilot must have a current trial roster and every receipt
-- for the same closed window. A later window invalidates a prepared write.
stream = new_stream()
local gun_window = 1
sync_options.shooter_window = function(scope, index, actor, confirmed)
    assert(scope == epoch and index == 943 and actor == binding.actor)
    local _, eligible = stream:active_pilot_revision(index)
    if eligible and confirmed == 17 then return gun_window end
end
stream:attach_npc_shield(sync_module.new(sync_options), 1073)
local function after_salvo(sequence, confirmed)
    pose(sequence)
    deliver('NPC_SHIELD', 'cockpit', 1, epoch, 943, generation, sequence, sector, 5724, 5750, 6400, 6400, confirmed)
end
local count = #events
after_salvo(11, 17)
deliver('ROSTER', epoch, 1)
pose(12)
offer(12, 5724)
after_salvo(13, 16)
assert(#events == count)
after_salvo(14, 17)
assert(expect('Prepare').gun_window == 1)
gun_window = 2
respond('prepared')
expect('Clear')
count = #events
deliver('ROSTER', epoch, 2, 943)
after_salvo(15, 17)
deliver('ROSTER', epoch, 3)
now = now + 3.1
after_salvo(16, 17)
assert(#events == count)
deliver('ROSTER', epoch, 4, 1074)
after_salvo(17, 17)
assert(expect('Prepare').gun_window == 2)
respond('prepared')
assert(expect('Apply').sequence == 17)
shield = 5724
respond('applied')
assert(traces[#traces]:match('confirmed .*local=5724'))
stream:close()

for _, invalid in ipairs({true, false, 943, 1075, '1073'}) do
    local trial = new_stream()
    assert(not pcall(trial.attach_npc_shield, trial, {}, invalid))
end
for _, own in ipairs({1073, 1074}) do
    local other = own == 1073 and 1074 or 1073
    stream = new_stream()
    stream:attach_npc_shield(sync_module.new(sync_options), own)
    local function eligible(index)
        local revision, fresh = stream:active_pilot_revision(index)
        assert(revision == nil)
        return fresh == true
    end
    deliver('ROSTER', epoch, 1)
    assert(eligible(943) and not eligible(944))
    deliver('ROSTER', epoch, 2, other)
    assert(eligible(943) and not eligible(other))
    now = now + 3
    assert(not eligible(943))
    deliver('ROSTER', epoch, 3, own)
    assert(not eligible(943))
    deliver('ROSTER', epoch, 4, 1075)
    assert(not eligible(943))
    deliver('ROSTER', epoch, 5, 943, other)
    assert(not eligible(943))
    deliver('ROSTER', epoch, 6, other, 1075)
    assert(not eligible(943))
    deliver('ROSTER', epoch, 7, other, other)
    assert(not eligible(943))
    stream:close()
end
