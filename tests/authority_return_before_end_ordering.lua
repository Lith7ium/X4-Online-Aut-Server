-- Minimal offline ordering fixture: observed pilot leaves sector A (zone Z1) and
-- returns to sector A via zone Z2 BEFORE END arrives, while the observer's old
-- local hull remains locally visible in zone Z1.
-- Contrasts that ordering against a normal continuous in-sector zone crossing
-- (Z1 -> Z2) across unmodified production Lua modules (zero production edits,
-- synthetic FFI/MD/UDP mocks only; NO live X4 run).

local root = 'src/authority/lua/'
X4LAN_MOTION_BUFFER = dofile(root .. 'motion_buffer.lua')
dofile(root .. 'motion_playback.lua')
dofile(root .. 'company_hull_playback.lua')
local adapter_mod = dofile(root .. 'company_hull_playback_x4.lua')
local observer_mod = dofile(root .. 'company_cockpit_observer.lua')
local playback_mod = dofile(root .. 'company_cockpit_playback.lua')
local stream_mod = dofile(root .. 'company_observer_stream.lua')
local native_readback = dofile('tests/authority_native_pose_readback.lua')

local EPOCH = ('a'):rep(32)
local NONCE = ('b'):rep(32)
local GEN1 = ('1'):rep(32)
local PREFIX = 'C|lease123|localgen|'
local OWN_INDEX, TARGET_INDEX = 1, 2
local OWN_ACTOR, TARGET_ACTOR = 100, 200
local SECTOR_A = 1000
local SECTOR_A_MACRO = 'cluster_06_sector002_macro'
local ZONE_1, ZONE_2 = 5001, 5002
local ZONE_BOUNDARY_X = 5000  -- x < 5000 -> ZONE_1, x >= 5000 -> ZONE_2

local function zone_for_x(x)
    return x >= ZONE_BOUNDARY_X and ZONE_2 or ZONE_1
end

local function make_rig(opts)
    opts = opts or {}
    local continuous = opts.continuous_playback == true
    local start_x = opts.start_x or 1000
    local radar_range = opts.radar_range or 40000

    local st = {
        now = 10.0,
        gt = 100.0,
        paused = false,
        own_pose = {x = 0, y = 0, z = 0, yaw = 0, pitch = 0, roll = 0},
        radar_range = radar_range,
        target_pose = {x = start_x, y = 0, z = 0, yaw = 0, pitch = 0, roll = 0},
        target_zone = zone_for_x(start_x),
        pending_write = nil,
        writes = {},
        readbacks = {},
        faults = {},
        events = {},
        md_handlers = {},
        md_requests = {},
        incoming = {},
        sent = {},
    }

    local function dist3(a, b)
        return math.sqrt((a.x - b.x) ^ 2 + (a.y - b.y) ^ 2 + (a.z - b.z) ^ 2)
    end

    X4LAN_RESOLVE_STRING = {
        parse_hex = function(text)
            if type(text) ~= 'string' then return nil end
            local h = text:match('^0[xX]([0-9a-fA-F]+)$')
            return h and tonumber(h, 16) or nil
        end,
        actor_u64 = tonumber,
    }
    ConvertStringToLuaID = tostring
    ConvertIDTo64Bit = tonumber
    Menus = {{name = 'MapMenu', shown = false}}
    GetPlayerTarget = function() return nil end
    GetCurRealTime = function() return st.now end
    RegisterEvent = function(name, cb) st.md_handlers[name] = cb; return true end
    AddUITriggeredEvent = function(screen, control, args)
        if screen == 'X4AuthorityCompanyCockpitObserver' and control == 'Read' then
            st.md_requests[#st.md_requests + 1] = args
            return true
        end
        return true
    end
    GetComponentData = function(id, f1, f2)
        if id == tostring(SECTOR_A) and f1 == 'macro' then return SECTOR_A_MACRO end
        if id == tostring(OWN_ACTOR) and f1 == 'maxradarrange' then return st.radar_range end
        if id == tostring(TARGET_ACTOR) and f1 == 'owner' then
            if f2 == 'isknown' then
                local in_radar = dist3(st.own_pose, st.target_pose) <= st.radar_range
                return 'player', true, in_radar, false, false, false, nil, nil, false
            end
            return 'player', false, false, false, nil, nil, false
        end
        return nil
    end

    package.loaded.ffi = {
        NULL = {},
        typeof = function() return true end,
        cdef = function() end,
        string = function(v) return v end,
        new = function(class, val)
            if class == 'UIPosRot[1]' then return {[0] = {}} end
            return val
        end,
        C = {
            IsPlayerValid = function() return true end,
            IsGamePaused = function() return st.paused end,
            IsHUDActive = function() return true end,
            IsExternalTargetMode = function() return false end,
            IsExternalViewActive = function() return false end,
            IsValidComponent = function(id) return id ~= nil and id ~= 0 end,
            IsComponentOperational = function(id) return id == OWN_ACTOR or id == TARGET_ACTOR end,
            IsComponentClass = function(id, cls)
                if cls == 'ship' then return id == OWN_ACTOR or id == TARGET_ACTOR end
                if cls == 'sector' then return id == SECTOR_A end
                if cls == 'zone' then return id == ZONE_1 or id == ZONE_2 end
                return false
            end,
            GetPlayerControlledShipID = function() return OWN_ACTOR end,
            GetPlayerOccupiedShipID = function() return OWN_ACTOR end,
            GetPlayerContainerID = function() return OWN_ACTOR end,
            GetContextByClass = function(id, cls)
                if cls == 'sector' then
                    if id == OWN_ACTOR or id == TARGET_ACTOR or id == ZONE_1 or id == ZONE_2 then
                        return SECTOR_A
                    end
                    return 0
                end
                if cls == 'zone' then
                    if id == OWN_ACTOR then return ZONE_1 end
                    if id == TARGET_ACTOR then return st.target_zone end
                end
                return 0
            end,
            GetObjectIDCode = function(id)
                return id == TARGET_ACTOR and 'PLB-002' or 'OWN-001'
            end,
            GetComponentScreenPosition = function() return {x = 0, y = 0, onScreen = false} end,
            GetDistanceBetween = function(a, b)
                if (a == OWN_ACTOR and b == TARGET_ACTOR) or (a == TARGET_ACTOR and b == OWN_ACTOR) then
                    return dist3(st.own_pose, st.target_pose)
                end
                return 0
            end,
            GetObjectPositionInSector = function(id)
                if id == OWN_ACTOR then return st.own_pose end
                assert(id == TARGET_ACTOR)
                return st.target_pose
            end,
            GetZoneAt = function(sector, offset)
                assert(sector == SECTOR_A)
                local z = zone_for_x(offset[0].x)
                offset[0].x = -100 -- Stock GetZoneAt mutates offset into zone space.
                return z
            end,
            SetObjectSectorPos = function(id, sector, pose)
                assert(id == TARGET_ACTOR and sector == SECTOR_A)
                st.pending_write = {pose = pose, zone = zone_for_x(pose.x), at = st.now}
                st.writes[#st.writes + 1] = st.pending_write
            end,
            GetCurrentGameTime = function() return st.gt end,
        },
    }

    local pinned = {epoch = EPOCH, nonce = NONCE, issued_count = 10}
    local clock_fn = function() return st.now end
    local ready_fn = function() return not st.paused end

    local multi = observer_mod.new_multi_x4(pinned, OWN_INDEX, ready_fn, {
        max_pilots = 1, read_radar_range = true, clock = clock_fn,
    })
    assert(multi:set_pilot_roster({TARGET_INDEX}) == true)
    local readers = {
        cockpit = multi.readers.cockpit,
        map = {tick = function() return nil end, matches = function() return false end, suspend = function() end, close = function() end},
    }
    local adapter = adapter_mod.new_x4({
        enabled = true, pinned = pinned, own_index = OWN_INDEX,
        observer = readers.cockpit, guard = ready_fn, read_clock = clock_fn,
    })
    local ctrl = playback_mod.new_multi({
        enabled = true, slot_names = {'cockpit'}, own_index = OWN_INDEX,
        allow_reacquire_align = true,
        continuous_playback = continuous,
        adapters = {cockpit = adapter},
        clock = clock_fn, game = function() return st.gt end, paused = function() return st.paused end,
        record = function(ev)
            if ev.kind == 'readback' or ev.kind == 'alignment_readback' then
                st.readbacks[#st.readbacks + 1] = ev
            end
            return true
        end,
        fault = function(reason) st.faults[#st.faults + 1] = reason end,
        on_event = function(kind, detail) st.events[#st.events + 1] = {kind = kind, detail = detail} end,
    })
    local stream = stream_mod.new(readers, EPOCH, {
        receive = function() return table.remove(st.incoming, 1) end,
        send = function(_, msg) st.sent[#st.sent + 1] = msg; return true end,
    }, PREFIX, clock_fn, ctrl, multi)

    local rig = {st = st, readers = readers, multi = multi, ctrl = ctrl, stream = stream}

    function rig.reply_latest_md()
        local req = st.md_requests[#st.md_requests]
        assert(req ~= nil)
        local in_radar = dist3(st.own_pose, st.target_pose) <= st.radar_range
        local cb = st.md_handlers['X4AuthorityCompanyCockpitObserver.Result']
        local entry = in_radar and string.format('%d,0x%x,%s,PLB-002,radar', TARGET_INDEX, TARGET_ACTOR, SECTOR_A_MACRO) or '-'
        local cnt = in_radar and 1 or 0
        cb(nil, string.format('%s|%s|MULTI|%d|%s|%d', req.request_id, EPOCH, cnt, entry, st.radar_range))
    end

    function rig.step(dt)
        st.now = st.now + dt
        if not st.paused then st.gt = st.gt + dt end
        if st.pending_write then
            st.target_pose = native_readback(st.pending_write.pose)
            st.target_zone = st.pending_write.zone
            st.pending_write = nil
        end
        local before_reqs = #st.md_requests
        stream:tick(not st.paused)
        if #st.md_requests > before_reqs then
            rig.reply_latest_md()
        end
    end

    function rig.latest_serial()
        for i = #st.sent, 1, -1 do
            local s = st.sent[i]:match('|VIEW|cockpit|(%d+)|')
            if s then return tonumber(s) end
        end
        return 0
    end

    function rig.deliver_remote4(serial, seq, x, vx, capture_t)
        local v1, v2, v3 = '-', '-', '-'
        if vx ~= nil then v1, v2, v3 = tostring(vx), '0', '0' end
        local cap = capture_t or st.now
        st.incoming[#st.incoming + 1] = PREFIX .. table.concat({
            'REMOTE4', 'cockpit', tostring(serial), EPOCH, tostring(TARGET_INDEX),
            GEN1, tostring(seq), SECTOR_A_MACRO,
            tostring(x), '0', '0', v1, v2, v3,
            tostring(st.gt), tostring(cap), tostring(st.now),
            '0', '0', '0',
        }, '|')
    end

    function rig.deliver_end(serial)
        st.incoming[#st.incoming + 1] = PREFIX .. table.concat({
            'END', 'cockpit', tostring(serial), EPOCH, tostring(TARGET_INDEX),
            GEN1, SECTOR_A_MACRO,
        }, '|')
    end

    function rig.stats()
        return ctrl:slot_stats('cockpit')
    end

    function rig.has_event(kind)
        for _, ev in ipairs(st.events) do
            if ev.kind == kind then return true end
        end
        return false
    end

    function rig.establish_zone1_flight(vx)
        vx = vx == nil and 80 or vx
        rig.step(0.05)
        rig.step(0.05)
        local ser = rig.latest_serial()
        assert(ser >= 1 and readers.cockpit:current() ~= nil)
        rig.deliver_remote4(ser, 1, start_x, nil)
        rig.step(0.05)
        local x = start_x
        for seq = 2, 6 do
            x = x + vx * 0.05
            rig.deliver_remote4(ser, seq, x, vx)
            rig.step(0.05)
        end
        rig.step(0.05)
        assert(rig.stats().active == true and st.target_zone == ZONE_1)
        if vx > 0 then
            assert(#st.writes >= 2 and #st.readbacks >= 1)
        end
        return ser, x
    end

    function rig.close()
        stream:close()
    end

    return rig
end

-- =============================================================================
-- CONTROL (C1): Normal continuous in-sector zone crossing (Z1 -> Z2)
--   Both discrete and continuous playback cross ZONE_1 -> ZONE_2 seamlessly:
--   - Every post-baseline sample carries real_velocity ~= nil (never -|-|-).
--   - Zero END frames, zero faults, zero generation rejections.
--   - has_verified_motion == true allows the Z1 -> Z2 crossing write & readback.
-- =============================================================================
for _, continuous in ipairs({false, true}) do
    local rig = make_rig({continuous_playback = continuous, start_x = 4960})
    local st = rig.st
    local ser, x = rig.establish_zone1_flight(80)
    assert(st.target_zone == ZONE_1 and st.target_pose.x < ZONE_BOUNDARY_X)
    for seq = 7, 24 do
        x = x + 4 -- 80 m/s * 0.05 s
        rig.deliver_remote4(ser, seq, x, 80)
        rig.step(0.05)
    end
    rig.step(0.05)
    assert(#st.faults == 0, 'normal in-sector crossing must produce zero faults')
    assert(rig.stats().active == true and rig.stats().closed == false)
    assert(rig.stats().generation_rejections == 0)
    assert(st.target_zone == ZONE_2 and st.target_pose.x > ZONE_BOUNDARY_X + 20)
    rig.close()
end

-- =============================================================================
-- CASE O1: Continuous playback (continuous_playback = true), return BEFORE END
--          with still-visible old contact in Z1 (tested at BOTH 12 km within
--          radar AND 80 km outside 40 km radar!).
--   Observed unmodified production behavior:
--   1. Returning velocity-less baseline (real_velocity = nil) is silently
--      swallowed by company_hull_playback.lua:363-365 ('waiting_for_velocity');
--      the old Z1 controller stays active and does NOT retire.
--   2. Next Z2 velocity sample bypasses motion_buffer teleport (continuous widens
--      teleport_distance to SECTOR_DIAGONAL) AND skips the native 50 m / 250 m
--      step limit (company_hull_playback_x4.lua:127) while reusing old Z1
--      has_verified_motion == true -> BLENDS/TELEPORTS the old Z1 hull across
--      kilometers into ZONE_2 with ZERO faults (even for an 80 km out-of-radar
--      return, dragging the hull out of Z1 toward 80 km!).
--   3. When the delayed pre-return END(GEN1) then arrives on the same serial,
--      END carries no sequence/sector_revision watermark, so end_track() stops
--      the fresh Z2 track and revokes GEN1 (subsequent Z2 samples rejected).
-- =============================================================================
for _, spec in ipairs({
    {label = 'within_radar_12km', return_x = 12000, coalesced_baseline = false},
    {label = 'outside_radar_80km', return_x = 80000, coalesced_baseline = false},
    {label = 'coalesced_no_nil_baseline_12km', return_x = 12000, coalesced_baseline = true},
}) do
    local rig = make_rig({continuous_playback = true, start_x = 1000, radar_range = 40000})
    local st = rig.st
    local ser = rig.establish_zone1_flight(80)
    -- Pilot leaves sector A and returns in <5 s (old Z1 continuous controller stays active).
    for _ = 1, 5 do rig.step(0.10) end
    assert(rig.stats().active == true and st.target_zone == ZONE_1)
    local writes_before_return = #st.writes
    local seq = 10 -- sequence gap from intermediate sector B samples

    if not spec.coalesced_baseline then
        -- First returning sample has real_velocity == nil (-|-|-): swallowed by active controller!
        rig.deliver_remote4(ser, seq, spec.return_x, nil)
        rig.step(0.05)
        assert(rig.stats().active == true and #st.faults == 0,
            spec.label .. ': real_velocity=nil baseline did not retire active continuous controller')
        seq = seq + 1
    end

    -- Returning velocity samples arrive BEFORE END: continuous playback silently blends Z1 -> Z2!
    for i = 0, 5 do
        rig.deliver_remote4(ser, seq + i, spec.return_x + (i + 1) * 50, 1000)
        rig.step(0.05)
    end
    assert(#st.faults == 0, spec.label .. ': continuous mode raised zero faults on cross-sector return before END')
    assert(#st.writes > writes_before_return, spec.label .. ': continuous mode wrote cross-sector jump')
    assert(st.target_zone == ZONE_2 and st.target_pose.x >= ZONE_BOUNDARY_X,
        spec.label .. ': old Z1 hull was silently moved into ZONE_2 before END')
    if spec.return_x == 80000 then
        -- Even 80 km outside radar, the first write jumps >20 km into ZONE_2!
        assert(st.target_pose.x > 20000, '80 km out-of-radar sample dragged old Z1 hull >20 km across sector')
    end

    -- Now the delayed departure END(GEN1) arrives AFTER the Z2 return on the same serial:
    -- END has no sequence or sector_revision, so Lua mistakes it for ending the new Z2 visit!
    local active_before_end = rig.stats().active
    local writes_at_end = #st.writes
    rig.deliver_end(ser)
    rig.step(0.05)
    if active_before_end then
        assert(rig.stats().active == false and rig.has_event('generation_revoked'),
            spec.label .. ': late END tore down active returning Z2 track')
    end
    -- Subsequent Z2 samples are now permanently rejected as revoked_generation.
    rig.deliver_remote4(ser, seq + 6, spec.return_x + 350, 1000)
    rig.step(0.05)
    if st.target_pose.x <= st.radar_range then
        assert(rig.stats().generation_rejections >= 1 and #st.writes == writes_at_end)
    end
    rig.close()
end

-- =============================================================================
-- CASE O2: Discrete playback (continuous_playback = false), return BEFORE END
--   (O2a) Moving Z1 ship (12 km Z2 return): real_velocity=nil swallowed, next
--         velocity sample trips motion_buffer teleport -> source_discontinuity
--         while outcome_uncertain == true -> permanently kills slot (closed_uncertain)
--         BEFORE late END even arrives!
--   (O2b) Stationary Z1 ship (12 km Z2 return): real_velocity=nil swallowed,
--         first Z2 velocity sample retires cleanly (source_discontinuity),
--         second Z2 sample before END burns reacquire_by_index[2] and faults
--         alignment_failed (Z2 ~= Z1); late END then revokes GEN1.
--   (O2c) Near-seam <=50 m Z1|Z2 return while active: real_velocity=nil swallowed,
--         30 m Z2 velocity step bypasses discrete teleport (30 <= 50 m) and
--         crosses into ZONE_2 using stale Z1 has_verified_motion == true, then
--         late END kills the fresh Z2 track!
-- =============================================================================
do
    -- (O2a) Moving Z1 ship -> closed_uncertain before END.
    local rig = make_rig({continuous_playback = false, start_x = 1000})
    local st = rig.st
    local ser = rig.establish_zone1_flight(80)
    for _ = 1, 5 do rig.step(0.10) end
    assert(rig.stats().active == true and st.target_zone == ZONE_1)
    rig.deliver_remote4(ser, 10, 12000, nil)
    rig.step(0.05)
    assert(rig.stats().active == true and #st.faults == 0)
    rig.deliver_remote4(ser, 11, 12050, 1000)
    rig.step(0.05)
    assert(rig.stats().active == false and rig.stats().closed == true)
    assert(st.faults[#st.faults] == 'source_discontinuity' and rig.has_event('closed_uncertain'))
    -- Late END arrives after slot is already permanently closed.
    rig.deliver_end(ser)
    rig.step(0.05)
    assert(rig.stats().closed == true and st.target_zone == ZONE_1)
    rig.close()

    -- (O2b) Stationary Z1 ship -> source_discontinuity -> alignment_failed -> late END revokes GEN1.
    local rig2 = make_rig({continuous_playback = false, start_x = 1000})
    local st2 = rig2.st
    local ser2 = rig2.establish_zone1_flight(0)
    rig2.step(0.05)
    assert(rig2.stats().active == true and rig2.stats().closed == false)
    local w2 = #st2.writes
    rig2.deliver_remote4(ser2, 10, 12000, nil)
    rig2.step(0.05)
    assert(rig2.stats().active == true and #st2.faults == 0)
    rig2.deliver_remote4(ser2, 11, 12050, 1000)
    rig2.step(0.05)
    assert(rig2.stats().active == false and rig2.stats().closed == false)
    assert(st2.faults[#st2.faults] == 'source_discontinuity' and rig2.stats().reacquire_align_allowed == true)
    rig2.deliver_remote4(ser2, 12, 12100, 1000)
    rig2.step(0.05)
    assert(st2.faults[#st2.faults] == 'alignment_failed' and rig2.stats().reacquire_align_allowed == false)
    rig2.deliver_end(ser2)
    rig2.step(0.05)
    rig2.deliver_remote4(ser2, 13, 12150, 1000)
    rig2.step(0.05)
    assert(rig2.stats().generation_rejections == 1 and #st2.writes == w2 and st2.target_zone == ZONE_1)
    rig2.close()

    -- (O2c) Near-seam <=50 m return across Z1|Z2 while active in discrete mode:
    --       Even discrete teleport cannot tell this apart from a normal zone crossing;
    --       only real_velocity=nil (swallowed) preceded it, and late END then kills it!
    local rig3 = make_rig({continuous_playback = false, start_x = 4970})
    local st3 = rig3.st
    local ser3 = rig3.establish_zone1_flight(80) -- reaches ~4990 in ZONE_1
    assert(st3.target_zone == ZONE_1 and st3.target_pose.x >= 4980 and st3.target_pose.x < ZONE_BOUNDARY_X)
    rig3.deliver_remote4(ser3, 10, 5015, nil) -- returning baseline across seam (<=50 m)
    rig3.step(0.05)
    assert(rig3.stats().active == true and #st3.faults == 0)
    for seq = 11, 16 do
        rig3.deliver_remote4(ser3, seq, 5015 + (seq - 10) * 4, 80)
        rig3.step(0.05)
    end
    rig3.step(0.05)
    assert(#st3.faults == 0 and st3.target_zone == ZONE_2 and rig3.stats().active == true,
        'discrete mode crossed Z1 -> Z2 on near-seam return before END with zero faults')
    -- Late END arrives and tears down the active Z2 track + revokes GEN1.
    rig3.deliver_end(ser3)
    rig3.step(0.05)
    assert(rig3.stats().active == false and rig3.has_event('generation_revoked'))
    rig3.deliver_remote4(ser3, 17, 5043, 80)
    rig3.step(0.05)
    assert(rig3.stats().generation_rejections == 1)
    rig3.close()
end

print('Return-before-END ordering & in-sector crossing signal fixture passed (C1, O1, O2a-c verified)')
