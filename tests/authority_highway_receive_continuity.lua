-- Offline LuaJIT regression suite for receive-side continuity across suspend/resume,
-- sector change, delayed pre-suspend ACKs/MD replies, radar eligibility, and END revocation.
-- Synthetic/mocked FFI + real authority receive Lua modules only; never launches X4.

local resolve = dofile('tools/dev/authority_registry_resolve_string.lua')
X4LAN_RESOLVE_STRING = resolve
X4LAN_MOTION_BUFFER = dofile('src/authority/lua/motion_buffer.lua')
dofile('src/authority/lua/motion_playback.lua')
dofile('src/authority/lua/company_hull_playback.lua')
local adapter_mod = dofile('src/authority/lua/company_hull_playback_x4.lua')
local observer_mod = dofile('src/authority/lua/company_cockpit_observer.lua')
local playback_mod = dofile('src/authority/lua/company_cockpit_playback.lua')
local stream_mod = dofile('src/authority/lua/company_observer_stream.lua')
local native_readback = dofile('tests/authority_native_pose_readback.lua')

local EPOCH = ('a'):rep(32)
local GEN1 = ('1'):rep(32)
local NONCE = ('f'):rep(32)
local PREFIX = 'C|lease123|localgen|'
local OWN_INDEX, REMOTE_INDEX = 1, 2
local OWN_ACTOR, REMOTE_ACTOR = 100, 200
local SECTOR_A, SECTOR_B = 10, 20
local ZONE_A, ZONE_B = 30, 40
local SECTOR_A_MACRO = 'cluster_06_sector002_macro'
local SECTOR_B_MACRO = 'cluster_06_sector001_macro'

local function make_receive_rig(mode, opts)
    opts = opts or {}
    local pinned = {epoch = EPOCH, issued_count = 10, nonce = NONCE}
    local st = {
        now = 10.0, gt = 50.0, paused = false, map_open = false,
        own_sector = SECTOR_A, remote_sector = SECTOR_A,
        hud_target = opts.hud_target, remote_on_screen = true,
        remote_visible = true, remote_dist = 800, radar_range = 40000,
        poses = {
            [OWN_ACTOR] = {x = 0, y = 0, z = 0, yaw = 0, pitch = 0, roll = 0},
            [REMOTE_ACTOR] = {x = 100, y = 0, z = 0, yaw = 0.1, pitch = 0.2, roll = 0.3},
        },
        pending_write = nil, writes = 0, readbacks = 0,
        events = {}, faults = {}, incoming = {}, sent = {},
        md_requests = {}, md_handler = nil,
    }

    Menus = {{name = 'MapMenu', shown = false}}
    DebugError = function() end
    GetCurRealTime = function() return st.now end
    GetPlayerTarget = function() return st.hud_target and tostring(st.hud_target) or nil end
    ConvertStringToLuaID = function(s) return tostring(s) end
    ConvertIDTo64Bit = function(s) return tonumber(s) end
    X4LAN_RESOLVE_STRING = {
        parse_hex = function(s) return tonumber(s) end,
        actor_u64 = function(v) return tonumber(v) end,
    }
    function GetComponentData(id, f1, f2)
        if id == tostring(SECTOR_A) and f1 == 'macro' then return SECTOR_A_MACRO end
        if id == tostring(SECTOR_B) and f1 == 'macro' then return SECTOR_B_MACRO end
        if id == tostring(OWN_ACTOR) and f1 == 'maxradarrange' then return st.radar_range end
        if id == tostring(REMOTE_ACTOR) then
            if f1 == 'owner' and f2 == 'isdocked' then
                return 'player', false, false, false, nil, nil, false
            end
            return 'player', true, st.remote_visible, false, false, false, nil, nil, false
        end
        return nil
    end
    RegisterEvent = function(name, cb)
        assert(name == 'X4AuthorityCompanyCockpitObserver.Result')
        st.md_handler = cb
        return true
    end
    AddUITriggeredEvent = function(screen, control, args)
        assert(screen == 'X4AuthorityCompanyCockpitObserver' and control == 'Read')
        st.md_requests[#st.md_requests + 1] = args
        return true
    end
    package.loaded.ffi = {
        NULL = {}, typeof = function() return true end, cdef = function() end,
        string = function(v) return v end,
        new = function(kind, val) return kind == 'UIPosRot[1]' and {[0] = {}} or val end,
        C = {
            IsPlayerValid = function() return true end,
            IsGamePaused = function() return st.paused end,
            IsHUDActive = function() return true end,
            IsExternalTargetMode = function() return false end,
            IsExternalViewActive = function() return false end,
            IsValidComponent = function(id) return id ~= 0 end,
            IsComponentOperational = function(id) return id == OWN_ACTOR or id == REMOTE_ACTOR end,
            IsComponentClass = function(id, cls)
                if cls == 'sector' then return id == SECTOR_A or id == SECTOR_B end
                if cls == 'zone' then return id == ZONE_A or id == ZONE_B end
                return id == OWN_ACTOR or id == REMOTE_ACTOR
            end,
            GetPlayerControlledShipID = function() return OWN_ACTOR end,
            GetPlayerOccupiedShipID = function() return OWN_ACTOR end,
            GetPlayerContainerID = function() return OWN_ACTOR end,
            GetContextByClass = function(id, cls)
                local sec = id == OWN_ACTOR and st.own_sector or st.remote_sector
                if cls == 'sector' then
                    if id == ZONE_A then return SECTOR_A end
                    if id == ZONE_B then return SECTOR_B end
                    return sec
                end
                return sec == SECTOR_A and ZONE_A or ZONE_B
            end,
            GetObjectIDCode = function(id) return id == REMOTE_ACTOR and 'PLB-002' or 'OWN-001' end,
            GetComponentScreenPosition = function() return {onScreen = st.remote_on_screen} end,
            GetDistanceBetween = function() return st.remote_dist end,
            GetObjectPositionInSector = function(id) return st.poses[id] end,
            GetZoneAt = function(sec) return sec == SECTOR_A and ZONE_A or ZONE_B end,
            SetObjectSectorPos = function(id, sec, pose)
                assert(id == REMOTE_ACTOR, 'never write own ship')
                st.pending_write = {actor = id, pose = pose}
                st.writes = st.writes + 1
            end,
        },
    }

    -- Mirrors company_motion_source.lua:172: available() checks IsPlayerValid/IsGamePaused/actor/save, NOT running.
    local function available()
        return not st.paused
    end

    local cockpit_reader, pilot_roster
    if mode == 'multi' then
        local multi = observer_mod.new_multi_x4(pinned, OWN_INDEX, available, {
            max_pilots = 1, read_radar_range = opts.read_radar_range == true, clock = function() return st.now end,
        })
        cockpit_reader = multi.readers.cockpit
        pilot_roster = multi
    else
        cockpit_reader = observer_mod.new_x4(pinned, OWN_INDEX, available, {
            radar_fallback = true, target_index = REMOTE_INDEX, clock = function() return st.now end,
        })
    end

    local map_reader = {tick = function() return nil end, matches = function() return false end, close = function() end}
    local adapter = adapter_mod.new_x4({
        enabled = true, pinned = pinned, own_index = OWN_INDEX, observer = cockpit_reader, guard = available,
    })
    local ctrl
    if mode == 'multi' then
        ctrl = playback_mod.new_multi({
            enabled = true, slot_names = {'cockpit'}, own_index = OWN_INDEX,
            allow_reacquire_align = true, adapters = {cockpit = adapter},
            clock = function() return st.now end, game = function() return st.gt end,
            paused = function() return st.paused end,
            record = function(ev)
                if ev.kind == 'readback' or ev.kind == 'alignment_readback' then
                    st.readbacks = st.readbacks + 1
                end
                return true
            end,
            fault = function(reason) st.faults[#st.faults + 1] = tostring(reason) end,
            on_event = function(kind) st.events[#st.events + 1] = tostring(kind) end,
        })
    else
        ctrl = playback_mod.new({
            enabled = true, slot = 'cockpit', own_index = OWN_INDEX, target_index = REMOTE_INDEX,
            allow_reacquire_align = true, adapter = adapter,
            clock = function() return st.now end, game = function() return st.gt end,
            paused = function() return st.paused end,
            record = function(ev)
                if ev.kind == 'readback' or ev.kind == 'alignment_readback' then
                    st.readbacks = st.readbacks + 1
                end
                return true
            end,
            fault = function(reason) st.faults[#st.faults + 1] = tostring(reason) end,
            on_event = function(kind) st.events[#st.events + 1] = tostring(kind) end,
        })
    end

    local stream = stream_mod.new({cockpit = cockpit_reader, map = map_reader}, EPOCH, {
        receive = function() return table.remove(st.incoming, 1) end,
        send = function(_, msg) st.sent[#st.sent + 1] = msg:sub(#PREFIX + 1); return true end,
    }, PREFIX, function() return st.now end, ctrl, pilot_roster)

    local rig = {st = st, reader = cockpit_reader, ctrl = ctrl, stream = stream}

    function rig.reply_md(request_id, sector_macro, rmode, radar_range_m)
        if mode == 'multi' then
            local row
            if sector_macro then
                local entry = table.concat({REMOTE_INDEX, '0xc8', sector_macro, 'PLB-002', rmode or 'radar'}, ',')
                row = table.concat({request_id, EPOCH, 'MULTI', '1', entry}, '|')
            else
                row = table.concat({request_id, EPOCH, 'MULTI', '0', '-'}, '|')
            end
            if opts.read_radar_range then
                row = row .. '|' .. tostring(radar_range_m or 40000)
            end
            st.md_handler(nil, row)
        else
            local row
            if sector_macro then
                row = table.concat({request_id, EPOCH, 'OBSERVED', REMOTE_INDEX, '0xc8',
                                    sector_macro, 'PLB-002', rmode or 'radar'}, '|')
            else
                row = table.concat({request_id, EPOCH, 'UNAVAILABLE', '0', '0', '0', '0', 'none'}, '|')
            end
            st.md_handler(nil, row)
        end
    end

    function rig.latest_serial()
        for i = #st.sent, 1, -1 do
            local s = st.sent[i]:match('^VIEW|cockpit|(%d+)|')
            if s then return tonumber(s) end
        end
        return 0
    end

    function rig.step(dt, running)
        st.now = st.now + dt
        if not st.paused then st.gt = st.gt + dt end
        if st.pending_write then
            st.poses[st.pending_write.actor] = native_readback(st.pending_write.pose)
            st.pending_write = nil
        end
        stream:tick(running ~= false)
    end

    function rig.ingest_remote4(serial, seq, sector_macro, x, vx, gen, arrival)
        local v1, v2, v3 = '-', '-', '-'
        if vx ~= nil then v1, v2, v3 = tostring(vx), '0', '0' end
        st.incoming[#st.incoming + 1] = PREFIX .. table.concat({
            'REMOTE4', 'cockpit', tostring(serial), EPOCH, tostring(REMOTE_INDEX), gen or GEN1,
            tostring(seq), sector_macro, tostring(x), '0', '0', v1, v2, v3,
            tostring(st.gt), tostring(st.now), tostring(arrival or st.now), '0.1', '0.2', '0.3',
        }, '|')
    end

    function rig.ingest_end(serial, sector_macro, gen)
        st.incoming[#st.incoming + 1] = PREFIX .. table.concat({
            'END', 'cockpit', tostring(serial), EPOCH, tostring(REMOTE_INDEX), gen or GEN1, sector_macro,
        }, '|')
    end

    function rig.seen_count(serial, sector_macro)
        local n = 0
        local pat = '^SEEN4?|cockpit|' .. tostring(serial) .. '|'
        for _, m in ipairs(st.sent) do
            if m:match(pat) and m:find('|' .. sector_macro .. '|', 1, true) then
                n = n + 1
            end
        end
        return n
    end

    function rig.reply_pending_live()
        if #st.md_requests > (rig._replied or 0) then
            local req = st.md_requests[#st.md_requests]
            rig._replied = #st.md_requests
            local sec = st.remote_sector == SECTOR_A and SECTOR_A_MACRO or SECTOR_B_MACRO
            if st.own_sector == st.remote_sector and st.remote_visible and st.remote_dist <= st.radar_range then
                rig.reply_md(req.request_id, sec, 'radar')
            else
                rig.reply_md(req.request_id, nil)
            end
        end
    end

    function rig.close()
        stream:close()
    end

    return rig
end

-- =============================================================================
-- Case R1: Radar eligibility across suspend/resume + sector change + delayed
-- pre-suspend MD replies (both M.new_multi_x4 and M.new_x4).
--   (a) Documents Gap #2: company_observer_stream:tick(false) skips reader:tick()
--       without resetting company_cockpit_observer, leaving a pre-suspend pending
--       MD query armed across suspend + resume in sector B for up to FRESHNESS (0.45 s)
--       and allowing a reply arriving while running==false (before IsGamePaused) to
--       populate the observer slot while suspended.
--   (b) Verifies fenced behavior: verify_radar_actor rejects stale sector A on
--       pending req_pre; once sector B radar eligibility + fresh sector B packet are
--       established, a delayed pre-suspend MD reply (req_pre) and delayed pre-suspend
--       REMOTE4 (serial=1, sector A) are both ignored without clearing sector B radar
--       eligibility or disrupting SEEN4/playback.
-- =============================================================================
for _, mode in ipairs({'multi', 'single'}) do
    local rig = make_receive_rig(mode, {read_radar_range = mode == 'multi'})
    local st = rig.st

    -- 1. Pre-suspend in sector A: issue req_pre (delayed, no reply yet).
    rig.step(0.0, true)
    assert(#st.md_requests == 1)
    local req_pre = st.md_requests[1].request_id

    -- 2. Suspend (running=false) at t=10.05 while req_pre is still in flight.
    rig.step(0.05, false)
    assert(rig.latest_serial() == 1)

    -- 3. Both ships move to sector B, then resume at t=10.16 (past INTERVAL=0.15 s,
    --    still < FRESHNESS=0.45 s). Gap #2: req_pre remains pending, blocking a fresh
    --    sector B MD query until req_pre replies or expires at t=10.45!
    st.own_sector, st.remote_sector = SECTOR_B, SECTOR_B
    st.poses[REMOTE_ACTOR] = {x = 500, y = 0, z = 0, yaw = 0.1, pitch = 0.2, roll = 0.3}
    rig.step(0.11, true) -- t=10.16
    assert(#st.md_requests == 1, mode .. ': pre-suspend req_pre blocks fresh sector B query at t=10.16')
    rig.step(0.28, true) -- t=10.44
    assert(#st.md_requests == 1, mode .. ': pre-suspend req_pre still blocks sector B query at t=10.44')

    -- Delayed pre-suspend req_pre replies with sector A at t=10.44:
    -- verify_radar_actor must reject stale sector A (zero stale radar leak).
    rig.reply_md(req_pre, SECTOR_A_MACRO, 'radar')
    assert(rig.reader:current() == nil, mode .. ': stale sector A reply must not certify radar in sector B')

    -- Next tick at t=10.45 issues fresh sector B query req_post and establishes radar eligibility.
    rig.step(0.01, true) -- t=10.45
    assert(#st.md_requests == 2, mode .. ': fresh sector B query issued once req_pre cleared')
    local req_post = st.md_requests[2].request_id
    rig.reply_md(req_post, SECTOR_B_MACRO, 'radar')
    rig.step(0.05, true) -- t=10.50: publishes VIEW|cockpit|<ser_b>|...|sector B
    local ser_b = rig.latest_serial()
    assert(ser_b >= 2 and rig.reader:current().sector_macro == SECTOR_B_MACRO)

    -- Fresh sector B REMOTE4 packets establish playback and SEEN4 receipts.
    rig.ingest_remote4(ser_b, 1, SECTOR_B_MACRO, 500, nil)
    rig.step(0.05, true)
    rig.ingest_remote4(ser_b, 2, SECTOR_B_MACRO, 502, 20)
    rig.step(0.05, true)
    rig.step(0.05, true)
    local writes_before = st.writes
    assert(writes_before >= 1 and rig.seen_count(ser_b, SECTOR_B_MACRO) == 2)

    -- Delayed pre-suspend req_pre MD reply AND delayed pre-suspend REMOTE4 (serial=1, sector A)
    -- arriving AFTER fresh sector B packets must NOT clear sector B radar eligibility or leak SEEN4.
    rig.reply_md(req_pre, SECTOR_A_MACRO, 'radar')
    rig.ingest_remote4(1, 1, SECTOR_A_MACRO, 100, 160)
    rig.step(0.05, true)
    assert(rig.reader:current() ~= nil and rig.reader:current().sector_macro == SECTOR_B_MACRO,
        mode .. ': delayed pre-suspend req_pre must not clear established sector B radar eligibility')
    assert(rig.seen_count(1, SECTOR_A_MACRO) == 0,
        mode .. ': delayed pre-suspend REMOTE4 must not emit SEEN4')

    -- Subsequent fresh sector B packet continues moving playback cleanly.
    rig.ingest_remote4(ser_b, 3, SECTOR_B_MACRO, 504, 20)
    rig.step(0.05, true)
    rig.step(0.05, true)
    assert(st.writes > writes_before and rig.seen_count(ser_b, SECTOR_B_MACRO) == 3)
    rig.close()
end

-- Subcase R1c (Gap #2b): while suspended (running=false, before IsGamePaused flips true),
-- available() does not check running, so a delayed pre-suspend MD reply still populates
-- company_cockpit_observer while suspended (cleared on resume if sector changed via validate_actor).
do
    local rig = make_receive_rig('multi')
    local st = rig.st
    rig.step(0.0, true)
    local req_pre = st.md_requests[1].request_id
    rig.step(0.05, false) -- suspended (running=false), st.paused still false
    rig.reply_md(req_pre, SECTOR_A_MACRO, 'radar')
    -- Populated while suspended!
    assert(rig.reader:current() ~= nil and rig.reader:current().sector_macro == SECTOR_A_MACRO)
    -- Moving to sector B before resume: validate_actor still rejects stale sector A on resume.
    st.own_sector, st.remote_sector = SECTOR_B, SECTOR_B
    rig.step(0.05, true)
    assert(rig.reader:current() == nil)
    rig.close()
end

-- Subcase R1d: HUD->hudmap last_hud_target cannot carry sector A HUD target into sector B.
do
    local rig = make_receive_rig('multi', {hud_target = REMOTE_ACTOR})
    local st = rig.st
    rig.step(0.0, true)
    rig.reply_md(st.md_requests[1].request_id, SECTOR_A_MACRO, 'hud')
    rig.step(0.05, true)
    assert(rig.reader:current().sector_macro == SECTOR_A_MACRO and rig.reader:mode() == 'hud')
    -- Suspend, open map, move both to sector B, resume: hudmap must NOT treat sector A last_hud_target as valid.
    rig.step(0.05, false)
    Menus[1].shown = true
    st.own_sector, st.remote_sector = SECTOR_B, SECTOR_B
    rig.step(0.16, true)
    assert(rig.reader:current() == nil)
    assert(st.md_requests[2].hud_mode == 'none', 'sector A last_hud_target must not authorize sector B hudmap')
    rig.close()
end

-- =============================================================================
-- Case R2 (Gap #1): END emitted on remote pilot sector change or server pause/resume
-- under a still-live grant generation (GEN1) permanently blacklists (index, GEN1)
-- in company_cockpit_playback.lua:334 (mark_revoked), while company_observer_stream.lua
-- still confirms fresh sector B packets with SEEN4!
-- Also verifies the contrast: when END arrives AFTER Lua bumped slot.serial on suspend,
-- stale END is ignored and fresh sector B playback under the same GEN1 succeeds.
-- =============================================================================
for _, mode in ipairs({'multi', 'single'}) do
    -- (R2a) END arrives while Lua is still on serial_a (before suspend bumps serial):
    -- reproduces permanent 'revoked_generation' lockout on fresh sector B packets under live GEN1.
    do
        local rig = make_receive_rig(mode)
        local st = rig.st
        rig.step(0.0, true); rig.reply_pending_live(); rig.step(0.05, true)
        local ser_a = rig.latest_serial()
        assert(ser_a >= 1 and rig.reader:current().sector_macro == SECTOR_A_MACRO)

        rig.ingest_remote4(ser_a, 1, SECTOR_A_MACRO, 100, nil, GEN1)
        rig.step(0.05, true); rig.reply_pending_live()
        rig.ingest_remote4(ser_a, 2, SECTOR_A_MACRO, 102, 20, GEN1)
        rig.step(0.05, true); rig.reply_pending_live()
        rig.step(0.05, true); rig.reply_pending_live()
        local writes_a = st.writes
        assert(writes_a >= 1)

        -- Python observer emits END|cockpit|ser_a|...|GEN1|sector_a (as on remote sector change
        -- via company_motion_service.py:674 or server pause via company_motion_client.py:243).
        rig.ingest_end(ser_a, SECTOR_A_MACRO, GEN1)
        rig.step(0.05, true); rig.reply_pending_live()

        -- Now observer suspends, moves to sector B, resumes, and reacquires Pilot 2 on radar.
        rig.step(0.05, false)
        st.own_sector, st.remote_sector = SECTOR_B, SECTOR_B
        st.poses[REMOTE_ACTOR] = {x = 500, y = 0, z = 0, yaw = 0.1, pitch = 0.2, roll = 0.3}
        rig.step(0.16, true); rig.reply_pending_live(); rig.step(0.05, true)
        local ser_b = rig.latest_serial()
        assert(ser_b > ser_a and rig.reader:current().sector_macro == SECTOR_B_MACRO)

        -- Fresh sector B packets arrive under the SAME live grant GEN1:
        -- stream confirms SEEN4 (radar eligible), yet cockpit playback permanently rejects all 3!
        rig.ingest_remote4(ser_b, 3, SECTOR_B_MACRO, 500, nil, GEN1)
        rig.step(0.05, true); rig.reply_pending_live()
        rig.ingest_remote4(ser_b, 4, SECTOR_B_MACRO, 502, 20, GEN1)
        rig.step(0.05, true); rig.reply_pending_live()
        rig.ingest_remote4(ser_b, 5, SECTOR_B_MACRO, 504, 20, GEN1)
        rig.step(0.05, true); rig.reply_pending_live()
        rig.step(0.05, true); rig.reply_pending_live()

        local cstats = mode == 'multi' and rig.ctrl:slot_stats('cockpit') or rig.ctrl:stats()
        assert(rig.seen_count(ser_b, SECTOR_B_MACRO) == 3,
            mode .. ': stream still emitted SEEN4 for all 3 sector B packets')
        assert(cstats.generation_rejections == 3,
            mode .. ': expected 3 revoked_generation rejections, got ' .. tostring(cstats.generation_rejections))
        assert(st.writes == writes_a,
            mode .. ': playback permanently frozen in sector B after live-generation END')
        rig.close()
    end

    -- (R2b) Contrast: if Lua suspends FIRST (bumping serial) before delayed END|ser_a arrives,
    -- company_observer_stream.lua:195 ignores the stale END and fresh sector B playback under GEN1 works.
    do
        local rig = make_receive_rig(mode)
        local st = rig.st
        rig.step(0.0, true); rig.reply_pending_live(); rig.step(0.05, true)
        local ser_a = rig.latest_serial()

        rig.ingest_remote4(ser_a, 1, SECTOR_A_MACRO, 100, nil, GEN1)
        rig.step(0.05, true); rig.reply_pending_live()
        rig.ingest_remote4(ser_a, 2, SECTOR_A_MACRO, 102, 20, GEN1)
        rig.step(0.05, true); rig.reply_pending_live()
        rig.step(0.05, true); rig.reply_pending_live()
        local writes_a = st.writes
        assert(writes_a >= 1)

        -- Suspend first (serial advances), then move to sector B and reacquire radar.
        rig.step(0.05, false)
        st.own_sector, st.remote_sector = SECTOR_B, SECTOR_B
        st.poses[REMOTE_ACTOR] = {x = 500, y = 0, z = 0, yaw = 0.1, pitch = 0.2, roll = 0.3}
        rig.step(0.16, true); rig.reply_pending_live(); rig.step(0.05, true)
        local ser_b = rig.latest_serial()
        assert(ser_b > ser_a)

        -- Delayed END from pre-suspend serial_a arrives AFTER sector B reacquisition: ignored!
        rig.ingest_end(ser_a, SECTOR_A_MACRO, GEN1)
        rig.ingest_remote4(ser_b, 3, SECTOR_B_MACRO, 500, nil, GEN1)
        rig.step(0.05, true); rig.reply_pending_live()
        rig.ingest_remote4(ser_b, 4, SECTOR_B_MACRO, 502, 20, GEN1)
        rig.step(0.05, true); rig.reply_pending_live()
        rig.step(0.05, true); rig.reply_pending_live()

        local cstats = mode == 'multi' and rig.ctrl:slot_stats('cockpit') or rig.ctrl:stats()
        assert(cstats.generation_rejections == 0)
        assert(st.writes > writes_a, mode .. ': fresh sector B playback succeeds when stale END did not revoke GEN1')
        rig.close()
    end
end

print('highway receive-side continuity, radar eligibility, and END revocation checks passed')
