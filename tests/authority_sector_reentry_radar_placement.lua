-- Offline minimal failing fixture: observed pilot leaves sector A (zone Z1) for sector B
-- and returns to sector A via a different zone (zone Z2) while the observer's old local hull
-- remains locally visible in zone Z1.
-- Exercises real unmodified Lua modules (company_cockpit_observer, company_observer_stream,
-- company_cockpit_playback, company_hull_playback_x4, company_hull_playback, motion_playback,
-- motion_buffer) with synthetic FFI/MD/UDP mocks. No live X4 launch; no production edits.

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
local GEN2 = ('2'):rep(32)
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
    local mode = opts.mode or 'multi'
    local continuous = opts.continuous_playback == true
    local trial_first_contact = opts.trial_first_contact == true
    local allow_reacquire_align = opts.allow_reacquire_align ~= false

    local st = {
        now = 10.0,
        gt = 100.0,
        paused = false,
        own_pose = {x = 0, y = 0, z = 0, yaw = 0, pitch = 0, roll = 0},
        radar_range = 40000,
        target_pose = {x = 1000, y = 0, z = 0, yaw = 0, pitch = 0, roll = 0},
        target_zone = ZONE_1,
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
    -- Distinguish GetComponentData call signatures:
    -- company_cockpit_observer.lua asks: 'owner','isknown','isradarvisible','isinternallystored','isdocked','isdocking','pilot','assignedpilot','assignedaipilot'
    -- company_hull_playback_x4.lua asks: 'owner','isdocked','isdocking','isinternallystored','pilot','assignedpilot','assignedaipilot'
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
                if id == TARGET_ACTOR then return 'PLB-002' end
                return 'OWN-001'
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

    local readers = {
        map = {tick = function() return nil end, matches = function() return false end, suspend = function() end, close = function() end},
    }
    local multi, ctrl
    if mode == 'multi' then
        multi = observer_mod.new_multi_x4(pinned, OWN_INDEX, ready_fn, {
            max_pilots = 1, read_radar_range = true, clock = clock_fn,
        })
        assert(multi:set_pilot_roster({TARGET_INDEX}) == true)
        readers.cockpit = multi.readers.cockpit
        local adapter = adapter_mod.new_x4({
            enabled = true, pinned = pinned, own_index = OWN_INDEX,
            observer = readers.cockpit, guard = ready_fn, read_clock = clock_fn,
        })
        ctrl = playback_mod.new_multi({
            enabled = true, slot_names = {'cockpit'}, own_index = OWN_INDEX,
            allow_reacquire_align = allow_reacquire_align,
            continuous_playback = continuous,
            trial_first_contact = trial_first_contact,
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
    else
        local cockpit = observer_mod.new_x4(pinned, OWN_INDEX, ready_fn, {
            radar_fallback = true, target_index = TARGET_INDEX, clock = clock_fn,
        })
        readers.cockpit = cockpit
        local adapter = adapter_mod.new_x4({
            enabled = true, pinned = pinned, own_index = OWN_INDEX,
            observer = cockpit, guard = ready_fn, read_clock = clock_fn,
        })
        ctrl = playback_mod.new({
            enabled = true, slot = 'cockpit', own_index = OWN_INDEX, target_index = TARGET_INDEX,
            allow_reacquire_align = allow_reacquire_align,
            continuous_playback = continuous,
            trial_first_contact = trial_first_contact,
            adapter = adapter,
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
    end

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
        if mode == 'multi' then
            local entry = in_radar and string.format('%d,0x%x,%s,PLB-002,radar', TARGET_INDEX, TARGET_ACTOR, SECTOR_A_MACRO) or '-'
            local cnt = in_radar and 1 or 0
            local payload = string.format('%s|%s|MULTI|%d|%s|%d', req.request_id, EPOCH, cnt, entry, st.radar_range)
            cb(nil, payload)
        else
            if in_radar then
                cb(nil, string.format('%s|%s|OBSERVED|%d|0x%x|%s|PLB-002|radar',
                    req.request_id, EPOCH, TARGET_INDEX, TARGET_ACTOR, SECTOR_A_MACRO))
            else
                cb(nil, string.format('%s|%s|UNAVAILABLE|0|0|0|0|none', req.request_id, EPOCH))
            end
        end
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

    function rig.seen_count(serial)
        local n = 0
        local pat = '|SEEN4|cockpit|' .. tostring(serial) .. '|'
        for _, m in ipairs(st.sent) do
            if m:find(pat, 1, true) then n = n + 1 end
        end
        return n
    end

    function rig.deliver_remote4(serial, seq, x, vx, gen)
        local v1, v2, v3 = '-', '-', '-'
        if vx ~= nil then v1, v2, v3 = tostring(vx), '0', '0' end
        st.incoming[#st.incoming + 1] = PREFIX .. table.concat({
            'REMOTE4', 'cockpit', tostring(serial), EPOCH, tostring(TARGET_INDEX),
            gen or GEN1, tostring(seq), SECTOR_A_MACRO,
            tostring(x), '0', '0', v1, v2, v3,
            tostring(st.gt), tostring(st.now), tostring(st.now),
            '0', '0', '0',
        }, '|')
    end

    function rig.deliver_end(serial, gen)
        st.incoming[#st.incoming + 1] = PREFIX .. table.concat({
            'END', 'cockpit', tostring(serial), EPOCH, tostring(TARGET_INDEX),
            gen or GEN1, SECTOR_A_MACRO,
        }, '|')
    end

    function rig.stats()
        return mode == 'multi' and ctrl:slot_stats('cockpit') or ctrl:stats()
    end

    function rig.establish_zone1_flight()
        rig.step(0.05)
        rig.step(0.05)
        local ser = rig.latest_serial()
        assert(ser >= 1 and readers.cockpit:current() ~= nil)
        rig.deliver_remote4(ser, 1, 1000, nil, GEN1)
        rig.step(0.05)
        for seq = 2, 6 do
            rig.deliver_remote4(ser, seq, 1000 + (seq - 1) * 4, 80, GEN1)
            rig.step(0.05)
        end
        rig.step(0.05)
        assert(#st.writes >= 2 and #st.readbacks >= 1 and st.target_zone == ZONE_1)
        return ser
    end

    function rig.close()
        stream:close()
    end

    return rig
end

-- =============================================================================
-- CASE 1: Core failure (EVEN WITH Gap #1 bypassed — non-revoked GEN1 via >5 s
--         stale retirement, OR fresh GEN2):
--   Observed pilot leaves sector A (zone Z1) -> sector B -> returns to sector A
--   in zone Z2 (x = 12000, well inside observer's 40 km radar range).
--   Old local hull 0xc8 remains locally visible in zone Z1.
--   Result in BOTH discrete & continuous modes, multi & single slots:
--     1. Old hull keeps VIEW|cockpit|1 subscribed and falsely echoes SEEN4 on Z2 packets.
--     2. Returning velocity-less sample binds confirmed_zone = Z1, burns
--        reacquire_by_index[2] = false (company_cockpit_playback.lua:504), and fails
--        session:align(Z2) at company_hull_playback_x4.lua:167 (Z2 ~= Z1) -> alignment_failed.
--     3. Every subsequent Z2 velocity sample fails with correction_out_of_bounds (0 writes).
--     4. Even a delayed post-arrival warp to Z2 (80 m behind a moving pilot) STILL fails
--        correction_out_of_bounds because reacquire_by_index[2] was already burned!
-- =============================================================================
for _, mode in ipairs({'multi', 'single'}) do
    for _, continuous in ipairs({false, true}) do
        for _, return_gen in ipairs({GEN1, GEN2}) do
            local rig = make_rig({mode = mode, continuous_playback = continuous})
            local st = rig.st
            local ser = rig.establish_zone1_flight()
            local writes_before_departure = #st.writes
            local x_parked_z1 = st.target_pose.x

            -- Pilot 2 leaves sector A for >5 s (no END sent so Gap #1 does not mask the zone failure).
            -- Observer's local radar keeps refreshing old hull 0xc8 in zone Z1 every 0.15 s!
            for _ = 1, 26 do rig.step(0.20) end
            assert(rig.latest_serial() == ser, 'old visible hull keeps serial alive while pilot is in sector B')
            assert(rig.readers.cockpit:current() ~= nil and rig.readers.cockpit:current().sector_macro == SECTOR_A_MACRO)
            assert(rig.stats().stale_cutoffs == 1 and rig.stats().reacquire_align_allowed == true)
            assert(st.target_zone == ZONE_1)

            local seen_before_return = rig.seen_count(ser)
            local writes_after_stale = #st.writes
            local faults_after_stale = #st.faults
            local x_parked_after_stale = st.target_pose.x

            -- Pilot 2 re-enters sector A via DIFFERENT zone Z2 (x = 12000, within 40 km radar!).
            -- First returning sample is velocity-less (sector-change velocity strip).
            local seq_ret = return_gen == GEN1 and 7 or 1
            rig.deliver_remote4(ser, seq_ret, 12000, nil, return_gen)
            rig.step(0.05)

            -- Old hull in Z1 falsely confirmed SEEN4, burned reacquire_by_index[2], and faulted alignment_failed!
            assert(rig.seen_count(ser) == seen_before_return + 1, 'SEEN4 echoed on stale Z1 hull')
            assert(#st.faults == faults_after_stale + 1 and st.faults[#st.faults] == 'alignment_failed',
                string.format('expected alignment_failed (%s/cont=%s/gen=%s), got %s',
                    mode, tostring(continuous), return_gen:sub(1, 4), tostring(st.faults[#st.faults])))
            assert(#st.writes == writes_after_stale, 'cross-zone align must not write')
            assert(st.target_zone == ZONE_1 and st.target_pose.x == x_parked_after_stale)
            assert(rig.stats().reacquire_align_allowed == false, 'one-shot reacquire token was burned')

            -- Subsequent Z2 velocity samples are permanently refused (correction_out_of_bounds)!
            local refusals_before = rig.stats().refusals_over_50m
            rig.deliver_remote4(ser, seq_ret + 1, 12050, 1000, return_gen)
            rig.step(0.05)
            rig.deliver_remote4(ser, seq_ret + 2, 12100, 1000, return_gen)
            rig.step(0.05)
            assert(rig.seen_count(ser) == seen_before_return + 3, 'SEEN4 keeps confirming Z2 samples while ship sits in Z1')
            assert(rig.stats().refusals_over_50m == refusals_before + 2)
            assert(#st.writes == writes_after_stale and st.target_zone == ZONE_1)

            -- Post-arrival warp race: even if an external warp now places 0xc8 in Z2 at 12080
            -- (80 m behind the moving pilot at 12160), playback STILL refuses because the one-shot
            -- reacquire token was already burned by the pre-warp alignment_failed!
            st.target_pose.x, st.target_zone = 12080, ZONE_2
            rig.deliver_remote4(ser, seq_ret + 3, 12160, 1000, return_gen)
            rig.step(0.05)
            assert(rig.stats().refusals_over_50m == refusals_before + 3)
            assert(#st.writes == writes_after_stale)
            assert(writes_after_stale >= writes_before_departure)
            rig.close()
        end
    end
end

-- =============================================================================
-- CASE 2: trial_first_contact = true cannot rescue cross-zone return either.
--   (2a) Same GEN1: last_by_index_gen is non-nil -> cannot arm first_contact, hits alignment_failed.
--   (2b) Fresh GEN2, even artificially within <=50 m across the Z1|Z2 seam on baseline
--        followed by a 150 m velocity step into Z2: start_first_contact -> session:align
--        still rejects destination_zone(Z2) ~= confirmed_zone(Z1) -> first_contact_refused.
-- =============================================================================
do
    -- (2a) Same GEN1 with trial_first_contact = true.
    local rig = make_rig({mode = 'multi', trial_first_contact = true, allow_reacquire_align = false})
    local st = rig.st
    local ser = rig.establish_zone1_flight()
    for _ = 1, 26 do rig.step(0.20) end
    local w0 = #st.writes
    rig.deliver_remote4(ser, 7, 12000, nil, GEN1)
    rig.step(0.05)
    rig.deliver_remote4(ser, 8, 12050, 1000, GEN1)
    rig.step(0.05)
    assert(#st.writes == w0 and rig.stats().refusals_over_50m == 2)
    rig.close()

    -- (2b) Fresh GEN2 right next to the Z1|Z2 seam (old ship parked at x = 4990 in Z1;
    --      pilot enters Z2 at x = 5020 -> gap = 30 m <= 50 m baseline, then x = 5140 in Z2
    --      at 1200 m/s -> gap = 150 m <= 250 m first_contact window).
    local rig2 = make_rig({mode = 'multi', trial_first_contact = true, allow_reacquire_align = false})
    local st2 = rig2.st
    st2.target_pose.x, st2.target_zone = 4990, ZONE_1
    rig2.step(0.05); rig2.step(0.05)
    local ser2 = rig2.latest_serial()
    assert(ser2 >= 1 and rig2.readers.cockpit:current() ~= nil)
    -- Baseline in Z2 (30 m across seam): arms first_contact because gap <= 50 m and no prior track.
    rig2.deliver_remote4(ser2, 1, 5020, nil, GEN2)
    rig2.step(0.05)
    assert(#st2.writes == 0)
    -- Coherent velocity sample 120 m deeper in Z2 (150 m from old Z1 ship <= 250 m):
    -- start_first_contact -> session:align() STILL rejects Z2 ~= Z1!
    rig2.deliver_remote4(ser2, 2, 5140, 2400, GEN2)
    rig2.step(0.05)
    assert(#st2.writes == 0 and st2.target_zone == ZONE_1,
        'first_contact align must fail across Z1 -> Z2 boundary')
    rig2.close()
end

-- =============================================================================
-- CASE 3: Even a <=50 m return right across the Z1|Z2 seam fails on the first write
--         because a fresh session starts with has_verified_motion = false
--         (company_hull_playback_x4.lua:59, 133).
-- =============================================================================
do
    local rig = make_rig({mode = 'multi', continuous_playback = false})
    local st = rig.st
    st.target_pose.x, st.target_zone = 4980, ZONE_1
    rig.step(0.05); rig.step(0.05)
    local ser = rig.latest_serial()
    -- Baseline + velocity sample both in Z2 (x = 5010, 5020) within 50 m of old hull at 4980 in Z1.
    rig.deliver_remote4(ser, 1, 5010, nil, GEN2)
    rig.step(0.05)
    rig.deliver_remote4(ser, 2, 5020, 200, GEN2)
    rig.step(0.05)
    assert(#st.writes == 0 and st.target_zone == ZONE_1, 'fresh session refuses first-write zone crossing')
    assert(#st.faults == 1 and st.faults[1] == 'playback_failed')
    rig.close()
end

-- =============================================================================
-- CASE 4: Baseline Gap #1 on current HEAD dd04fcfc:
--   When server sends END on sector B departure while old local hull 0xc8 keeps
--   serial=1 bound in sector A, mark_revoked(2, GEN1) rejects returning Z2 samples
--   even before align() is attempted.
-- =============================================================================
do
    local rig = make_rig({mode = 'multi'})
    local st = rig.st
    local ser = rig.establish_zone1_flight()
    local w0 = #st.writes
    rig.deliver_end(ser, GEN1)
    rig.step(0.05)
    rig.deliver_remote4(ser, 7, 12000, nil, GEN1)
    rig.step(0.05)
    rig.deliver_remote4(ser, 8, 12050, 1000, GEN1)
    rig.step(0.05)
    assert(rig.stats().generation_rejections == 2 and #st.writes == w0 and st.target_zone == ZONE_1)
    rig.close()
end

-- =============================================================================
-- CASE 5 (Control / Contrast):
--   When the old hull is placed into Z2 BEFORE returning Z2 samples hit playback
--   (and GEN1 is not revoked), adapter:bind() sees confirmed_zone = Z2:
--     (5a) Placement right at Z2 (gap <= 50 m): normal Z2 playback succeeds immediately.
--     (5b) Placement 80 m behind a moving pilot in Z2 (same 80 m gap that failed in
--          Case 1's post-arrival warp race!): because no pre-warp sample burned
--          reacquire_by_index[2] against Z1, same-zone align in Z2 succeeds and
--          ordinary Z2 playback resumes cleanly!
-- =============================================================================
do
    -- (5a) Direct <=50 m Z2 placement before returning samples arrive.
    local rig = make_rig({mode = 'multi'})
    local st = rig.st
    local ser = rig.establish_zone1_flight()
    for _ = 1, 26 do rig.step(0.20) end
    local w0, f0 = #st.writes, #st.faults
    st.target_pose.x, st.target_zone = 12000, ZONE_2
    rig.deliver_remote4(ser, 7, 12000, nil, GEN1)
    rig.step(0.05)
    for seq = 8, 12 do
        rig.deliver_remote4(ser, seq, 12000 + (seq - 7) * 5, 100, GEN1)
        rig.step(0.05)
    end
    rig.step(0.05)
    assert(#st.writes > w0 and #st.faults == f0 and st.target_zone == ZONE_2 and st.target_pose.x > 12005)
    rig.close()

    -- (5b) 80 m offset inside Z2 when hull was already warped to Z2 BEFORE returning samples arrive.
    local rig2 = make_rig({mode = 'multi'})
    local st2 = rig2.st
    local ser2 = rig2.establish_zone1_flight()
    for _ = 1, 26 do rig2.step(0.20) end
    local w2, f2 = #st2.writes, #st2.faults
    st2.target_pose.x, st2.target_zone = 12000, ZONE_2
    rig2.deliver_remote4(ser2, 7, 12080, nil, GEN1)
    rig2.step(0.05) -- aligns 12000 -> 12080 inside ZONE_2
    rig2.step(0.05) -- settles alignment readback
    assert(rig2.stats().alignments == 1 and #st2.faults == f2 and st2.target_pose.x == 12080)
    for seq = 8, 12 do
        rig2.deliver_remote4(ser2, seq, 12080 + (seq - 7) * 5, 100, GEN1)
        rig2.step(0.05)
    end
    rig2.step(0.05)
    assert(#st2.writes > w2 + 1 and #st2.faults == f2 and st2.target_zone == ZONE_2 and st2.target_pose.x > 12085)
    rig2.close()
end

-- =============================================================================
-- CASE 6: Rapid <5 s round-trip while old Z1 controller is still active (no END):
--   (6a) Moving Z1 ship extrapolating: stream:tick() drains REMOTE4 BEFORE
--        playback_trial:tick() reads back the previous write (outcome_uncertain=true),
--        so source_discontinuity permanently closes the entire cockpit slot (closed_uncertain)!
--   (6b) Stationary Z1 ship (outcome_uncertain=false): source_discontinuity retires
--        cleanly with reacquire_by_index[2]=true, then next Z2 sample hits Case 1's
--        alignment_failed (Z2 ~= Z1) -> permanent correction_out_of_bounds!
-- =============================================================================
do
    -- (6a) Moving ship extrapolating -> closed_uncertain permanently kills the slot.
    local rig = make_rig({mode = 'multi', continuous_playback = false})
    local st = rig.st
    local ser = rig.establish_zone1_flight()
    for _ = 1, 10 do rig.step(0.10) end
    assert(rig.stats().active == true and st.target_zone == ZONE_1)
    rig.deliver_remote4(ser, 7, 12000, nil, GEN1)
    rig.step(0.05)
    rig.deliver_remote4(ser, 8, 12050, 1000, GEN1)
    rig.step(0.05)
    assert(rig.stats().active == false and rig.stats().closed == true)
    assert(st.faults[#st.faults] == 'source_discontinuity')
    local saw_closed_uncertain = false
    for _, ev in ipairs(st.events) do
        if ev.kind == 'closed_uncertain' then saw_closed_uncertain = true end
    end
    assert(saw_closed_uncertain, 'expected closed_uncertain when source_discontinuity hits pending extrapolation write')
    rig.close()

    -- (6b) Stationary Z1 ship (zero velocity, so outcome_uncertain == false on arrival):
    --      retires cleanly with reacquire_by_index[2]=true -> alignment_failed -> correction_out_of_bounds.
    local rig2 = make_rig({mode = 'multi', continuous_playback = false})
    local st2 = rig2.st
    rig2.step(0.05); rig2.step(0.05)
    local ser2 = rig2.latest_serial()
    rig2.deliver_remote4(ser2, 1, 1000, nil, GEN1)
    rig2.step(0.05)
    rig2.deliver_remote4(ser2, 2, 1000, 0, GEN1)
    rig2.step(0.05)
    rig2.step(0.05) -- settles any readback; stationary ship performs no new write -> outcome_uncertain=false
    assert(rig2.stats().active == true and rig2.stats().closed == false and st2.target_zone == ZONE_1)
    local w2 = #st2.writes
    rig2.deliver_remote4(ser2, 3, 12000, nil, GEN1)
    rig2.step(0.05)
    rig2.deliver_remote4(ser2, 4, 12050, 1000, GEN1)
    rig2.step(0.05)
    assert(rig2.stats().active == false and rig2.stats().closed == false)
    assert(st2.faults[#st2.faults] == 'source_discontinuity')
    assert(rig2.stats().reacquire_align_allowed == true)
    rig2.deliver_remote4(ser2, 5, 12100, 1000, GEN1)
    rig2.step(0.05)
    assert(st2.faults[#st2.faults] == 'alignment_failed' and st2.target_zone == ZONE_1)
    local refusals_before = rig2.stats().refusals_over_50m
    rig2.deliver_remote4(ser2, 6, 12150, 1000, GEN1)
    rig2.step(0.05)
    assert(rig2.stats().refusals_over_50m == refusals_before + 1 and #st2.writes == w2 and st2.target_zone == ZONE_1)
    rig2.close()
end

print('Sector re-entry different-zone radar placement fixture passed (all failure modes + control verified)')
