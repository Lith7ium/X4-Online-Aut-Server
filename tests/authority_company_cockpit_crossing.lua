local root='src/authority/lua/'
local bridge_module=dofile(root..'company_cockpit_crossing.lua')
local adapter_module=dofile(root..'company_hull_playback_x4.lua')
local epoch,generation,nonce=('a'):rep(32),('b'):rep(32),('c'):rep(32)
local binding={slot='cockpit',epoch=epoch,index=2,actor='0x12',code='BBS-493',sector_macro='sector_macro',generation=generation,serial=1}
local function pos(z) return {x=0,y=0,z=z,yaw=0,pitch=0,roll=0} end

local function fixture(crossing_disabled, trial_5000, use_native_receipts)
    local state={wall=100,game=10,z=0,zone='0x20',writes=0,restore=0,closed=0,messages={},pilot=true,revision=1,witnesses={},diagnostics={}}
    local function advance(dt)
        state.wall,state.game=state.wall+dt,state.game+dt
    end
    state.advance=advance
    local bridge=assert(bridge_module.new({enabled=true,nonce=nonce,trial_5000=trial_5000,clock=function() return state.wall end,
        game=function() return state.game end,witness=function(event,...)
            state.witnesses[event]={...}
        end,issue=function(op,args)
            state.messages[#state.messages+1]={op=op,args=args}
            return true
        end}))
    function state.deliver(op,status,zone,z,v,request)
        if type(v) == 'number' then
            v = ('0,0,%.6f|1,0,0|0,1,0|0,0,1'):format(v)
        end
        bridge:receive(('%d|%s|%s|%s'):format(request or 1,op,status,generation)
            .. (zone and ('|0x12|0x30|sector_macro|%s|%.6f|0,0,%.6f|%s'):format(zone,state.game,z,v) or ''))
    end
    local observer={
        matches=function() return state.visible ~= false end,
        cached_identity=function()
            if state.visible == false then return nil end
            return {index=2,actor='0x12',code=binding.code,sector_macro=binding.sector_macro},'radar',40000,101
        end,
        is_active_pilot=function() return state.pilot end,
        current_radar_range=function() return state.radius or 40000 end,
    }
    local velocity={
        apply=function() return true end,
        acknowledged_velocity=function(_,_,zone)
            if zone=='0x20' then return {x=0,y=0,z=state.approach_speed or 500,game_time=state.game,request=8} end
            return state.ack
        end,
        restore_crossing=function(_,_,v,from,to,request)
            state.restore=state.restore+1
            local expected = state.expected_restore_speed or state.approach_speed or 490
            assert(request == state.restore and math.abs(v.z - expected) < 1e-6)
            assert(from == ('0x%x'):format(31 + request) and to == ('0x%x'):format(32 + request))
            return 8 + request
        end,
        stop=function(_,anchor)
            state.closed=state.closed+1
            if state.verify_stop_anchor then return anchor() end
            return true
        end,
    }
    if use_native_receipts then
        local module = dofile(root..'company_cockpit_velocity.lua')
        state.commands = {}
        velocity = module.new({enabled=true, trial_5000=true, crossing=bridge,
            pinned={epoch=epoch,issued_count=3}, own_index=1, clock=function() return state.wall end,
            register=function(handler) state.receive = handler; return true end,
            issue=function(args) state.commands[#state.commands+1]=args; return true end})
        state.velocity = velocity
    end
    local engine={
        cockpit=function() return {actor='0x11',sector='0x30',zone='0x20'} end,
        target=function() return {actor=state.actor or '0x12',sector='0x30',sector_macro='sector_macro',
            zone=state.zone,code='BBS-493'} end,
        destination_zone=function(_,p)
            if state.second_boundary and p.z >= 40 then return '0x22' end
            return p.z < 10 and '0x20' or '0x21'
        end,
        native_text=function(id) return id end,
        game=function() return state.game end,
        read=function()
            if state.read_error then error('engine refused the pose getter') end
            return pos(state.z),state.wall,state.wall
        end,
        within_radar=function() return state.radar~=false end,
        write=function(_,_,p) state.writes=state.writes+1;state.z=p.z;return true end,
    }
    state.bridge=bridge
    state.adapter=adapter_module.new({enabled=true,pinned={epoch=epoch,issued_count=3},own_index=1,
        observer=observer,guard=function() return true end,velocity=velocity,
        crossing=not crossing_disabled and bridge or nil,
        read_clock=function() return state.wall end,
        active_revision=function() return state.revision,state.pilot end,
        crossing_note=function(event,index,actor,...)
            if event == 'retained' then state.retained = {...} end
            if event == 'restore_rejected' then state.rejected = {...} end
            if event ~= 'first_refusal' then return end
            assert(index==2 and actor=='0x12')
            local record={}
            for _,field in ipairs({...}) do
                local name,value=field:match('^(%a[%a_]*)=(.*)$')
                assert(name and not field:find(epoch,1,true) and not field:find(nonce,1,true)
                    and not field:find(generation,1,true))
                record[name]=value
            end
            state.diagnostics[#state.diagnostics+1]=record
        end},engine)
    state.session=assert(state.adapter:bind(binding))
    return state
end

local function ready()
    local f=fixture()
    assert(f.session:write(pos(9),pos(0),function() return true end,nil,true,pos(500)))
    assert(f.session:confirm_motion())
    assert(f.writes==1)
    return f
end

local function dispatch(f)
    local ok,_,why=f.session:write(pos(100),pos(9),function() return true end,nil,true,pos(500),false,nil,true)
    assert(ok==false and why=='pending_external' and f.writes==1 and #f.messages==1)
    local first=f.messages[1]
    assert(first.op=='Dispatch' and first.args.z==11 and first.args.nonce==nonce)
    assert(f.session:read()==nil and f.session:confirm_motion()==false)
end

-- A fast ship can pass the requested step before MD sees the event. Only
-- a dispatch at the sampled pose can establish the new reference point.
local function travel_approach(game_time)
    local f = fixture(false, true)
    if game_time then f.game = game_time end
    f.approach_speed = 3100
    assert(f.bridge.accepts_rate(pos(5000)) and not f.bridge.accepts_rate(pos(5000.01)))
    assert(f.session:write(pos(9),pos(0),function() return true end,nil,true,pos(3100)))
    assert(f.session:confirm_motion())
    local _,_,why = f.session:write(pos(100),pos(9),function() return true end,nil,true,pos(3100),false,nil,true)
    assert(why == 'pending_external', tostring(why))
    local args = f.messages[1].args
    assert(args.z == 11 and args.at_sample == 1 and args.game_time == f.game)
    assert(args.origin_z == 9 and args.rate_z == 3100)
    return f
end

do
    assert(not fixture().bridge.accepts_rate(pos(3100)))
    local f = travel_approach()
    f.advance(.008)
    f.zone, f.z = '0x21', 33.8
    f.deliver('Dispatch','dispatched_here','0x20',f.z,3100)
    assert(f.session:poll_crossing(true) == nil)
    assert(f.witnesses.dispatch_bounds[5] == 0)
    for i = 1, 2 do
        assert(#f.messages == i+1 and f.messages[i+1].op == 'Verify')
        f.advance(.008)
        f.z = f.z + 24.8
        f.deliver('Verify','read',f.zone,f.z,3100)
        assert(f.session:poll_crossing(true) == nil and f.restore == i-1)
    end
    f.ack = {x=0,y=0,z=3100,request=9,game_time=f.game}
    assert(f.session:poll_crossing(true) == nil)
    assert(f.session:poll_crossing(true) == true and f.session:read().z == f.z)
end

do
    local f = travel_approach()
    f.advance(.008)
    f.z = 33.8
    f.deliver('Dispatch','dispatched_here','0x20',f.z,3100)
    assert(f.session:poll_crossing(true) == nil and #f.messages == 2)
    f.advance(.007)
    f.zone = '0x21'
    f.deliver('Verify','read',f.zone,f.z,3100)
    assert(f.session:poll_crossing(true) == nil and #f.messages == 3)
    assert(f.witnesses.travel_entry[6] == true and f.witnesses.pair[1] == 1)
    f.advance(.007)
    f.z = f.z + 21.7
    f.deliver('Verify','read',f.zone,f.z,3100)
    assert(f.session:poll_crossing(true) == nil and f.restore == 1)
    assert(f.session:take_held_motion() == nil)
    f.advance(.007)
    f.z = f.z + 21.7
    f.ack = {x=0,y=0,z=3091,request=9,game_time=f.game}
    assert(f.session:poll_crossing(true) == nil and f.session:poll_crossing(true) == true)
    local held = assert(f.session:take_held_motion())
    assert(math.abs(held.z - 21.7) < 1e-6 and held.x == 0 and held.y == 0)
    assert(f.session:take_held_motion() == nil)
end

-- Measured outbound transition on Bazzite at 35 degrees. Translate
-- sector Z only. The MD timestamps are rounded to the nearest ms,
-- while the FFI clock can lead or trail them.
do
    local f = travel_approach(370.547076465)
    local origin = 108445.1328125
    local axes = '|0.819152,0,-0.573576|0,1,0|0.573576,0,0.819152'
    f.expected_restore_speed = 3089.6551612
    local function sample(op, age, game, md_z, native_z, velocity)
        local status = op == 'Dispatch' and 'dispatched_here' or 'read'
        f.zone = op == 'Dispatch' and '0x20' or '0x21'
        f.z = 9 + (native_z - origin)
        f.game = age
        f.deliver(op, status, f.zone, 9 + (md_z - origin), velocity .. axes)
        f.game = game
        assert(f.session:poll_crossing(true) == nil)
    end
    sample('Dispatch',370.555,370.555307940,108470.586,108470.5859375,'-1772.154,0,2530.898')
    sample('Verify',370.562,370.561875546,108470.586,108470.5859375,'-1778.087,0,2539.371')
    sample('Verify',370.570,370.569785102,108495.086,108495.0859375,'-1775.274,0,2535.354')
    assert(f.restore == 1 and f.witnesses.travel_entry[6] == true)
    f.game, f.z = 370.576187868, 9 + (108514.7421875 - origin)
    f.ack = {x=-.002534912, y=0, z=3080.810408336, request=9, game_time=370.576}
    assert(f.session:poll_crossing(true) == nil and f.session:poll_crossing(true) == true)
end

-- Two live clients after a cancelled join. The first destination update
-- holds the warp point. The two velocity readings then describe a small
-- forward loss. The final position below is synthetic, since the original
-- run rejected the receipt before it logged the position.
local function live_travel_restore(change)
    local f = travel_approach(464.834000990)
    local function point(z) return 9 + z - 108445.6796875 end
    local function sample(op, age, game, md_z, native_z, rate)
        f.z, f.game = point(native_z), age
        f.deliver(op, op == 'Dispatch' and 'dispatched_here' or 'read', f.zone, point(md_z), rate)
        f.game = game
        assert(f.session:poll_crossing(true) == nil)
    end
    f.expected_restore_speed = 3014.061
    sample('Dispatch',464.85,464.849643050,108493.055,108493.0546875,3014.061)
    f.zone, f.game = '0x21', 464.867087051
    local offset = change == 'no_hold' and 51.5 or 0
    f.z = f.z + offset
    assert(f.session:poll_crossing(true) == nil)
    sample('Verify',464.900,464.899533543,108591.172 + offset,108591.171875 + offset,3014.084)
    local rate = ({constant=3014.084, accelerating=3023.985, steep=3000})[change] or 3004.183
    local measured = change == 'turn' and '1,0,3004.183|1,0,0|0,1,0|0,0,1' or rate
    sample('Verify',464.916,464.915850424,108640.273 + offset,108640.2734375 + offset,measured)
    assert(f.restore == 1 and f.witnesses.travel_entry[6] == (change ~= 'no_hold'))
    f.game = change == 'late' and 464.942 or 464.931755665
    f.z = f.z + rate * (f.game - 464.915850424) + (change == 'position' and 6 or 0)
    f.ack = {x=0, y=0, z=2975.078, request=9, game_time=464.932}
    if change == 'late' then f.ack.game_time = 464.942 end
    if change == 'stale' then f.ack.game_time = 464.900 end
    if change == 'lateral' then f.ack.x = 5 end
    if change == 'wrong_loss' then f.ack.z = 2980 end
    if change == 'reverse' then f.ack.z = -2975.078 end
    local done, reason = f.session:poll_crossing(true)
    if not change then
        assert(done == nil, tostring(reason))
        assert(f.session:poll_crossing(true) and f.session:read().z == f.z)
        assert(f.witnesses.restore_decay and f.witnesses.restore_decay[3] < .5)
    else
        local expected = change == 'position' and 'crossing_restore_position_mismatch'
            or 'crossing_restore_velocity_mismatch'
        assert(done == false and reason == expected, change .. ': ' .. tostring(reason))
    end
    return f
end
live_travel_restore()
for _, change in ipairs({'no_hold','constant','accelerating','steep','turn','late','stale',
                         'lateral','wrong_loss','reverse','position'}) do
    live_travel_restore(change)
end

-- At 60 Hz the ship already had the right velocity in the new zone.
-- Do not invent a receipt or consume the source lease on partial proof.
local function verified_travel(first_rate, second_rate, command, receipt)
    local f = fixture(false, true, true)
    assert(f.session:write(pos(9),pos(0),function() return true end,nil,true,pos(command or 3100)))
    local issued = assert(f.commands[1])
    f.receive(nil, ('%d|set|%d|0x12|sector_macro|0x20|10|0,0,9|0,0,%f|1,0,0|0,1,0|0,0,1|0,0,%d'):format(
        issued.request,issued.lease,receipt or 3090.121222,issued.vz))
    assert(f.session:confirm_motion())
    local _,_,why = f.session:write(pos(100),pos(9),function() return true end,nil,true,pos(3100),false,nil,true)
    assert(why == 'pending_external')
    f.advance(.016)
    f.z = 58
    f.deliver('Dispatch','dispatched_here','0x20',f.z,3080.375)
    assert(f.session:poll_crossing(true) == nil)
    f.advance(.016)
    f.zone = '0x21'
    f.deliver('Verify','read',f.zone,f.z,first_rate)
    assert(f.session:poll_crossing(true) == nil and not f.retained and #f.commands == 1)
    assert(not f.velocity:acknowledged_velocity(binding,'0x21'))
    f.advance(.016)
    f.z = f.z + .016 * first_rate
    f.deliver('Verify','read',f.zone,f.z,second_rate)
    assert(f.session:poll_crossing(true) == nil)
    return f
end
do
    local f = verified_travel(3099.999,3090.231)
    assert(f.retained and #f.commands == 1 and f.retained[1] == f.commands[1].request)
    assert(f.session:poll_crossing(true) and not f.velocity:acknowledged_velocity(binding,'0x20'))
    local observed = assert(f.velocity:acknowledged_velocity(binding,'0x21'))
    assert(observed.request == f.commands[1].request and observed.z == 3090.231)
    assert(observed.crossing_request == 1 and math.abs(observed.game_time - f.game) < 1e-6)
    assert(not f.velocity:restore_crossing(binding,pos(3100),'0x21','0x22',1))
    assert(f.velocity:stats().may_be_moving)
    assert(f.velocity:stop(function() return {x=0,y=0,z=f.z,zone=f.zone} end))
    assert(#f.commands == 2 and f.commands[2].op == 'stop' and f.commands[2].zone == '0x21')
    assert(f.commands[2].lease == f.commands[1].lease and f.commands[2].request > observed.request)
end
for _, result in ipairs({
    verified_travel(3110,3090), -- first observation too far from ACK
    verified_travel(3100,3084), -- second too far from pilot
    verified_travel(3100,3090,3120), -- first too far from last command
    verified_travel(3100,3090,3100,3084), -- last ACK too far from first
}) do
    assert(not result.retained and #result.commands == 2 and result.commands[2].zone == '0x21')
    assert(not result.velocity:acknowledged_velocity(binding,'0x21'))
end

-- The first new update may show the destination parent at the exact
-- dispatch pose. A stale update or even a small drift is not that proof.
for _, case in ipairs({
    {held=true}, {drift=.11}, {old_zone=true}, {delay=.036}, {held=true, extra_distance=5.1},
}) do
    local f = travel_approach()
    f.advance(.008)
    f.z = 33.8
    f.deliver('Dispatch','dispatched_here','0x20',f.z,3100)
    assert(f.session:poll_crossing(true) == nil)
    f.advance(case.delay or .008)
    f.zone, f.z = case.old_zone and '0x20' or '0x21', f.z + (case.drift or 0)
    assert(f.session:poll_crossing(true) == nil and f.messages[2].op == 'Verify')
    f.advance(.008)
    f.zone, f.z = '0x21', 33.8 + 24.8 + (case.extra_distance or 0)
    f.deliver('Verify','read',f.zone,f.z,3100)
    local result, reason = f.session:poll_crossing(true)
    if case.held and not case.extra_distance then
        assert(result == nil and f.witnesses.pair[1] == 1, tostring(reason))
    else
        assert(result == false and reason == 'crossing_position_mismatch', tostring(reason))
    end
    assert(f.restore == 0)
end

do
    local f = travel_approach()
    f.advance(.008)
    f.z = 33.8
    f.deliver('Dispatch','dispatched_here','0x20',f.z,3100)
    assert(f.session:poll_crossing(true) == nil and #f.messages == 2)
    f.deliver('Verify','pending')
    assert(f.session:poll_crossing(true) == nil and #f.messages == 2)
    assert(f.session:poll_crossing(true) == nil and #f.messages == 2)
    f.advance(.008)
    f.zone = '0x21'
    assert(f.session:poll_crossing(true) == nil and #f.messages == 3)
    f.deliver('Verify','read',f.zone,f.z,3100)
    assert(f.session:poll_crossing(true) == nil and #f.messages == 4)
    -- A later MD timestamp alone cannot make the same FFI update count twice.
    f.game = f.game + .001
    f.deliver('Verify','read',f.zone,f.z,3100)
    f.game = f.game - .001
    local result, reason = f.session:poll_crossing(true)
    assert(result == false and reason == 'crossing_ffi_stale' and f.restore == 0)
end

for _, case in ipairs({
    {dt=.008,z=33.8,status='dispatched',reason='crossing_receipt_mismatch'},
    {dt=.008,z=38.81,reason='crossing_dispatch_path_mismatch'},
    {dt=.036,z=120.6,reason='crossing_dispatch_stale'},
    {dt=.008,z=33.8,rate=-3100,reason='crossing_dispatch_direction_mismatch'},
    {dt=.008,z=33.8,rate=5001,reason='crossing_invalid_readback'},
}) do
    local f = travel_approach()
    f.advance(case.dt)
    f.deliver('Dispatch',case.status or 'dispatched_here','0x20',case.z,case.rate or 3100)
    local result, reason = f.session:poll_crossing(true)
    assert(result == false and reason == case.reason, tostring(reason))
    assert(f.restore == 0 and #f.messages == 1)
end

-- A ship turned across its path can move along sector +Z with local -X.
do
    local rotated = ready()
    dispatch(rotated)
    rotated.advance(.004)
    rotated.deliver('Dispatch', 'dispatched', '0x20', 9, '-490,0,0|0,0,-1|0,1,0|1,0,0')
    local result, reason = rotated.session:poll_crossing(true)
    assert(result == nil, tostring(reason))
    local rate = rotated.witnesses.dispatch
    assert(rate[5] == 0 and rate[6] == 0 and rate[7] == 490)

    -- Both later samples have new orientations. Each still moves at +500 m/s.
    rotated.zone, rotated.z = '0x21', 11
    for i, sample in ipairs({
        '300,0,400|0.8,0,0.6|0,1,0|-0.6,0,0.8',
        '0,-400,300|1,0,0|0,0.6,-0.8|0,0.8,0.6',
    }) do
        rotated.advance(.006)
        rotated.z = rotated.z + 3
        assert(rotated.session:poll_crossing(true) == nil and rotated.messages[i+1].op == 'Verify')
        rotated.advance(.008)
        rotated.z = rotated.z + 4
        rotated.deliver('Verify', 'read', rotated.zone, rotated.z, sample)
        assert(rotated.session:poll_crossing(true) == nil and rotated.restore == i-1)
        local pair = rotated.witnesses.pair
        assert(pair[1] == i and pair[10] == 0 and pair[11] == 0 and pair[12] == 500)
    end
end

for _, bad in ipairs({
    '0,0,490',                        -- legacy receipt without basis
    '0,0,490|1,0,0|0,1,0|',          -- missing axis
    '0,0,490|1e400,0,0|0,1,0|0,0,1', -- nonfinite
    '0,0,490|2,0,0|0,1,0|0,0,1',     -- scaled axis
    '0,0,490|1,0,0|1,0,0|0,0,1',     -- collinear
    '0,0,490|-1,0,0|0,1,0|0,0,1',    -- reflection
}) do
    local invalid = ready()
    dispatch(invalid)
    invalid.advance(.004)
    invalid.deliver('Dispatch', 'dispatched', '0x20', 9, bad)
    local result, reason = invalid.session:poll_crossing(true)
    local expected = bad == '0,0,490' and 'crossing_receipt_mismatch' or 'crossing_invalid_readback'
    assert(result == false and reason == expected, tostring(reason))
    assert(invalid.restore == 0 and invalid.writes == 1 and #invalid.messages == 1)
    assert(not invalid.bridge:begin({epoch=epoch, generation=generation}, function() error('unsafe retry') end))
end

do
    local invalid = ready()
    dispatch(invalid)
    invalid.advance(.004)
    invalid.deliver('Dispatch', 'dispatched', '0x20', 9, 490)
    assert(invalid.session:poll_crossing(true) == nil)
    invalid.advance(.006)
    invalid.zone, invalid.z = '0x21', 14
    assert(invalid.session:poll_crossing(true) == nil and invalid.messages[2].op == 'Verify')
    invalid.advance(.008)
    invalid.z = 18
    invalid.deliver('Verify', 'read', invalid.zone, invalid.z, '0,0,500|1,0,0|0,1,0|0,0,0')
    local result, reason = invalid.session:poll_crossing(true)
    assert(result == false and reason == 'crossing_invalid_readback' and invalid.restore == 0)
end

local f=ready()
dispatch(f)
f.advance(.004)
f.deliver('Dispatch','dispatched','0x20',9,490)
assert(f.session:poll_crossing(true)==nil)
assert(#f.messages==1)
f.advance(.006)
f.zone,f.z='0x21',13.94
assert(f.session:guard()) -- a new, fresh snapshot can still enter the buffer
assert(f.session:poll_crossing(true)==nil and f.messages[2].op=='Verify')
f.advance(.008)
f.z=17.86
f.deliver('Verify','read','0x21',17.86,500)
assert(f.session:poll_crossing(true)==nil and f.restore==0)
f.advance(.006)
assert(f.session:poll_crossing(true)==nil and f.messages[3].op=='Verify')
f.advance(.008)
f.z=24.86
f.deliver('Verify','read','0x21',24.86,500)
assert(f.session:poll_crossing(true)==nil and f.restore==1 and f.writes==1)
assert(not f.bridge:begin({epoch=epoch, generation=generation}, function() error('still restoring') end))
assert(f.session:poll_crossing(true)==nil and f.restore==1 and f.writes==1)
f.advance(.010)
f.z=29.86
f.ack={x=0,y=0,z=487,game_time=f.game,request=9}
assert(f.session:poll_crossing(true)==nil)
assert(f.session:poll_crossing(true)==true and f.session:read().z==29.86)
assert(f.session:write(pos(31),pos(29.86),function() return true end,nil,true,pos(490)))
assert(f.writes==2)

-- A new boundary after confirmed restoration gets a new ticket. Even an
-- otherwise identical delayed message from the first warp is irrelevant.
do
    f.advance((39 - f.z) / 490)
    f.second_boundary, f.z = true, 39
    local ok, _, reason = f.session:write(pos(60), pos(39), function() return true end,
        nil, true, pos(490), false, nil, true)
    assert(not ok and reason == 'pending_external' and f.messages[4].args.request == 2)
    f.advance(.004)
    f.deliver('Dispatch', 'refused', nil, nil, nil, 1)
    f.deliver('Dispatch', 'dispatched', '0x21', 39, 490, 2)
    assert(f.session:poll_crossing(true) == nil)
    f.zone, f.z = '0x22', 41
    for read_number = 1, 2 do
        f.advance(.006)
        f.z = f.z + .006 * 490
        assert(f.session:poll_crossing(true) == nil)
        assert(f.messages[4 + read_number].args.request == 2)
        f.advance(.008)
        f.z = f.z + .008 * 490
        f.deliver('Verify', 'refused', nil, nil, nil, 1)
        f.deliver('Verify', 'read', '0x22', f.z, 490, 2)
        assert(f.session:poll_crossing(true) == nil and f.restore == read_number)
    end
    f.advance(.005)
    f.z = f.z + .005 * 490
    -- Request 9 belongs to the first restoration. Even a fresh receipt
    -- with the expected speed cannot stand in for request 10.
    f.ack = {x=0, y=0, z=490, game_time=f.game, request=9}
    assert(f.session:poll_crossing(true) == nil)
    assert(not f.bridge:begin({epoch=epoch, generation=generation}, function() error('still restoring') end))
    f.advance(.005)
    f.z = f.z + .005 * 490
    f.ack = {x=0, y=0, z=490, game_time=f.game, request=10}
    assert(f.session:poll_crossing(true) == nil)
    assert(f.session:poll_crossing(true) and f.session:read().z == f.z)
    assert(f.restore == 2 and f.writes == 2 and #f.messages == 6)
end

for _,failure in ipairs({'freshness','third_zone','timeout','cancellation','wrong_actor','radar','roster_revision'}) do
    local g=ready()
    dispatch(g)
    if failure=='third_zone' then g.zone='0x22' end
    if failure=='timeout' then g.advance(.8) end
    if failure=='wrong_actor' then g.actor='0x13' end
    if failure=='radar' then g.radar=false end
    if failure=='roster_revision' then g.revision=2 end
    if failure=='cancellation' then
        assert(g.session:close()==false)
    else
        assert(g.session:poll_crossing(failure~='freshness')==false,failure)
        assert(g.session:close()==false)
    end
    assert(g.writes==1 and g.closed==0 and g.restore==0 and #g.messages==1)
    assert(not g.bridge:begin({epoch=epoch, generation=generation}, function() error('uncertain crossing') end))
    assert(g.adapter:bind(binding)==nil)
end

local near=ready()
near.z=4
local ok,_,why=near.session:write(pos(100),pos(4),function() return true end,nil,true,pos(500),false,nil,true)
assert(ok==false and why=='not_dispatched' and #near.messages==0 and near.writes==1)

-- Distinguish the failed crossing/read from the later cleanup anchor error.
do
    local record=assert(near.diagnostics[1])
    assert(record.reason=='crossing_short_step_zone')
    assert(record.observed_parent=='0x20' and record.destination=='0x21' and record.short_destination=='0x20')
    assert(record.requested=='0.000000,0.000000,100.000000' and record.measured=='0.000000,0.000000,4.000000')
    assert(record.observer_mode=='radar' and tonumber(record.active_revision)==1 and tonumber(record.radar_m)==40000)
    near.visible,near.verify_stop_anchor=false,true
    assert(not near.session:guard())
    local closed,reason=near.session:close()
    assert(not closed and reason=='anchor_observer_mismatch' and #near.diagnostics==1)
    assert(near.diagnostics[1].reason=='crossing_short_step_zone')
end

do
    local lost=ready()
    lost.visible,lost.verify_stop_anchor=false,true
    assert(lost.session:read(true)==nil)
    local closed,reason=lost.session:close()
    assert(not closed and reason=='anchor_observer_mismatch')
    assert(#lost.diagnostics==1 and lost.diagnostics[1].reason=='observer_mismatch')
    assert(lost.diagnostics[1].observer_actor=='-' and lost.diagnostics[1].observed_parent=='0x20')
end

do
    local rejected=ready()
    rejected.radar=false
    local ok,_,detail=rejected.session:write(pos(100),pos(9),function() return true end,nil,true,pos(500),false,nil,true)
    assert(not ok and detail=='not_dispatched' and #rejected.messages==0)
    local record=assert(rejected.diagnostics[1])
    assert(record.reason=='crossing_live_radar_range' and tonumber(record.ack_request)==8)
    assert(tonumber(record.ack_game)==10 and tonumber(record.admission_elapsed)==0)
end

do
    local failed=ready()
    failed.read_error=true
    assert(not pcall(failed.session.read,failed.session,true))
    assert(#failed.diagnostics==1 and failed.diagnostics[1].reason=='native_position_read_exception')
    local ordinary=fixture(true)
    ordinary.visible=false
    assert(not ordinary.session:guard() and #ordinary.diagnostics==0)
end

-- The first requested point resolves to the current zone, but the ship
-- is already beyond the boundary and X4 still reports its old parent.
for _, disabled in ipairs({true, false}) do
    local fresh = fixture(disabled)
    fresh.z = 11
    local ok, _, reason = fresh.session:write(pos(9), pos(11), function() return true end,
        nil, true, pos(154), false, nil, true)
    assert(not ok and reason == 'not_dispatched' and fresh.writes == 0 and #fresh.messages == 0)
    fresh.z = 8
    assert(fresh.session:write(pos(9), pos(8), function() return true end, nil, true, pos(154)))
    assert(fresh.writes == 1)
end

-- Slow approach at a zone boundary, including both independent
-- destination reads and the separate velocity acknowledgment. Opting
-- into high speeds must not change the dispatch point for these ships.
for _, scenario in ipairs({{}, {timeout=true}, {trial_5000=true}, {speed_error=16}, {clock_error=.006}}) do
    local slow = fixture(false, scenario.trial_5000)
    slow.approach_speed = 154
    local rate = pos(slow.approach_speed)
    assert(slow.session:write(pos(9), pos(0), function() return true end, nil, true, rate))
    assert(slow.session:confirm_motion())
    local ok, _, reason = slow.session:write(pos(12), pos(9), function() return true end,
        nil, true, rate, false, nil, true)
    assert(not ok and reason == 'pending_external' and slow.messages[1].args.z == 11)
    assert(slow.messages[1].args.at_sample == 0 and slow.messages[1].args.game_time == nil)
    slow.advance(.004)
    slow.deliver('Dispatch', 'dispatched', '0x20', 9, rate.z)
    assert(slow.session:poll_crossing(true) == nil)
    slow.zone, slow.z = '0x21', 11
    for read_number = 1, 2 do
        slow.advance(.006)
        slow.z = slow.z + rate.z * .006
        assert(slow.session:poll_crossing(true) == nil and slow.messages[1 + read_number].op == 'Verify')
        slow.advance(.008)
        slow.z = slow.z + rate.z * .008
        slow.deliver('Verify', 'read', '0x21', slow.z, rate.z)
        assert(slow.session:poll_crossing(true) == nil and slow.restore == read_number - 1)
    end
    if scenario.timeout then
        slow.advance(.21)
        assert(not slow.session:poll_crossing(true))
        assert(not slow.bridge:begin({epoch=epoch, generation=generation}, function() error('expired') end))
    elseif scenario.speed_error or scenario.clock_error then
        slow.advance(.01)
        slow.ack = {x=0, y=0, z=rate.z + (scenario.speed_error or 0),
                    game_time=slow.game + (scenario.clock_error or 0), request=9}
        local ok, failed = slow.session:poll_crossing(true)
        assert(ok == false and failed == 'crossing_restore_velocity_mismatch')
        assert(slow.rejected[1] == 9 and slow.rejected[2] == '0x21')
        assert(slow.rejected[5] == slow.ack.z and slow.rejected[6] == (scenario.speed_error or 0))
        assert(slow.rejected[8] == slow.ack.game_time and slow.rejected[9] == slow.game)
        assert(slow.rejected[10] == (scenario.clock_error == nil))
    else
        slow.advance(.010)
        slow.z = slow.z + rate.z * .010
        slow.ack = {x=0, y=0, z=rate.z, game_time=slow.game, request=9}
        assert(slow.session:poll_crossing(true) == nil)
        assert(slow.session:poll_crossing(true) and slow.session:read().z == slow.z)
    end
    assert(slow.restore == 1 and slow.writes == 1)
end

-- Exercise the ordinary velocity adapter's real command/receipt path.
do
    local velocity_module=dofile(root..'company_cockpit_velocity.lua')
    local commands, receive={},nil
    local velocity=velocity_module.new({enabled=true,crossing=f.bridge,pinned={epoch=epoch,issued_count=3},
        own_index=1,clock=function() return 100 end,
        register=function(handler) receive=handler; return true end,
        issue=function(args) commands[#commands+1]=args; return true end})
    assert(velocity:apply(binding,pos(490),function() error('crossing must never use an anchor') end,'0x20'))
    assert(not velocity:restore_crossing(binding,pos(490),'0x20','0x21',1)) -- old SET still in flight
    local function acknowledge(args,speed)
        receive(nil,('%d|set|%d|0x12|sector_macro|%s|10|0,0,9|0,0,%d|1,0,0|0,1,0|0,0,1|0,0,%d'):format(
            args.request,args.lease,args.zone,speed,args.vz))
    end
    acknowledge(commands[1],490)
    assert(velocity:acknowledged_velocity(binding,'0x20'))
    assert(not velocity:restore_crossing(binding,pos(99.9),'0x20','0x21',1))
    assert(not velocity:restore_crossing(binding,pos(605.1),'0x20','0x21',1))
    assert(not velocity:restore_crossing(binding,pos(0/0),'0x20','0x21',1))
    assert(#commands==1)
    local request=velocity:restore_crossing(binding,pos(490),'0x20','0x21',1)
    assert(request and #commands==2 and commands[2].zone=='0x21' and commands[2].lease==commands[1].lease)
    assert(not velocity:acknowledged_velocity(binding,'0x21'))
    acknowledge(commands[2],487)
    assert(velocity:acknowledged_velocity(binding,'0x21').request==request)
    assert(not velocity:restore_crossing(binding,pos(490),'0x21','0x20',1) and #commands==2)
    local next_request = velocity:restore_crossing(binding, pos(490), '0x21', '0x22', 2)
    assert(next_request and next_request > request and #commands == 3)
    acknowledge(commands[3], 490)
    assert(velocity:acknowledged_velocity(binding, '0x22').request == next_request)
    assert(not velocity:restore_crossing(binding, pos(490), '0x22', '0x20', 1))
    assert(not velocity:restore_crossing(binding, pos(490), '0x22', '0x20', 2))
    assert(#commands == 3)
end

-- A moving ship can advance more than 5 m from admission yet still be
-- within the MD cue's 5 m target bound at dispatch. Keep those distinct.
for _,case in ipairs({
    {elapsed=.013,z=15.5,rate=490,accepted=true},
    {elapsed=.013,z=16.25,rate=490,reason='crossing_dispatch_target_distance'},
    {elapsed=.013,z=8,rate=490,reason='crossing_dispatch_path_mismatch'},
    {elapsed=.013,z=15.5,rate=-490,reason='crossing_dispatch_direction_mismatch'},
    {elapsed=.040,z=15.5,rate=490,reason='crossing_dispatch_stale'},
}) do
    local h=ready()
    dispatch(h)
    h.advance(case.elapsed)
    h.deliver('Dispatch','dispatched','0x20',case.z,case.rate)
    local result,reason=h.session:poll_crossing(true)
    local bounds=assert(h.witnesses.dispatch_bounds)
    local expected=9+500*case.elapsed
    assert(math.abs(bounds[1]-case.elapsed)<1e-6 and math.abs(bounds[2])<1e-6)
    assert(math.abs(bounds[3]-math.abs(case.z-9))<1e-6)
    assert(math.abs(bounds[4]-math.abs(case.z-expected))<1e-6)
    assert(math.abs(bounds[5]-math.abs(case.z-11))<1e-6)
    assert(bounds[6]==(case.rate>0) and bounds[7]==(case.rate>0))
    if case.accepted then
        assert(result==nil and bounds[3]>5 and bounds[4]<5 and bounds[5]<5)
        h.advance(.007)
        assert(h.session:poll_crossing(true)==nil and h.messages[2].op=='Verify')
    else
        assert(result==false and reason==case.reason, tostring(reason))
        assert(h.writes==1 and h.restore==0 and #h.messages==1)
    end
end

do
    local output = {}
    local factory = bridge_module.new_flight_trace(function(...) output[#output + 1] = {...} end)
    local trace = factory('cockpit')
    trace:bind(binding)
    trace:add('tick', 1)
    for i = 1, 1000 do trace:add('arrival', 10 + i * .001, i, 9 + i * .001) end
    assert(#output == 0)
    trace:flush('playback_failed', 'write_state')
    local retained = 0
    local first
    for _, row in ipairs(output) do
        if row[1] == 'rows' then
            assert(#row[5] < 1024 and not row[5]:find(generation, 1, true))
            for item in row[5]:gmatch('[^;]+') do
                first = first or item
                retained = retained + 1
            end
        end
    end
    assert(retained == 768 and first:find('arrival,10.233000,233.000000,9.233000', 1, true))
    local flushed = #output
    local other = factory('cockpit2')
    other:bind(binding)
    other:add('tick', 12)
    other:flush('playback_failed', 'guard')
    trace:flush('again')
    assert(#output == flushed)
end

do
    local samples = {}
    local trace = bridge_module.new_flight_trace(function(event, _, _, _, rows)
        if event == 'rows' then samples[#samples + 1] = rows end
    end)('cockpit')
    trace:bind(binding)
    for i = 1, 10 do trace:add('tick', i) end
    trace:flush('playback_failed', 'guard')
    assert(table.concat(samples, ';') ==
        'tick,7.000000,-,-;tick,8.000000,-,-;tick,9.000000,-,-;tick,10.000000,-,-')
end
