-- Offline LuaJIT regression suite for receive-side continuity across suspend/resume,
-- sector change, delayed pre-suspend ACKs/MD replies, radar eligibility (Gap #2 fix),
-- and END revocation documentation (Gap #1, owned separately by Astra).
-- Synthetic/mocked FFI + real authority receive Lua modules only; never launches X4.

local resolve = dofile('tools/dev/authority_registry_resolve_string.lua')
X4LAN_RESOLVE_STRING = resolve
X4LAN_MOTION_BUFFER = dofile('src/authority/lua/motion_buffer.lua')
dofile('src/authority/lua/motion_playback.lua')
dofile('src/authority/lua/company_hull_playback.lua')
local adapter_mod = dofile('src/authority/lua/company_hull_playback_x4.lua')
local observer_mod = dofile('src/authority/lua/company_cockpit_observer.lua')
local target_mod = dofile('src/authority/lua/company_observer_target.lua')
local playback_mod = dofile('src/authority/lua/company_cockpit_playback.lua')
local stream_mod = dofile('src/authority/lua/company_observer_stream.lua')
local source_mod = dofile('src/authority/lua/company_motion_source.lua')
local native_readback = dofile('tests/authority_native_pose_readback.lua')

local EPOCH = ('a'):rep(32)
local GEN1 = ('1'):rep(32)
local NONCE = ('f'):rep(32)
local PREFIX = 'C|lease123|localgen|'
local OWN_INDEX = 1
local OWN_ACTOR = 100
local SECTOR_A, SECTOR_B = 10, 20
local ZONE_A, ZONE_B = 30, 40
local SECTOR_A_MACRO = 'cluster_06_sector002_macro'
local SECTOR_B_MACRO = 'cluster_06_sector001_macro'

local function make_receive_rig(mode, opts)
    opts = opts or {}
    local max_pilots = mode == 'multi' and (opts.max_pilots or 3) or 1
    local slot_names = mode == 'multi' and ({'cockpit', 'cockpit2', 'cockpit3'}) or {'cockpit'}
    local active_slot_names = {}
    for k = 1, max_pilots do active_slot_names[k] = slot_names[k] end

    local pinned = {epoch = EPOCH, issued_count = 10, nonce = NONCE}
    local ships = {
        [200] = {index = 2, hex = '0xc8', code = 'PLB-002', sector = SECTOR_A, dist = 800,
                 owner = 'player', known = true, visible = true, stored = false,
                 docked = false, docking = false, pilot = nil, assigned = nil, ai = false,
                 pose = {x = 100, y = 0, z = 0, yaw = 0.1, pitch = 0.2, roll = 0.3}},
        [201] = {index = 3, hex = '0xc9', code = 'PLC-003', sector = SECTOR_A, dist = 1200,
                 owner = 'player', known = true, visible = true, stored = false,
                 docked = false, docking = false, pilot = nil, assigned = nil, ai = false,
                 pose = {x = 200, y = 0, z = 0, yaw = 0.1, pitch = 0.2, roll = 0.3}},
        [202] = {index = 4, hex = '0xca', code = 'PLD-004', sector = SECTOR_A, dist = 1600,
                 owner = 'player', known = true, visible = true, stored = false,
                 docked = false, docking = false, pilot = nil, assigned = nil, ai = false,
                 pose = {x = 300, y = 0, z = 0, yaw = 0.1, pitch = 0.2, roll = 0.3}},
    }
    local st = {
        now = 10.0, gt = 50.0, paused = false, map_open = false,
        own_sector = SECTOR_A, hud_target = opts.hud_target, remote_on_screen = true,
        radar_range = 40000, ships = ships,
        own_pose = {x = 0, y = 0, z = 0, yaw = 0, pitch = 0, roll = 0},
        pending_writes = {}, writes = 0, writes_by_actor = {}, readbacks = 0,
        withdrawals = {}, events = {}, faults = {}, incoming = {}, sent = {},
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
        local ship = ships[tonumber(id)]
        if ship then
            if f1 == 'owner' and f2 == 'isdocked' then
                return ship.owner, ship.docked, ship.docking, ship.stored, ship.pilot, ship.assigned, ship.ai
            end
            return ship.owner, ship.known, ship.visible, ship.stored,
                ship.docked, ship.docking, ship.pilot, ship.assigned, ship.ai
        end
        return nil
    end
    RegisterEvent = function(name, cb)
        if name == 'X4AuthorityCompanyCockpitObserver.Result' then
            st.md_handler = cb
        end
        return true
    end
    AddUITriggeredEvent = function(screen, control, args)
        if screen == 'X4AuthorityCompanyCockpitObserver' and control == 'Read' then
            st.md_requests[#st.md_requests + 1] = args
        end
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
            IsComponentOperational = function(id) return id == OWN_ACTOR or ships[id] ~= nil end,
            IsComponentClass = function(id, cls)
                if cls == 'sector' then return id == SECTOR_A or id == SECTOR_B end
                if cls == 'zone' then return id == ZONE_A or id == ZONE_B end
                return id == OWN_ACTOR or ships[id] ~= nil
            end,
            GetPlayerControlledShipID = function() return OWN_ACTOR end,
            GetPlayerOccupiedShipID = function() return OWN_ACTOR end,
            GetPlayerContainerID = function() return OWN_ACTOR end,
            GetContextByClass = function(id, cls)
                local sec
                if id == OWN_ACTOR then sec = st.own_sector
                elseif ships[id] then sec = ships[id].sector
                elseif id == ZONE_A then sec = SECTOR_A
                elseif id == ZONE_B then sec = SECTOR_B
                else sec = 0 end
                if cls == 'sector' then return sec end
                return sec == SECTOR_A and ZONE_A or ZONE_B
            end,
            GetObjectIDCode = function(id)
                if id == OWN_ACTOR then return 'OWN-001' end
                return ships[id] and ships[id].code or nil
            end,
            GetComponentScreenPosition = function() return {onScreen = st.remote_on_screen} end,
            GetDistanceBetween = function(_, id) return ships[id] and ships[id].dist or 999999 end,
            GetObjectPositionInSector = function(id)
                return id == OWN_ACTOR and st.own_pose or (ships[id] and ships[id].pose or nil)
            end,
            GetZoneAt = function(sec) return sec == SECTOR_A and ZONE_A or ZONE_B end,
            SetObjectSectorPos = function(id, sec, pose)
                assert(id ~= OWN_ACTOR and ships[id] ~= nil, 'never write own ship')
                st.pending_writes[id] = pose
                st.writes = st.writes + 1
                st.writes_by_actor[id] = (st.writes_by_actor[id] or 0) + 1
            end,
        },
    }

    -- Intentionally depends ONLY on not st.paused (not stream running), proving suspend()
    -- cancels pending MD queries even when set_running(false) fires before IsGamePaused().
    local function available()
        return not st.paused
    end

    local readers, pilot_roster, multi_obj
    if mode == 'multi' then
        multi_obj = observer_mod.new_multi_x4(pinned, OWN_INDEX, available, {
            max_pilots = max_pilots, read_radar_range = opts.read_radar_range == true,
            clock = function() return st.now end,
        })
        pilot_roster = multi_obj
        readers = {}
        for _, name in ipairs(active_slot_names) do readers[name] = multi_obj.readers[name] end
    else
        local cockpit = observer_mod.new_x4(pinned, OWN_INDEX, available, {
            radar_fallback = true, target_index = 2, clock = function() return st.now end,
            on_withdrawal = function(reason) st.withdrawals[#st.withdrawals + 1] = reason end,
        })
        readers = {cockpit = cockpit}
    end

    local map_reader = {tick = function() return nil end, matches = function() return false end, close = function() end}
    local stream_readers = {map = map_reader}
    local adapters = {}
    for _, name in ipairs(active_slot_names) do
        stream_readers[name] = readers[name]
        adapters[name] = adapter_mod.new_x4({
            enabled = true, pinned = pinned, own_index = OWN_INDEX, observer = readers[name], guard = available,
        })
    end

    local ctrl
    if mode == 'multi' then
        ctrl = playback_mod.new_multi({
            enabled = true, slot_names = active_slot_names, own_index = OWN_INDEX,
            allow_reacquire_align = true, adapters = adapters,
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
            enabled = true, slot = 'cockpit', own_index = OWN_INDEX, target_index = 2,
            allow_reacquire_align = true, adapter = adapters.cockpit,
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

    local stream = stream_mod.new(stream_readers, EPOCH, {
        receive = function() return table.remove(st.incoming, 1) end,
        send = function(_, msg) st.sent[#st.sent + 1] = msg:sub(#PREFIX + 1); return true end,
    }, PREFIX, function() return st.now end, ctrl, pilot_roster)

    local rig = {
        st = st, readers = readers, reader = readers.cockpit,
        multi = multi_obj, ctrl = ctrl, stream = stream,
    }

    function rig.reply_md(request_id, entries, radar_range_m)
        if mode == 'multi' then
            local chunks = {}
            for _, item in ipairs(entries or {}) do
                chunks[#chunks + 1] = table.concat({
                    tostring(item.index), item.hex, item.sector_macro, item.code, item.mode or 'radar',
                }, ',')
            end
            local body = #chunks > 0 and table.concat(chunks, ';') or '-'
            local row = table.concat({request_id, EPOCH, 'MULTI', tostring(#chunks), body}, '|')
            if opts.read_radar_range then
                row = row .. '|' .. tostring(radar_range_m or st.radar_range)
            end
            st.md_handler(nil, row)
        else
            local item = entries and entries[1]
            local row
            if item then
                row = table.concat({request_id, EPOCH, 'OBSERVED', tostring(item.index), item.hex,
                                    item.sector_macro, item.code, item.mode or 'radar'}, '|')
            else
                row = table.concat({request_id, EPOCH, 'UNAVAILABLE', '0', '0', '0', '0', 'none'}, '|')
            end
            st.md_handler(nil, row)
        end
    end

    function rig.ship_entry(actor_id, sector_macro, rmode)
        local s = ships[actor_id]
        return {
            index = s.index, hex = s.hex, code = s.code,
            sector_macro = sector_macro or (s.sector == SECTOR_A and SECTOR_A_MACRO or SECTOR_B_MACRO),
            mode = rmode or 'radar',
        }
    end

    function rig.latest_serial(slot_name)
        local pat = '^VIEW|' .. (slot_name or 'cockpit') .. '|(%d+)|'
        for i = #st.sent, 1, -1 do
            local s = st.sent[i]:match(pat)
            if s then return tonumber(s) end
        end
        return 0
    end

    function rig.step(dt, running)
        st.now = st.now + dt
        if not st.paused then st.gt = st.gt + dt end
        for id, pose in pairs(st.pending_writes) do
            ships[id].pose = native_readback(pose)
        end
        st.pending_writes = {}
        stream:tick(running ~= false)
    end

    function rig.ingest_remote4(slot_name, serial, index, seq, sector_macro, x, vx, gen, arrival)
        local v1, v2, v3 = '-', '-', '-'
        if vx ~= nil then v1, v2, v3 = tostring(vx), '0', '0' end
        st.incoming[#st.incoming + 1] = PREFIX .. table.concat({
            'REMOTE4', slot_name, tostring(serial), EPOCH, tostring(index), gen or GEN1,
            tostring(seq), sector_macro, tostring(x), '0', '0', v1, v2, v3,
            tostring(st.gt), tostring(st.now), tostring(arrival or st.now), '0.1', '0.2', '0.3',
        }, '|')
    end

    function rig.ingest_end(slot_name, serial, index, sector_macro, gen)
        st.incoming[#st.incoming + 1] = PREFIX .. table.concat({
            'END', slot_name, tostring(serial), EPOCH, tostring(index), gen or GEN1, sector_macro,
        }, '|')
    end

    function rig.seen_count(slot_name, serial, sector_macro)
        local n = 0
        local pat = '^SEEN4?|' .. slot_name .. '|' .. tostring(serial) .. '|'
        for _, m in ipairs(st.sent) do
            if m:match(pat) and m:find('|' .. sector_macro .. '|', 1, true) then
                n = n + 1
            end
        end
        return n
    end

    function rig.reply_pending_live(actor_ids)
        if #st.md_requests > (rig._replied or 0) then
            local req = st.md_requests[#st.md_requests]
            rig._replied = #st.md_requests
            local entries = {}
            for _, actor_id in ipairs(actor_ids or {200}) do
                local s = ships[actor_id]
                if s and s.sector == st.own_sector and s.visible and s.dist <= st.radar_range then
                    entries[#entries + 1] = rig.ship_entry(actor_id)
                end
            end
            rig.reply_md(req.request_id, entries)
        end
    end

    function rig.close()
        stream:close()
    end

    return rig
end

-- =============================================================================
-- Case R1 (Gap #2 fix — cross-sector resume, single slot & 3-slot multi):
--   - Suspend cancels pending radar MD queries immediately and clears cached slots.
--   - Old pre-suspend MD replies arriving while suspended (even while IsGamePaused==false)
--     are ignored.
--   - Resume requests fresh radar data promptly on the VERY FIRST tick (even <0.15 s
--     INTERVAL after pre-suspend query), issuing exactly ONE shared MD query across
--     all 3 multi-pilot slots.
--   - Old pre-suspend replies arriving AFTER the new request is issued (both while the
--     new request is pending and after it settles) are ignored without disturbing the
--     new request, radar eligibility, radar_range, SEEN4, or playback.
-- =============================================================================
for _, mode in ipairs({'single', 'multi'}) do
    local rig = make_receive_rig(mode, {max_pilots = 3, read_radar_range = mode == 'multi'})
    local st = rig.st
    if mode == 'multi' then
        assert(rig.multi:set_pilot_roster({2, 3}))
    end

    -- 1. Pre-suspend in sector A: issue req_pre (stays in flight).
    rig.step(0.0, true)
    assert(#st.md_requests == 1, mode .. ': exactly 1 pre-suspend MD query issued')
    local req_pre = st.md_requests[1].request_id

    -- 2. Suspend at t=10.02 (IsGamePaused still false!): cancels req_pre immediately.
    rig.step(0.02, false)
    -- Old reply arriving while suspended MUST be ignored (even before IsGamePaused).
    rig.reply_md(req_pre, {rig.ship_entry(200, SECTOR_A_MACRO), rig.ship_entry(201, SECTOR_A_MACRO)}, 38000)
    assert(rig.readers.cockpit:current() == nil, mode .. ': old reply while suspended must be ignored')
    if mode == 'multi' then
        assert(rig.readers.cockpit2:current() == nil)
        assert(rig.readers.cockpit:current_radar_range(2) == nil)
    else
        assert(#st.withdrawals == 0, 'single: routine suspend must not emit withdrawal noise')
    end

    -- 3. Move ships to sector B and resume promptly at t=10.04 (<0.15 s INTERVAL!):
    --    must immediately issue fresh req_post (NOT stalled up to 0.45 s!).
    st.own_sector = SECTOR_B
    st.ships[200].sector, st.ships[200].pose.x = SECTOR_B, 500
    st.ships[201].sector, st.ships[201].pose.x = SECTOR_B, 600
    st.ships[202].sector, st.ships[202].pose.x = SECTOR_B, 700
    rig.step(0.02, true) -- t=10.04
    assert(#st.md_requests == 2, mode .. ': resume must promptly issue fresh sector B MD query')
    local req_post = st.md_requests[2].request_id
    assert(req_post ~= req_pre)
    if mode == 'multi' then
        assert(st.md_requests[2].pilot1 == 2 and st.md_requests[2].pilot2 == 3 and st.md_requests[2].pilot3 == 0,
            'multi: pilot_roster must be preserved across suspend')
    end

    -- 4. Old req_pre replies arriving AFTER req_post was issued (while req_post is pending!)
    --    must be ignored — including valid-looking sector B payloads or UNAVAILABLE/empty!
    rig.reply_md(req_pre, {rig.ship_entry(200, SECTOR_A_MACRO)}, 30000)
    rig.reply_md(req_pre, {rig.ship_entry(200, SECTOR_B_MACRO)}, 30000)
    rig.reply_md(req_pre, {}, 0)
    assert(rig.readers.cockpit:current() == nil, mode .. ': old reply while req_post pending must be ignored')

    -- 5. Fresh req_post replies with live sector B pilots (1 slot in single, 3 slots in multi).
    local live_entries = mode == 'multi'
        and {rig.ship_entry(200, SECTOR_B_MACRO), rig.ship_entry(201, SECTOR_B_MACRO), rig.ship_entry(202, SECTOR_B_MACRO)}
        or {rig.ship_entry(200, SECTOR_B_MACRO)}
    rig.reply_md(req_post, live_entries, 40000)
    rig.step(0.04, true) -- t=10.08: emits VIEW for sector B
    local ser_b = rig.latest_serial('cockpit')
    assert(ser_b >= 2 and rig.readers.cockpit:current().sector_macro == SECTOR_B_MACRO)
    if mode == 'multi' then
        assert(rig.readers.cockpit2:current().index == 3 and rig.readers.cockpit2:current().sector_macro == SECTOR_B_MACRO)
        assert(rig.readers.cockpit3:current().index == 4 and rig.readers.cockpit3:current().sector_macro == SECTOR_B_MACRO)
        assert(rig.readers.cockpit:current_radar_range(2) == 40000)
        assert(rig.readers.cockpit2:current_radar_range(3) == 40000)
        assert(rig.readers.cockpit3:current_radar_range(4) == 40000)
    end

    -- 6. Fresh sector B REMOTE4 packets establish playback and SEEN4 receipts.
    rig.ingest_remote4('cockpit', ser_b, 2, 1, SECTOR_B_MACRO, 500, nil)
    rig.step(0.04, true) -- t=10.12
    rig.ingest_remote4('cockpit', ser_b, 2, 2, SECTOR_B_MACRO, 502, 20)
    rig.step(0.04, true) -- t=10.16
    rig.step(0.04, true) -- t=10.20 (issues periodic req_3)
    assert(#st.md_requests == 3, mode .. ': periodic req_3 issued after INTERVAL')
    local writes_before = st.writes
    assert(writes_before >= 1 and rig.seen_count('cockpit', ser_b, SECTOR_B_MACRO) == 2)

    -- 7. Delayed pre-suspend req_pre MD reply AND delayed pre-suspend REMOTE4 arriving AFTER
    --    fresh sector B packets (while periodic req_3 is pending!) are ignored.
    rig.reply_md(req_pre, {rig.ship_entry(200, SECTOR_A_MACRO)}, 12000)
    rig.reply_md(req_pre, {}, 0)
    rig.ingest_remote4('cockpit', 1, 2, 1, SECTOR_A_MACRO, 100, 160)
    rig.step(0.04, true) -- t=10.24 (still within 0.25 s radar_range TTL of req_post at t=10.04)
    assert(rig.readers.cockpit:current() ~= nil and rig.readers.cockpit:current().sector_macro == SECTOR_B_MACRO)
    if mode == 'multi' then
        assert(rig.readers.cockpit2:current().index == 3 and rig.readers.cockpit3:current().index == 4)
        assert(rig.readers.cockpit:current_radar_range(2) == 40000)
    end
    assert(rig.seen_count('cockpit', 1, SECTOR_A_MACRO) == 0)

    -- Subsequent fresh sector B packet continues playback cleanly.
    rig.ingest_remote4('cockpit', ser_b, 2, 3, SECTOR_B_MACRO, 504, 20)
    rig.step(0.05, true)
    rig.step(0.05, true)
    assert(st.writes > writes_before and rig.seen_count('cockpit', ser_b, SECTOR_B_MACRO) == 3)
    rig.close()
end

-- =============================================================================
-- Case R2 (Gap #2 fix — two consecutive pauses, single slot & 3-slot multi):
--   Exercises BOTH:
--   (a) Pause 1 -> rapid Resume 1 (req2 still in flight) -> Pause 2 -> rapid Resume 2 (req3),
--       with delayed replies from BOTH req1 and req2 arriving out of order before/during/after req3.
--   (b) Pause 1 -> Resume 1 (req2 completes and establishes bindings) -> Pause 2 (< INTERVAL)
--       -> Resume 2 (promptly issues req3, ignores late req1/req2).
-- =============================================================================
for _, mode in ipairs({'single', 'multi'}) do
    for _, complete_between_pauses in ipairs({false, true}) do
        local rig = make_receive_rig(mode, {max_pilots = 3, read_radar_range = mode == 'multi'})
        local st = rig.st
        if mode == 'multi' then assert(rig.multi:set_pilot_roster({2, 3})) end

        -- Pre-pause 1: issue req1.
        rig.step(0.0, true)
        assert(#st.md_requests == 1)
        local req1 = st.md_requests[1].request_id

        -- Pause 1 (repeated suspended ticks must stay idempotent).
        rig.step(0.02, false)
        rig.step(0.02, false)
        assert(rig.readers.cockpit:current() == nil)

        -- Resume 1 (<0.15 s): promptly issues req2.
        rig.step(0.02, true)
        assert(#st.md_requests == 2)
        local req2 = st.md_requests[2].request_id
        assert(req2 ~= req1)
        if complete_between_pauses then
            local mid_entries = mode == 'multi'
                and {rig.ship_entry(200, SECTOR_A_MACRO), rig.ship_entry(201, SECTOR_A_MACRO)}
                or {rig.ship_entry(200, SECTOR_A_MACRO)}
            rig.reply_md(req2, mid_entries, 35000)
            rig.step(0.02, true)
            assert(rig.readers.cockpit:current() ~= nil)
            if mode == 'multi' then assert(rig.readers.cockpit2:current().index == 3) end
        end

        -- Pause 2 (immediately after Resume 1, well below INTERVAL=0.15 s!):
        -- cancels req2 (or clears req2's established slots) and ignores delayed req1/req2.
        rig.step(0.02, false)
        rig.reply_md(req1, {rig.ship_entry(200, SECTOR_A_MACRO)}, 31000)
        rig.reply_md(req2, {rig.ship_entry(200, SECTOR_A_MACRO)}, 32000)
        assert(rig.readers.cockpit:current() == nil)
        if mode == 'multi' then assert(rig.readers.cockpit2:current() == nil) end

        -- Resume 2 (<0.15 s): promptly issues req3.
        rig.step(0.02, true)
        assert(#st.md_requests == 3, mode .. ': resume 2 must promptly issue req3')
        local req3 = st.md_requests[3].request_id
        assert(req3 ~= req1 and req3 ~= req2)

        -- Delayed req1 and req2 arriving AFTER req3 was issued (while req3 is pending!) are ignored.
        rig.reply_md(req2, {rig.ship_entry(200, SECTOR_A_MACRO)}, 32000)
        rig.reply_md(req1, {rig.ship_entry(200, SECTOR_A_MACRO)}, 31000)
        rig.reply_md(req2, {}, 0)
        assert(rig.readers.cockpit:current() == nil)

        -- Only req3 establishes fresh bindings!
        local final_entries = mode == 'multi'
            and {rig.ship_entry(200, SECTOR_A_MACRO), rig.ship_entry(201, SECTOR_A_MACRO)}
            or {rig.ship_entry(200, SECTOR_A_MACRO)}
        rig.reply_md(req3, final_entries, 40000)
        rig.step(0.02, true)
        assert(rig.readers.cockpit:current().index == 2)
        if mode == 'multi' then
            assert(rig.readers.cockpit2:current().index == 3)
            assert(rig.readers.cockpit:current_radar_range(2) == 40000)
            assert(rig.readers.cockpit:is_active_pilot(2) and rig.readers.cockpit:is_active_pilot(3))
            assert(not rig.readers.cockpit:is_active_pilot(4))
        end

        -- Delayed req1 and req2 arriving AGAIN after req3 settled cannot wipe or downgrade slots.
        rig.reply_md(req1, {}, 0)
        rig.reply_md(req2, {}, 0)
        assert(rig.readers.cockpit:current().index == 2)
        if mode == 'multi' then
            assert(rig.readers.cockpit2:current().index == 3)
            assert(rig.readers.cockpit:current_radar_range(2) == 40000)
        end
        rig.close()
    end
end

-- =============================================================================
-- Case R3 (Gap #2 fix — same-sector resume + actor & roster checks preserved):
--   - Pre-suspend active observation in sector A (with radar_range=30000) MUST NOT be
--     reused on rapid same-sector resume (+0.02 s, well within old 0.45 s FRESHNESS!).
--   - Resume immediately issues a fresh sector A MD query carrying the preserved roster.
--   - Delayed pre-suspend sector A reply is ignored even though sector matches live sector A.
--   - Actor checks reject ineligible ships on the fresh reply (out-of-range, docked,
--     AI-piloted, non-player owner, wrong code, own index) while accepting valid ships.
--   - Roster updates after resume continue to cancel pending queries and reject invalid lists.
--   - Pre-suspend HUD target (last_hud_target) is cleared on suspend even on same-sector resume.
-- =============================================================================
for _, mode in ipairs({'single', 'multi'}) do
    local rig = make_receive_rig(mode, {max_pilots = 3, read_radar_range = mode == 'multi'})
    local st = rig.st
    if mode == 'multi' then assert(rig.multi:set_pilot_roster({2, 3})) end

    -- Establish active sector A bindings pre-suspend (radar_range=30000).
    rig.step(0.0, true)
    local req_pre = st.md_requests[1].request_id
    local init_entries = mode == 'multi'
        and {rig.ship_entry(200, SECTOR_A_MACRO), rig.ship_entry(201, SECTOR_A_MACRO)}
        or {rig.ship_entry(200, SECTOR_A_MACRO)}
    rig.reply_md(req_pre, init_entries, 30000)
    rig.step(0.02, true)
    assert(rig.readers.cockpit:current().sector_macro == SECTOR_A_MACRO)
    if mode == 'multi' then
        assert(rig.readers.cockpit2:current().index == 3)
        assert(rig.readers.cockpit:current_radar_range(2) == 30000)
    end

    -- Suspend at t=10.04 and resume in the SAME sector A at t=10.06 (+0.02 s!).
    rig.step(0.02, false)
    assert(rig.readers.cockpit:current() == nil)
    if mode == 'multi' then
        assert(rig.readers.cockpit2:current() == nil)
        assert(rig.readers.cockpit:current_radar_range(2) == nil)
    end

    -- Suppose Pilot 3 docked during the pause while Pilot 2 stayed eligible in sector A.
    st.ships[201].docked = true
    st.radar_range = 42000
    rig.step(0.02, true) -- t=10.06: must NOT reuse cached sector A; must promptly query!
    assert(rig.readers.cockpit:current() == nil, mode .. ': same-sector resume must not reuse pre-suspend cache')
    assert(#st.md_requests == 2, mode .. ': same-sector resume must promptly issue fresh MD query')
    local req_fresh = st.md_requests[2].request_id
    assert(req_fresh ~= req_pre)
    if mode == 'multi' then
        assert(st.md_requests[2].pilot1 == 2 and st.md_requests[2].pilot2 == 3)
    end

    -- Delayed pre-suspend sector A reply arriving after req_fresh is issued is ignored!
    rig.reply_md(req_pre, init_entries, 30000)
    assert(rig.readers.cockpit:current() == nil)

    -- Fresh reply lists Pilot 2 (valid), Pilot 3 (now docked -> rejected by verify_radar_actor!),
    -- and Pilot 4 (out of radar range -> rejected by verify_radar_actor!).
    st.ships[202].dist = 50000
    local fresh_entries = mode == 'multi'
        and {rig.ship_entry(200, SECTOR_A_MACRO), rig.ship_entry(201, SECTOR_A_MACRO), rig.ship_entry(202, SECTOR_A_MACRO)}
        or {rig.ship_entry(200, SECTOR_A_MACRO)}
    rig.reply_md(req_fresh, fresh_entries, 42000)
    rig.step(0.02, true)
    assert(rig.readers.cockpit:current().index == 2 and rig.readers.cockpit:current().sector_macro == SECTOR_A_MACRO)
    if mode == 'multi' then
        assert(rig.readers.cockpit2:current() == nil, 'multi: docked ship must fail verify_radar_actor after resume')
        assert(rig.readers.cockpit3:current() == nil, 'multi: out-of-range ship must fail verify_radar_actor after resume')
        assert(rig.readers.cockpit:current_radar_range(2) == 42000, 'multi: must carry fresh post-resume radar_range')
    end

    -- Live actor revalidation after resume: AI pilot assignment or non-player owner withdraws Pilot 2.
    st.ships[200].ai = true
    assert(rig.readers.cockpit:current() == nil, mode .. ': AI-piloted ship must fail validate_actor')
    st.ships[200].ai = false
    st.ships[200].owner = 'argon'
    rig.step(0.16, true)
    local req_bad_owner = st.md_requests[#st.md_requests].request_id
    rig.reply_md(req_bad_owner, {rig.ship_entry(200, SECTOR_A_MACRO)}, 42000)
    assert(rig.readers.cockpit:current() == nil, mode .. ': non-player owner must fail verify_radar_actor')
    st.ships[200].owner = 'player'

    -- Roster mutation after resume cancels pending query, preserves validation, and updates preferences.
    if mode == 'multi' then
        st.ships[201].docked = false
        st.ships[202].dist = 1500
        assert(not rig.multi:set_pilot_roster({1}))
        assert(not rig.multi:set_pilot_roster({2, 2}))
        assert(rig.multi:set_pilot_roster({3, 4}))
        assert(not rig.readers.cockpit:is_active_pilot(2))
        assert(rig.readers.cockpit:is_active_pilot(3) and rig.readers.cockpit:is_active_pilot(4))
        local count_before = #st.md_requests
        rig.step(0.02, true)
        assert(#st.md_requests == count_before + 1)
        assert(st.md_requests[#st.md_requests].pilot1 == 3 and st.md_requests[#st.md_requests].pilot2 == 4)
    end
    rig.close()
end

-- Subcase R3b: HUD->hudmap last_hud_target is cleared on suspend (both same-sector AND cross-sector!).
for _, change_sector in ipairs({false, true}) do
    for _, mode in ipairs({'single', 'multi'}) do
        local rig = make_receive_rig(mode, {max_pilots = 1, hud_target = 200})
        local st = rig.st
        rig.step(0.0, true)
        rig.reply_md(st.md_requests[1].request_id, {rig.ship_entry(200, SECTOR_A_MACRO, 'hud')})
        rig.step(0.02, true)
        assert(rig.readers.cockpit:current().sector_macro == SECTOR_A_MACRO and rig.readers.cockpit:mode() == 'hud')
        -- Suspend, open map, resume (same sector or new sector): hudmap must NOT carry pre-suspend last_hud_target!
        rig.step(0.02, false)
        Menus[1].shown = true
        if change_sector then
            st.own_sector, st.ships[200].sector = SECTOR_B, SECTOR_B
        end
        rig.step(0.02, true)
        assert(rig.readers.cockpit:current() == nil)
        assert(#st.md_requests == 2)
        if mode == 'multi' then
            assert(st.md_requests[2].hud_mode == 'none', 'multi: last_hud_target must be cleared on suspend')
        else
            assert(st.md_requests[2].mode == 'radar', 'single: last_hud_target must be cleared on suspend')
        end
        rig.close()
    end
end

-- Subcase R3c: Direct cockpit sector change without a suspend tick also cancels pending & polls promptly.
for _, mode in ipairs({'single', 'multi'}) do
    local rig = make_receive_rig(mode, {max_pilots = 2})
    local st = rig.st
    rig.step(0.0, true)
    assert(#st.md_requests == 1)
    local req_a = st.md_requests[1].request_id
    -- Move cockpit and Pilot 2 straight to sector B without calling tick(false) first.
    st.own_sector, st.ships[200].sector = SECTOR_B, SECTOR_B
    rig.step(0.02, true)
    assert(#st.md_requests == 2, mode .. ': direct sector change must cancel pending and query sector B promptly')
    local req_b = st.md_requests[2].request_id
    assert(req_b ~= req_a)
    rig.reply_md(req_a, {rig.ship_entry(200, SECTOR_A_MACRO)})
    assert(rig.readers.cockpit:current() == nil)
    rig.reply_md(req_b, {rig.ship_entry(200, SECTOR_B_MACRO)})
    assert(rig.readers.cockpit:current().sector_macro == SECTOR_B_MACRO)
    rig.close()
end

-- Subcase R3d: company_observer_target (map / legacy cockpit) also cancels pending on suspend,
-- ignores late replies, and polls promptly on resume; company_motion_source:is_running() tracks running.
do
    local now, target_reqs, target_handler = 10.0, {}, nil
    local live_target = {actor = 200, space = SECTOR_A, sector_macro = SECTOR_A_MACRO, code = 'PLB-002', mode = 'hud'}
    local hud_cleared = 0
    local tgt = target_mod.new({epoch = EPOCH, nonce = NONCE, issued_count = 10}, OWN_INDEX, {
        scope = 'h',
        clock = function() return now end,
        target = function() return live_target end,
        parse_actor = tonumber,
        confirm = function() end,
        on_suspend = function() hud_cleared = hud_cleared + 1 end,
        register = function(cb) target_handler = cb; return true end,
        issue = function(args) target_reqs[#target_reqs + 1] = args; return true end,
    })
    assert(tgt:tick() == nil and #target_reqs == 1)
    local t_req1 = target_reqs[1].request_id
    tgt:suspend()
    assert(hud_cleared == 1)
    target_handler(nil, table.concat({t_req1, EPOCH, 'OBSERVED', '2', '200', SECTOR_A_MACRO, 'PLB-002'}, '|'))
    assert(tgt:current() == nil)
    now = 10.02
    assert(tgt:tick() == nil and #target_reqs == 2 and target_reqs[2].request_id ~= t_req1)
    target_handler(nil, table.concat({t_req1, EPOCH, 'OBSERVED', '2', '200', SECTOR_A_MACRO, 'PLB-002'}, '|'))
    assert(tgt:current() == nil)
    target_handler(nil, table.concat({target_reqs[2].request_id, EPOCH, 'OBSERVED', '2', '200', SECTOR_A_MACRO, 'PLB-002'}, '|'))
    assert(tgt:current().index == 2)
    tgt:close()

    local src = source_mod.new({
        epoch = EPOCH, index = OWN_INDEX, available = function() return true end,
        actor = function() return OWN_ACTOR end, send = function() end,
        make_sampler = function() error('unused') end,
    })
    assert(src:is_running() == false)
    src:set_running(true)
    assert(src:is_running() == true)
    src:set_running(false)
    assert(src:is_running() == false)
end

-- =============================================================================
-- Case R4 (Gap #1 documentation — generation handling owned separately by Astra):
--   Documents current END -> mark_revoked behavior vs. post-serial-bump stale END.
-- =============================================================================
for _, mode in ipairs({'multi', 'single'}) do
    -- (R4a) END arrives while Lua is still on ser_a -> permanently revokes GEN1 in playback.
    do
        local rig = make_receive_rig(mode, {max_pilots = 1})
        local st = rig.st
        rig.step(0.0, true); rig.reply_pending_live(); rig.step(0.05, true)
        local ser_a = rig.latest_serial('cockpit')
        assert(ser_a >= 1 and rig.readers.cockpit:current().sector_macro == SECTOR_A_MACRO)

        rig.ingest_remote4('cockpit', ser_a, 2, 1, SECTOR_A_MACRO, 100, nil, GEN1)
        rig.step(0.05, true); rig.reply_pending_live()
        rig.ingest_remote4('cockpit', ser_a, 2, 2, SECTOR_A_MACRO, 102, 20, GEN1)
        rig.step(0.05, true); rig.reply_pending_live()
        rig.step(0.05, true); rig.reply_pending_live()
        local writes_a = st.writes
        assert(writes_a >= 1)

        rig.ingest_end('cockpit', ser_a, 2, SECTOR_A_MACRO, GEN1)
        rig.step(0.05, true); rig.reply_pending_live()

        rig.step(0.05, false)
        st.own_sector, st.ships[200].sector, st.ships[200].pose.x = SECTOR_B, SECTOR_B, 500
        rig.step(0.05, true); rig.reply_pending_live(); rig.step(0.05, true)
        local ser_b = rig.latest_serial('cockpit')
        assert(ser_b > ser_a and rig.readers.cockpit:current().sector_macro == SECTOR_B_MACRO)

        rig.ingest_remote4('cockpit', ser_b, 2, 3, SECTOR_B_MACRO, 500, nil, GEN1)
        rig.step(0.05, true); rig.reply_pending_live()
        rig.ingest_remote4('cockpit', ser_b, 2, 4, SECTOR_B_MACRO, 502, 20, GEN1)
        rig.step(0.05, true); rig.reply_pending_live()
        rig.ingest_remote4('cockpit', ser_b, 2, 5, SECTOR_B_MACRO, 504, 20, GEN1)
        rig.step(0.05, true); rig.reply_pending_live()
        rig.step(0.05, true); rig.reply_pending_live()

        local cstats = mode == 'multi' and rig.ctrl:slot_stats('cockpit') or rig.ctrl:stats()
        assert(rig.seen_count('cockpit', ser_b, SECTOR_B_MACRO) == 3)
        assert(cstats.generation_rejections == 3)
        assert(st.writes == writes_a)
        rig.close()
    end

    -- (R4b) Contrast: if Lua suspends FIRST (bumping serial) before delayed END|ser_a arrives,
    -- company_observer_stream.lua:195 ignores stale END and fresh sector B playback succeeds.
    do
        local rig = make_receive_rig(mode, {max_pilots = 1})
        local st = rig.st
        rig.step(0.0, true); rig.reply_pending_live(); rig.step(0.05, true)
        local ser_a = rig.latest_serial('cockpit')

        rig.ingest_remote4('cockpit', ser_a, 2, 1, SECTOR_A_MACRO, 100, nil, GEN1)
        rig.step(0.05, true); rig.reply_pending_live()
        rig.ingest_remote4('cockpit', ser_a, 2, 2, SECTOR_A_MACRO, 102, 20, GEN1)
        rig.step(0.05, true); rig.reply_pending_live()
        rig.step(0.05, true); rig.reply_pending_live()
        local writes_a = st.writes
        assert(writes_a >= 1)

        rig.step(0.05, false)
        st.own_sector, st.ships[200].sector, st.ships[200].pose.x = SECTOR_B, SECTOR_B, 500
        rig.step(0.05, true); rig.reply_pending_live(); rig.step(0.05, true)
        local ser_b = rig.latest_serial('cockpit')
        assert(ser_b > ser_a)

        rig.ingest_end('cockpit', ser_a, 2, SECTOR_A_MACRO, GEN1)
        rig.ingest_remote4('cockpit', ser_b, 2, 3, SECTOR_B_MACRO, 500, nil, GEN1)
        rig.step(0.05, true); rig.reply_pending_live()
        rig.ingest_remote4('cockpit', ser_b, 2, 4, SECTOR_B_MACRO, 502, 20, GEN1)
        rig.step(0.05, true); rig.reply_pending_live()
        rig.step(0.05, true); rig.reply_pending_live()

        local cstats = mode == 'multi' and rig.ctrl:slot_stats('cockpit') or rig.ctrl:stats()
        assert(cstats.generation_rejections == 0)
        assert(st.writes > writes_a)
        rig.close()
    end
end

print('highway receive-side Gap 2 fix, radar eligibility, and END continuity checks passed')
