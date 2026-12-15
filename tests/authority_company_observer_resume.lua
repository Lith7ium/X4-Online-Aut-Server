-- A paused X4 instance may still deliver callbacks for the old cockpit.
local cockpit = dofile('src/authority/lua/company_cockpit_observer.lua')
local stream = dofile('src/authority/lua/company_observer_stream.lua')
local pin = {epoch=('a'):rep(32), nonce=('b'):rep(32), issued_count=4}

local function check_resume(multi)
    local now, own_actor, sector = 1, 10, 'sector_a'
    local issued, receive, verified = {}, nil, 0
    local function clock() return now end
    local engine = {
        clock=clock, register=function(fn) receive=fn; return true end,
        issue=function(request) issued[#issued+1]=request; return true end,
        probe=function()
            return {mode=multi and 'multi' or 'radar', own_actor=own_actor, own_sector=sector}
        end,
        parse_actor=tonumber,
        verify_radar_actor=function() verified=verified+1 end,
    }
    local readers
    if multi then
        readers = cockpit.new_multi(pin, 1, 3, engine).readers
    else
        readers = {cockpit=cockpit.new(pin, 1, engine)}
    end
    readers.map = {tick=function() end, close=function() end}
    local net = {send=function() return true end, receive=function() end}
    local owner = stream.new(readers, pin.epoch, net, 'C|resume|', clock)
    local function tick(enabled, count)
        now = now + .01
        owner:tick(enabled)
        assert(#issued == count, 'unexpected radar requests: '..#issued..' instead of '..count)
    end
    tick(true, 1)
    tick(false, 1)
    tick(false, 1)
    receive(nil, issued[1].request_id..'|'..pin.epoch..'|OBSERVED|2|0xc|sector_a|ABC-123|radar')
    assert(verified == 0, 'old observation reached native validation during pause')
    tick(true, 2)
    assert(issued[1].request_id ~= issued[2].request_id)
    receive(nil, issued[1].request_id..'|stale')
    tick(true, 2)
    sector = 'sector_b'
    tick(true, 3)
    own_actor = 11
    tick(true, 4)
    assert(issued[2].request_id ~= issued[3].request_id and issued[3].request_id ~= issued[4].request_id)
    owner:close()
end

check_resume(false)
check_resume(true)

-- A stop may need the identity of a reader shared by three tracks.
-- Do not dispose of that identity until every track has withdrawn.
local function check_withdrawal_order()
    local stopped, suspended = 0, false
    local readers = {map={tick=function() end}}
    for index, name in ipairs({'cockpit', 'cockpit2', 'cockpit3'}) do
        readers[name] = {
            tick=function()
                return {epoch=pin.epoch, sector_macro='sector_a', index=index+1,
                        actor='0x'..index, code='ABC-12'..index}
            end,
            suspend=function()
                assert(stopped == 3, 'a stop lost its target before withdrawal')
                suspended = true
            end,
        }
    end
    local playback = {
        view=function(_, binding)
            if not binding then
                assert(not suspended)
                stopped = stopped + 1
            end
        end,
        tick=function() end,
    }
    local net = {send=function() return true end, receive=function() end}
    local owner = stream.new(readers, pin.epoch, net, 'C|resume|', function() return 1 end, playback)
    owner:tick(true)
    owner:tick(false)
    assert(suspended and stopped == 3)
end

check_withdrawal_order()
