-- Replay real launcher loopback packets with an inspectable native setter.
local epoch, sector, prefix = ('a'):rep(32), 'sector_a', 'C|test|test|'
X4LAN_MOTION_BUFFER = dofile(_ROOT .. '/src/authority/lua/motion_buffer.lua')
dofile(_ROOT .. '/src/authority/lua/motion_playback.lua')
dofile(_ROOT .. '/src/authority/lua/company_hull_playback.lua')
local native = dofile(_ROOT .. '/src/authority/lua/company_hull_playback_x4.lua')
local cockpit = dofile(_ROOT .. '/src/authority/lua/company_cockpit_playback.lua')
local stream = dofile(_ROOT .. '/src/authority/lua/company_observer_stream.lua')

local now, fail_setter = 0, false
local packets, events, emitted, active = {}, {}, {}, {}
local slots = _THREE_CREDITS and {'cockpit', 'cockpit2', 'cockpit3'} or {'cockpit'}
local readers, adapters, hulls = {}, {}, {}
local clock = function() return now end
for offset, slot in ipairs(slots) do
    local index = offset + 1
    local code, actor = ('TGT-%03d'):format(index), 256 * index
    local observed = {epoch=epoch, sector_macro=sector, index=index,
                      actor=('0x%x'):format(actor), code=code}
    local hull = {position={x=10*(offset-1),y=0,z=0,yaw=0,pitch=0,roll=0}, writes=0, readbacks=0}
    hulls[slot] = hull
    local reader = {
        tick=function() return observed end,
        matches=function(_, ep, sec, idx, id, label)
            return ep==epoch and sec==sector and idx==index and id==observed.actor and label==code
        end,
        is_active_pilot=function() return active[index] == true end,
        close=function() end,
    }
    readers[slot] = reader
    adapters[slot] = native.new({enabled=true,pinned={epoch=epoch,issued_count=#slots+1},own_index=1,
        observer=reader,guard=function() return true end}, {
        cockpit=function() return {actor=1,sector=3,zone=4} end,
        target=function() return {actor=actor,sector=3,zone=4,sector_macro=sector,code=code} end,
        read=function() return hull.position end,
        destination_zone=function() return 4 end,
        write=function(written_actor, _, requested)
            assert(written_actor==actor)
            hull.writes = hull.writes + 1
            if _THREE_CREDITS then hull.pending = requested else hull.position = requested end
            return not fail_setter
        end,
    })
end
local options = {enabled=true,own_index=1,adapter=adapters.cockpit,continuous_playback=true,
    slot_names=slots,adapters=adapters,clock=clock,game=clock,paused=function() return false end,
    record=function(ev)
        if _THREE_CREDITS and (ev.kind=='readback' or ev.kind=='alignment_readback') then
            local hull = assert(hulls[ev.slot])
            hull.readbacks, hull.index, hull.code = hull.readbacks+1, ev.index, ev.code
        end
        return true
    end,
    fault=function() end,
    on_event=function(kind) events[kind]=(events[kind] or 0)+1 end}
local playback = _THREE_CREDITS and cockpit.new_multi(options) or cockpit.new(options)
readers.map = {tick=function() end,close=function() end}
local receiver = stream.new(readers, epoch,{
    send=function(_, packet)
        if _THREE_CREDITS then emitted[#emitted+1] = packet:sub(#prefix+1) end
        return true
    end,
    receive=function() return table.remove(packets,1) end,
},prefix,clock,playback,{
    set_pilot_roster=function(_, indices)
        active = {}
        for _, index in ipairs(indices) do active[index] = true end
        return true
    end,
})
return {
    rostered=function() return active[2] == true end,
    ingest=function(packet) packets[#packets+1] = prefix..packet end,
    step=function(at)
        now=at
        for _, hull in pairs(hulls) do
            if hull.pending then hull.position, hull.pending = hull.pending, nil end
        end
        receiver:tick(true)
    end,
    take_sent=function() return table.remove(emitted,1) end,
    hull=function(slot) return hulls[slot] end,
    writes=function() return hulls.cockpit.writes end,
    x=function() return hulls.cockpit.position.x end,
    event=function(kind) return events[kind] or 0 end,
    stats=function() return playback:stats() end,
    fail_setter=function() fail_setter=true end,
}
