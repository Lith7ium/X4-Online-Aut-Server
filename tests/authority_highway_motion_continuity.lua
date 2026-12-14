-- Offline highway-transfer continuity and gap-vs-seat-change regression fixture.
-- Exercises real client_seat, authority_job_descriptor_probe, source_motion_sampler,
-- and company_motion_source Lua modules with mocked FFI callbacks (no X4 process).

local real_ffi = require('ffi')
X4LAN_RESOLVE_STRING = dofile('tools/dev/authority_registry_resolve_string.lua')
local client_seat_mod = dofile('src/authority/lua/client_seat.lua')
local descriptor_mod = dofile('tools/dev/authority_job_descriptor_probe.lua')
local sampler_mod = dofile('src/authority/lua/source_motion_sampler.lua')
local source_mod = dofile('src/authority/lua/company_motion_source.lua')

local u64 = function(n) return real_ffi.new('uint64_t', n) end
local TARGET_HEX = '0x42501'
local TARGET_ID = u64(0x42501)
local OTHER_SHIP_ID = u64(0x42999)
local SECTOR_A_HEX, SECTOR_A_ID = '0x111', u64(0x111)
local SECTOR_B_HEX, SECTOR_B_ID = '0x112', u64(0x112)
local HIGHWAY_ID = u64(0x501)
local EPOCH = ('a'):rep(32)
local GENERATION = ('b'):rep(32)
local NONCE = ('c'):rep(32)
local INDEX = 1073
local SAVE_PATH = '/private/45841/save'

local sim = {
    now = 10.0,
    game = 500.0,
    paused = true,
    player_valid = true,
    ship_valid = true,
    ship_operational = true,
    owner = 'player',
    occupied = TARGET_ID,
    controlled = TARGET_ID,
    container = TARGET_ID,
    sector = SECTOR_A_ID,
    zone = u64(0),
    highway = u64(0),
    x = 100.0,
    on_pose_read = nil,
}

local function reset_sim()
    sim.now = 10.0
    sim.game = 500.0
    sim.paused = true
    sim.player_valid = true
    sim.ship_valid = true
    sim.ship_operational = true
    sim.owner = 'player'
    sim.occupied = TARGET_ID
    sim.controlled = TARGET_ID
    sim.container = TARGET_ID
    sim.sector = SECTOR_A_ID
    sim.zone = u64(0)
    sim.highway = u64(0)
    sim.x = 100.0
    sim.on_pose_read = nil
end

local seat_events = {}
local probe_requests = {}

function GetCurRealTime() return sim.now end
function ConvertStringToLuaID(key) return tonumber(key) end
function ConvertIDTo64Bit(id) return u64(id) end
function GetComponentData(_, ...)
    local keys = {...}
    if keys[1] == 'owner' then return sim.owner end
    if keys[1] == 'isdocked' then return false, false, false end
    if keys[1] == 'isinternallystored' then return false end
    error('unexpected GetComponentData key: ' .. tostring(keys[1]))
end
function RegisterEvent(name, cb)
    seat_events[name] = cb
    return true
end
function AddUITriggeredEvent(screen, op, args)
    if screen == 'X4AuthorityJobDescriptorProbe' and op == 'Read' then
        probe_requests[#probe_requests + 1] = args
        return true
    end
    if screen == 'X4AuthorityClientSeat' and op == 'Seat' then
        return true
    end
    return true
end
function DebugError() end

local mock_ffi = {
    os = 'Linux',
    NULL = {},
    typeof = function() return true end,
    cdef = function() end,
    string = function(value) return value end,
    C = {
        IsGamePaused = function() return sim.paused end,
        IsPlayerValid = function() return sim.player_valid end,
        IsValidComponent = function(id)
            if id == TARGET_ID then return sim.ship_valid end
            return id == SECTOR_A_ID or id == SECTOR_B_ID or id == OTHER_SHIP_ID
        end,
        IsComponentOperational = function(id)
            if id == TARGET_ID then return sim.ship_operational end
            return id == OTHER_SHIP_ID
        end,
        IsComponentClass = function(id, cls)
            if cls == 'ship' then return id == TARGET_ID or id == OTHER_SHIP_ID end
            if cls == 'sector' then return id == SECTOR_A_ID or id == SECTOR_B_ID end
            return false
        end,
        GetPlayerContainerID = function() return sim.container end,
        GetPlayerOccupiedShipID = function() return sim.occupied end,
        GetPlayerControlledShipID = function() return sim.controlled end,
        GetContextByClass = function(actor, cls)
            assert(actor == TARGET_ID)
            if cls == 'sector' then return sim.sector end
            if cls == 'zone' then return sim.zone end
            if cls == 'highway' then return sim.highway end
            return u64(0)
        end,
        GetObjectPositionInSector = function(actor)
            assert(actor == TARGET_ID)
            if sim.on_pose_read then sim.on_pose_read() end
            return {x = sim.x, y = 0, z = 0, yaw = 0, pitch = 0, roll = 0}
        end,
        GetCurrentGameTime = function() return sim.game end,
        GetSaveFolderPath = function() return SAVE_PATH end,
    },
}
package.loaded.ffi = mock_ffi

local function make_rig()
    reset_sim()
    seat_events = {}
    probe_requests = {}

    local pinned = {nonce = NONCE, epoch = EPOCH, issued_count = 2000}
    local seat_faults = {}
    local seat = assert(client_seat_mod.new_x4(
        pinned, INDEX, {ready = function() return true end},
        function() seat_faults[#seat_faults + 1] = true end
    ))
    assert(seat:tick())
    local seat_cb = assert(seat_events['X4AuthorityClientSeat.Result'])
    seat_cb(nil, NONCE .. '|' .. EPOCH .. '|' .. INDEX .. '|inspect|CONTROLLED|'
        .. TARGET_HEX .. '|player|0')
    assert(seat:tick())
    assert(seat:admission_ready())
    assert(seat:admit())
    assert(seat:controlled_actor() == TARGET_HEX)
    assert(#seat_faults == 0)

    sim.paused = false
    local packets, gaps, faults, timeouts = {}, {}, {}, 0
    local function actor()
        local selected = seat:controlled_actor()
        return selected and X4LAN_RESOLVE_STRING.parse_hex(selected) or nil
    end
    local function available()
        return sim.player_valid and not sim.paused and actor() ~= nil
    end
    local owner = source_mod.new({
        epoch = EPOCH, index = INDEX,
        actor = actor, available = available,
        send = function(payload) packets[#packets + 1] = payload end,
        superhighway_gap = function(reason) gaps[#gaps + 1] = reason end,
        pending_timeout = function() timeouts = timeouts + 1 end,
        make_sampler = function(selected, guard)
            return sampler_mod.new_x4({
                enabled = true, epoch = EPOCH, generation = GENERATION, nonce = NONCE,
                max_tracks = 1, scan_budget = 1, interval = 0.10, timeout = 1.0,
                min_dt = 0.02, max_dt = 1.0,
                real_time_motion = true, real_time_orientation = true,
                capture_clock = function() return sim.now end,
                recover_expired_pending = true,
                allow_superhighway_gap = true,
                recheck_superhighway_boundary = true,
                expected_save_path = SAVE_PATH,
                guard = guard,
                binding_guard = function() return false end,
                saved_baseline_limit = pinned.issued_count,
                saved_baseline_guard = function(row, entity)
                    return row.index == INDEX and entity == selected and actor() == selected
                end,
                descriptor = descriptor_mod,
                resolve = X4LAN_RESOLVE_STRING,
                diagnostics = true,
                fault = function(reason) faults[#faults + 1] = reason end,
            })
        end,
    })
    owner:set_running(true)

    local function step_ok(dt, x, sector_hex, sector_macro)
        sim.now = sim.now + dt
        sim.game = sim.game + dt
        sim.x = x
        owner:tick()
        local req = assert(probe_requests[#probe_requests]).request_id
        owner:event(table.concat({req, EPOCH, INDEX, 'ok', TARGET_HEX, 'ship_macro', 'player',
            sector_hex, sector_macro}, '|'))
        return req
    end

    local function step_transit(dt)
        sim.now = sim.now + dt
        sim.game = sim.game + dt
        owner:tick()
        local req = assert(probe_requests[#probe_requests]).request_id
        owner:event(table.concat({req, EPOCH, INDEX, 'transit', TARGET_HEX}, '|'))
        return req
    end

    return {
        seat = seat, owner = owner, packets = packets, gaps = gaps,
        faults = faults, timeouts = function() return timeouts end,
        step_ok = step_ok, step_transit = step_transit,
    }
end

-- Case 1: Baseline superhighway transit keeps seat:controlled_actor() intact across
-- entry boundary recheck, in-tube transit, and destination recovery.
do
    local rig = make_rig()
    rig.step_ok(0.2, 100, SECTOR_A_HEX, 'cluster_06_sector002_macro')
    rig.step_ok(0.2, 140, SECTOR_A_HEX, 'cluster_06_sector002_macro')
    assert(#rig.packets == 2 and rig.packets[2]:match('^SAMPLE4|.*|2|cluster_06_sector002_macro|'))

    -- Delayed origin MD reply arrives after ship enters sectorless superhighway tube.
    sim.now = sim.now + 0.2
    sim.game = sim.game + 0.2
    rig.owner:tick()
    local req = probe_requests[#probe_requests].request_id
    sim.sector, sim.zone, sim.highway = u64(0), HIGHWAY_ID, HIGHWAY_ID
    assert(rig.seat:controlled_actor() == TARGET_HEX)
    rig.owner:event(table.concat({req, EPOCH, INDEX, 'ok', TARGET_HEX, 'ship_macro', 'player',
        SECTOR_A_HEX, 'cluster_06_sector002_macro'}, '|'))
    assert(#rig.faults == 0 and rig.gaps[1] == 'superhighway_boundary_recheck' and rig.packets[3] == 'GAP')

    -- In-tube MD transit clears boundary_recheck without duplicating GAP.
    rig.step_transit(0.2)
    assert(rig.seat:controlled_actor() == TARGET_HEX)
    assert(#rig.packets == 3 and #rig.faults == 0)

    -- Exit into destination sector resumes with velocity stripped on first destination pose.
    sim.sector, sim.zone, sim.highway = SECTOR_B_ID, u64(0), u64(0)
    rig.step_ok(0.2, 2000, SECTOR_B_HEX, 'cluster_06_sector001_macro')
    assert(#rig.faults == 0 and rig.packets[4]:match('^SAMPLE4|.*|3|cluster_06_sector001_macro|.*|%-|%-|%-|'))
end

-- Case 2: Cross-sector MD->FFI race (fast highway exit / jump gate): MD reports origin
-- sector A, ship is already in nonzero destination sector B while pilot stays at helm.
-- authority_job_descriptor_probe.lua:227 requires current == 0, latching failed=true permanently.
do
    local rig = make_rig()
    rig.step_ok(0.2, 100, SECTOR_A_HEX, 'cluster_06_sector002_macro')
    sim.now = sim.now + 0.2
    sim.game = sim.game + 0.2
    rig.owner:tick()
    local req = probe_requests[#probe_requests].request_id
    -- Pilot is still at helm of TARGET_ID, now in nonzero SECTOR_B_ID.
    sim.sector, sim.zone, sim.highway = SECTOR_B_ID, u64(0), u64(0)
    assert(rig.seat:controlled_actor() == TARGET_HEX)
    rig.owner:event(table.concat({req, EPOCH, INDEX, 'ok', TARGET_HEX, 'ship_macro', 'player',
        SECTOR_A_HEX, 'cluster_06_sector002_macro'}, '|'))
    assert(rig.faults[1] == 'sample_reader_response_snapshot_callback')
    assert(rig.packets[2] == 'GAP')

    -- Permanent latch: later ticks in valid destination sector B issue no further probes.
    local issued_before = #probe_requests
    sim.now = sim.now + 0.5
    sim.game = sim.game + 0.5
    rig.owner:tick()
    assert(#probe_requests == issued_before and #rig.packets == 2)
end

-- Case 3: Mid-snapshot highway exit (highway_before ~= highway_after) latches failed=true.
do
    local rig = make_rig()
    rig.step_ok(0.2, 100, SECTOR_A_HEX, 'cluster_06_sector002_macro')
    sim.now = sim.now + 0.2
    sim.game = sim.game + 0.2
    rig.owner:tick()
    local req = probe_requests[#probe_requests].request_id
    -- Enter highway before snapshot, then change highway context before second context() check.
    local calls = 0
    local orig_get_context = mock_ffi.C.GetContextByClass
    mock_ffi.C.GetContextByClass = function(actor, cls)
        if cls == 'sector' then
            calls = calls + 1
            -- First context() call sees sectorless highway; second sees destination sector.
            if calls == 1 then return u64(0) end
            return SECTOR_B_ID
        end
        return orig_get_context(actor, cls)
    end
    sim.zone, sim.highway = HIGHWAY_ID, HIGHWAY_ID
    rig.owner:event(table.concat({req, EPOCH, INDEX, 'ok', TARGET_HEX, 'ship_macro', 'player',
        SECTOR_A_HEX, 'cluster_06_sector002_macro'}, '|'))
    mock_ffi.C.GetContextByClass = orig_get_context
    assert(rig.faults[1] == 'sample_reader_response_snapshot_callback')
end

-- Case 4: Sticky entry.boundary_recheck across suspend() / reset_baseline():
-- (4a) A boundary recheck followed by suspend()/resume leaves boundary_recheck armed,
-- so the next boundary recheck fails with sample_boundary_recheck_exhausted.
-- (4b) Likewise, a 1.0 s timeout after suspend()/resume fails permanently with tick_deadline
-- instead of recovering via pending_timeout (source_motion_sampler.lua:54, 317-327).
for _, mode in ipairs({'recheck_exhausted', 'timeout_after_suspend'}) do
    local rig = make_rig()
    rig.step_ok(0.2, 100, SECTOR_A_HEX, 'cluster_06_sector002_macro')

    sim.now = sim.now + 0.2
    sim.game = sim.game + 0.2
    rig.owner:tick()
    local req1 = probe_requests[#probe_requests].request_id
    sim.sector, sim.zone, sim.highway = u64(0), HIGHWAY_ID, HIGHWAY_ID
    rig.owner:event(table.concat({req1, EPOCH, INDEX, 'ok', TARGET_HEX, 'ship_macro', 'player',
        SECTOR_A_HEX, 'cluster_06_sector002_macro'}, '|'))
    assert(#rig.faults == 0 and rig.gaps[1] == 'superhighway_boundary_recheck')

    -- Pause / suspend and resume -> company_motion_source calls sampler:reset_baseline(INDEX).
    rig.owner:set_running(false)
    rig.owner:set_running(true)
    sim.now = sim.now + 0.2
    sim.game = sim.game + 0.2
    rig.owner:tick()
    local req2 = probe_requests[#probe_requests].request_id
    assert(req2 ~= req1)

    if mode == 'recheck_exhausted' then
        rig.owner:event(table.concat({req2, EPOCH, INDEX, 'ok', TARGET_HEX, 'ship_macro', 'player',
            SECTOR_A_HEX, 'cluster_06_sector002_macro'}, '|'))
        assert(rig.faults[1] == 'sample_boundary_recheck_exhausted')
    else
        sim.now = sim.now + 1.0
        sim.game = sim.game + 1.0
        rig.owner:tick()
        assert(rig.timeouts() == 0 and rig.faults[1] == 'tick_deadline')
    end
end

-- Case 5: Temporary gap vs. actual seat change conflation in client_seat + company_motion_source:
-- Standing up (controlled=0, container=TARGET) and switching to another ship
-- (controlled=occupied=container=OTHER_SHIP_ID) both collapse to controlled_actor()==nil
-- and emit the identical local 'GAP' datagram as a verified superhighway transit.
do
    local rig = make_rig()
    rig.step_ok(0.2, 100, SECTOR_A_HEX, 'cluster_06_sector002_macro')
    assert(#rig.packets == 1)

    -- 5a: Temporary superhighway tube: controlled_actor() stays TARGET_HEX; emits 'GAP'.
    sim.sector, sim.zone, sim.highway = u64(0), HIGHWAY_ID, HIGHWAY_ID
    assert(rig.seat:controlled_actor() == TARGET_HEX)
    rig.step_transit(0.2)
    assert(rig.packets[2] == 'GAP' and #rig.faults == 0)
    sim.sector, sim.zone, sim.highway = SECTOR_A_ID, u64(0), u64(0)
    rig.step_ok(0.2, 120, SECTOR_A_HEX, 'cluster_06_sector002_macro')
    assert(#rig.packets == 3)

    -- 5b: Pilot stands up in cockpit (container stays TARGET_ID, controlled/occupied=0).
    sim.controlled, sim.occupied, sim.container = u64(0), u64(0), TARGET_ID
    assert(rig.seat:controlled_actor() == nil)
    rig.owner:set_running(false) -- mirrors authority_two_x4_participant_probe.lua:105,113
    assert(rig.packets[4] == 'GAP' and #rig.faults == 0)

    -- Returning to the original helm resumes with reset velocity baseline.
    sim.controlled, sim.occupied, sim.container = TARGET_ID, TARGET_ID, TARGET_ID
    assert(rig.seat:controlled_actor() == TARGET_HEX)
    rig.owner:set_running(true)
    rig.step_ok(0.2, 140, SECTOR_A_HEX, 'cluster_06_sector002_macro')
    assert(#rig.faults == 0 and rig.packets[5]:match('^SAMPLE4|.*|3|cluster_06_sector002_macro|.*|%-|%-|%-|'))

    -- 5c: Actual seat change to a different ship OTHER_SHIP_ID:
    -- client_seat:controlled_actor() still returns nil (no seat-change reason),
    -- company_motion_source emits the identical 'GAP', and never publishes OTHER_SHIP_ID.
    sim.controlled, sim.occupied, sim.container = OTHER_SHIP_ID, OTHER_SHIP_ID, OTHER_SHIP_ID
    assert(rig.seat:controlled_actor() == nil)
    rig.owner:set_running(false)
    rig.owner:tick()
    assert(rig.packets[6] == 'GAP' and #rig.packets == 6 and #rig.faults == 0)
end

print('highway motion continuity offline regression checks passed')
