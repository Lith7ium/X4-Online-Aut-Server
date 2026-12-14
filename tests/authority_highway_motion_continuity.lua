-- Offline highway-transfer continuity fix & adversarial security regression fixture.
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
local OTHER_SHIP_HEX, OTHER_SHIP_ID = '0x42999', u64(0x42999)
local SECTOR_A_HEX, SECTOR_A_ID = '0x111', u64(0x111)
local SECTOR_B_HEX, SECTOR_B_ID = '0x112', u64(0x112)
local INVALID_SECTOR_ID = u64(99)
local HIGHWAY_ID = u64(0x501)
local OTHER_HIGHWAY_ID = u64(0x502)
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
    pose_reads = 0,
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
    sim.pose_reads = 0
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
            sim.pose_reads = sim.pose_reads + 1
            if sim.on_pose_read then sim.on_pose_read() end
            return {x = sim.x, y = 0, z = 0, yaw = 0, pitch = 0, roll = 0}
        end,
        GetCurrentGameTime = function() return sim.game end,
        GetSaveFolderPath = function() return SAVE_PATH end,
    },
}
package.loaded.ffi = mock_ffi

local function make_rig(opts)
    opts = opts or {}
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
    local captured_sampler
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
            captured_sampler = sampler_mod.new_x4({
                enabled = true, epoch = EPOCH, generation = GENERATION, nonce = NONCE,
                max_tracks = 1, scan_budget = 1, interval = 0.10, timeout = 1.0,
                min_dt = 0.02, max_dt = 1.0,
                real_time_motion = true, real_time_orientation = true,
                capture_clock = function() return sim.now end,
                recover_expired_pending = true,
                allow_superhighway_gap = true,
                recheck_superhighway_boundary = opts.recheck ~= false,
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
            return captured_sampler
        end,
    })
    owner:set_running(true)

    local function issue_probe(dt, x)
        sim.now = sim.now + dt
        sim.game = sim.game + dt
        if x ~= nil then sim.x = x end
        owner:tick()
        return assert(probe_requests[#probe_requests]).request_id
    end

    local function deliver(req, body, resp_epoch, resp_index)
        owner:event(table.concat({req, resp_epoch or EPOCH, resp_index or INDEX, body}, '|'))
    end

    local function step_ok(dt, x, sector_hex, sector_macro)
        local req = issue_probe(dt, x)
        deliver(req, table.concat({'ok', TARGET_HEX, 'ship_macro', 'player', sector_hex, sector_macro}, '|'))
        return req
    end

    local function step_transit(dt)
        local req = issue_probe(dt)
        deliver(req, 'transit|' .. TARGET_HEX)
        return req
    end

    return {
        seat = seat, owner = owner, packets = packets, gaps = gaps,
        faults = faults, timeouts = function() return timeouts end,
        sampler = function() return captured_sampler end,
        issue_probe = issue_probe, deliver = deliver,
        step_ok = step_ok, step_transit = step_transit,
    }
end

-- Case 1: Baseline superhighway transit keeps seat:controlled_actor() intact across
-- entry boundary recheck, in-tube transit, and destination recovery with retired velocity.
do
    local rig = make_rig()
    rig.step_ok(0.25, 100, SECTOR_A_HEX, 'cluster_06_sector002_macro')
    rig.step_ok(0.25, 140, SECTOR_A_HEX, 'cluster_06_sector002_macro')
    assert(#rig.packets == 2 and rig.packets[2]:match('|160|0|0|'))

    local req = rig.issue_probe(0.25, 180)
    sim.sector, sim.zone, sim.highway = u64(0), HIGHWAY_ID, HIGHWAY_ID
    assert(rig.seat:controlled_actor() == TARGET_HEX)
    rig.deliver(req, 'ok|' .. TARGET_HEX .. '|ship_macro|player|' .. SECTOR_A_HEX .. '|cluster_06_sector002_macro')
    assert(#rig.faults == 0 and rig.gaps[1] == 'superhighway_boundary_recheck' and rig.packets[3] == 'GAP')

    rig.step_transit(0.25)
    assert(rig.seat:controlled_actor() == TARGET_HEX)
    assert(#rig.packets == 3 and #rig.faults == 0)

    sim.sector, sim.zone, sim.highway = SECTOR_B_ID, u64(0), u64(0)
    rig.step_ok(0.25, 2000, SECTOR_B_HEX, 'cluster_06_sector001_macro')
    assert(#rig.faults == 0 and rig.packets[4]:match('^SAMPLE4|.*|3|cluster_06_sector001_macro|.*|%-|%-|%-|'))
    rig.step_ok(0.25, 2100, SECTOR_B_HEX, 'cluster_06_sector001_macro')
    assert(#rig.faults == 0 and rig.packets[5]:match('^SAMPLE4|.*|4|cluster_06_sector001_macro|.*|400|0|0|'))
end

-- Case 2: Cross-sector MD->FFI race AND mid-snapshot sector change (during pose read):
-- Both recover via superhighway_boundary_recheck without publishing a tainted pose,
-- retire old velocity, and publish the destination pose only after renewed same-seat proof.
for _, during_pose_read in ipairs({false, true}) do
    local rig = make_rig()
    rig.step_ok(0.25, 100, SECTOR_A_HEX, 'cluster_06_sector002_macro')
    rig.step_ok(0.25, 140, SECTOR_A_HEX, 'cluster_06_sector002_macro')
    assert(rig.packets[2]:match('|160|0|0|'))

    local req = rig.issue_probe(0.25, 9999)
    local reads_before = sim.pose_reads
    if during_pose_read then
        sim.on_pose_read = function()
            sim.sector = SECTOR_B_ID
            sim.on_pose_read = nil
        end
    else
        sim.sector = SECTOR_B_ID
    end
    assert(rig.seat:controlled_actor() == TARGET_HEX)
    rig.deliver(req, 'ok|' .. TARGET_HEX .. '|ship_macro|player|' .. SECTOR_A_HEX .. '|cluster_06_sector002_macro')
    assert(#rig.faults == 0 and rig.gaps[1] == 'superhighway_boundary_recheck')
    assert(#rig.packets == 3 and rig.packets[3] == 'GAP')
    assert(sim.pose_reads == reads_before + (during_pose_read and 1 or 0))

    -- Renewed MD read + same-seat FFI check in destination sector B publishes pose with velocity retired.
    rig.step_ok(0.25, 2000, SECTOR_B_HEX, 'cluster_06_sector001_macro')
    assert(#rig.faults == 0 and #rig.packets == 4)
    assert(rig.packets[4]:match('^SAMPLE4|.*|3|cluster_06_sector001_macro|.*|%-|%-|%-|'))
    rig.step_ok(0.25, 2060, SECTOR_B_HEX, 'cluster_06_sector001_macro')
    assert(#rig.faults == 0 and rig.packets[5]:match('^SAMPLE4|.*|4|cluster_06_sector001_macro|.*|240|0|0|'))
end

-- Case 3: Mid-snapshot highway exit (highway_before -> valid sector B, and highway_before -> origin sector A):
-- Pose is not read, old velocity is retired even on return to origin sector A, and fresh probe recovers.
for _, exit_sector in ipairs({SECTOR_B_ID, SECTOR_A_ID}) do
    local rig = make_rig()
    rig.step_ok(0.25, 100, SECTOR_A_HEX, 'cluster_06_sector002_macro')
    rig.step_ok(0.25, 140, SECTOR_A_HEX, 'cluster_06_sector002_macro')
    assert(rig.packets[2]:match('|160|0|0|'))

    local req = rig.issue_probe(0.25, 500)
    local reads_before = sim.pose_reads
    local calls = 0
    local orig_get_context = mock_ffi.C.GetContextByClass
    mock_ffi.C.GetContextByClass = function(actor, cls)
        if cls == 'sector' then
            calls = calls + 1
            if calls == 1 then return u64(0) end
            return exit_sector
        end
        return orig_get_context(actor, cls)
    end
    sim.zone, sim.highway = HIGHWAY_ID, HIGHWAY_ID
    rig.deliver(req, 'ok|' .. TARGET_HEX .. '|ship_macro|player|' .. SECTOR_A_HEX .. '|cluster_06_sector002_macro')
    mock_ffi.C.GetContextByClass = orig_get_context
    assert(#rig.faults == 0 and rig.gaps[1] == 'superhighway_boundary_recheck')
    assert(#rig.packets == 3 and rig.packets[3] == 'GAP')
    assert(sim.pose_reads == reads_before) -- skipped pose read while in highway

    sim.sector, sim.zone, sim.highway = exit_sector, u64(0), u64(0)
    local hex = exit_sector == SECTOR_B_ID and SECTOR_B_HEX or SECTOR_A_HEX
    local macro = exit_sector == SECTOR_B_ID and 'cluster_06_sector001_macro' or 'cluster_06_sector002_macro'
    rig.step_ok(0.2, 2000, hex, macro)
    assert(#rig.faults == 0 and #rig.packets == 4)
    assert(rig.packets[4]:match('^SAMPLE4|.*|3|' .. macro .. '|.*|%-|%-|%-|'))
end

-- Case 4: Continuous-window bounds remain intact (without suspend/resume):
-- (4a) Consecutive boundary rechecks still fail closed with sample_boundary_recheck_exhausted.
-- (4b) Timeout immediately after a boundary recheck still fails closed with tick_deadline.
for _, mode in ipairs({'recheck_exhausted', 'timeout_fence'}) do
    local rig = make_rig()
    rig.step_ok(0.2, 100, SECTOR_A_HEX, 'cluster_06_sector002_macro')
    local req1 = rig.issue_probe(0.2)
    sim.sector, sim.zone, sim.highway = u64(0), HIGHWAY_ID, HIGHWAY_ID
    rig.deliver(req1, 'ok|' .. TARGET_HEX .. '|ship_macro|player|' .. SECTOR_A_HEX .. '|cluster_06_sector002_macro')
    assert(#rig.faults == 0 and rig.gaps[1] == 'superhighway_boundary_recheck')

    local req2 = rig.issue_probe(0.2)
    if mode == 'recheck_exhausted' then
        rig.deliver(req2, 'ok|' .. TARGET_HEX .. '|ship_macro|player|' .. SECTOR_A_HEX .. '|cluster_06_sector002_macro')
        assert(rig.faults[1] == 'sample_boundary_recheck_exhausted')
    else
        sim.now = sim.now + 1.0
        sim.game = sim.game + 1.0
        rig.owner:tick()
        assert(rig.timeouts() == 0 and rig.faults[1] == 'tick_deadline')
    end
end

-- Case 5: Stale boundary_recheck cleared by suspend() -> resume -> reset_baseline():
-- (5a) After suspend/resume with renewed same-seat proof, a later boundary recheck succeeds
-- and retires old velocity on the next valid pose.
-- (5b) After suspend/resume, pending_timeout recovery is restored instead of latching tick_deadline.
for _, mode in ipairs({'post_resume_recheck', 'post_resume_timeout'}) do
    local rig = make_rig()
    rig.step_ok(0.25, 100, SECTOR_A_HEX, 'cluster_06_sector002_macro')
    rig.step_ok(0.25, 140, SECTOR_A_HEX, 'cluster_06_sector002_macro')
    assert(rig.packets[2]:match('|160|0|0|'))

    local req1 = rig.issue_probe(0.2)
    sim.sector, sim.zone, sim.highway = u64(0), HIGHWAY_ID, HIGHWAY_ID
    rig.deliver(req1, 'ok|' .. TARGET_HEX .. '|ship_macro|player|' .. SECTOR_A_HEX .. '|cluster_06_sector002_macro')
    assert(#rig.faults == 0 and rig.gaps[1] == 'superhighway_boundary_recheck' and rig.packets[3] == 'GAP')

    -- Suspend and resume (same seat remains proved via client_seat:controlled_actor()).
    rig.owner:set_running(false)
    assert(rig.packets[4] == 'GAP')
    rig.owner:set_running(true)

    local req2 = rig.issue_probe(0.2)
    assert(req2 ~= req1)
    if mode == 'post_resume_recheck' then
        -- Fresh boundary recheck after suspend/resume succeeds cleanly and emits GAP (in_transit reset).
        rig.deliver(req2, 'ok|' .. TARGET_HEX .. '|ship_macro|player|' .. SECTOR_A_HEX .. '|cluster_06_sector002_macro')
        assert(#rig.faults == 0 and rig.gaps[2] == 'superhighway_boundary_recheck' and rig.packets[5] == 'GAP')
    else
        -- Pending timeout after suspend/resume recovers cleanly instead of failing tick_deadline.
        sim.now = sim.now + 1.0
        sim.game = sim.game + 1.0
        rig.owner:tick()
        assert(rig.timeouts() == 1 and #rig.faults == 0 and rig.packets[5] == 'GAP')
    end

    -- Exit into sector B: renewed same-seat proof publishes pose with old velocity retired.
    sim.sector, sim.zone, sim.highway = SECTOR_B_ID, u64(0), u64(0)
    rig.step_ok(0.2, 2000, SECTOR_B_HEX, 'cluster_06_sector001_macro')
    assert(#rig.faults == 0 and rig.packets[6]:match('^SAMPLE4|.*|3|cluster_06_sector001_macro|.*|%-|%-|%-|'))
end

-- Case 6: Changed seats, invalid sectors/highways, and disabled opt-in remain BLOCKED!
-- (6a) Mid-snapshot seat change (controlled=OTHER, controlled=0, or occupied/container changed)
-- fails closed even when destination sector is valid.
for _, seat_mutation in ipairs({
    function() sim.controlled = OTHER_SHIP_ID; sim.occupied = OTHER_SHIP_ID; sim.container = OTHER_SHIP_ID end,
    function() sim.controlled = u64(0); sim.occupied = u64(0) end,
    function() sim.occupied = OTHER_SHIP_ID end,
    function() sim.container = OTHER_SHIP_ID end,
}) do
    local rig = make_rig()
    rig.step_ok(0.2, 100, SECTOR_A_HEX, 'cluster_06_sector002_macro')
    local req = rig.issue_probe(0.2, 500)
    sim.on_pose_read = function()
        sim.sector = SECTOR_B_ID
        seat_mutation()
        sim.on_pose_read = nil
    end
    rig.deliver(req, 'ok|' .. TARGET_HEX .. '|ship_macro|player|' .. SECTOR_A_HEX .. '|cluster_06_sector002_macro')
    assert(rig.faults[1] == 'sample_reader_response_snapshot_callback')
    assert(#rig.packets == 2 and rig.packets[2] == 'GAP')
end

-- (6b) Invalid destination sector ID (99), sectorless non-highway (zone=0 or zone~=highway),
-- and cross-sector jump with recheck_superhighway_boundary=false all remain blocked.
for _, case_spec in ipairs({
    {recheck = true,  sector = INVALID_SECTOR_ID, zone = u64(0),      highway = u64(0)},
    {recheck = true,  sector = u64(0),            zone = u64(0),      highway = u64(0)},
    {recheck = true,  sector = u64(0),            zone = HIGHWAY_ID,  highway = OTHER_HIGHWAY_ID},
    {recheck = false, sector = SECTOR_B_ID,       zone = u64(0),      highway = u64(0)},
}) do
    local rig = make_rig({recheck = case_spec.recheck})
    rig.step_ok(0.2, 100, SECTOR_A_HEX, 'cluster_06_sector002_macro')
    local req = rig.issue_probe(0.2, 500)
    sim.sector, sim.zone, sim.highway = case_spec.sector, case_spec.zone, case_spec.highway
    rig.deliver(req, 'ok|' .. TARGET_HEX .. '|ship_macro|player|' .. SECTOR_A_HEX .. '|cluster_06_sector002_macro')
    assert(rig.faults[1] == 'sample_reader_response_snapshot_callback')
    assert(#rig.packets == 2 and rig.packets[2] == 'GAP')
end

-- (6c) Seat change during suspend/resume: reset_baseline is never run while seat differs,
-- direct reset_baseline fails closed if seat changed, and returning to the original helm
-- is required before any pose is published (with old velocity retired).
do
    local rig = make_rig()
    rig.step_ok(0.2, 100, SECTOR_A_HEX, 'cluster_06_sector002_macro')
    rig.step_ok(0.2, 140, SECTOR_A_HEX, 'cluster_06_sector002_macro')
    local req1 = rig.issue_probe(0.2)
    sim.sector, sim.zone, sim.highway = u64(0), HIGHWAY_ID, HIGHWAY_ID
    rig.deliver(req1, 'ok|' .. TARGET_HEX .. '|ship_macro|player|' .. SECTOR_A_HEX .. '|cluster_06_sector002_macro')
    assert(#rig.faults == 0)

    -- Pilot changes seat to OTHER_SHIP_ID -> suspend() runs; resume stays blocked while in OTHER_SHIP_ID.
    sim.sector, sim.zone, sim.highway = SECTOR_B_ID, u64(0), u64(0)
    sim.controlled, sim.occupied, sim.container = OTHER_SHIP_ID, OTHER_SHIP_ID, OTHER_SHIP_ID
    assert(rig.seat:controlled_actor() == nil)
    rig.owner:set_running(false)
    rig.owner:set_running(true)
    local issued_before = #probe_requests
    sim.now = sim.now + 0.5
    sim.game = sim.game + 0.5
    rig.owner:tick()
    assert(#probe_requests == issued_before and #rig.packets == 4 and #rig.faults == 0)

    -- Returning to TARGET_ID restores same-seat proof, clears stale boundary_recheck, and retires old velocity.
    sim.controlled, sim.occupied, sim.container = TARGET_ID, TARGET_ID, TARGET_ID
    assert(rig.seat:controlled_actor() == TARGET_HEX)
    rig.step_ok(0.2, 2000, SECTOR_B_HEX, 'cluster_06_sector001_macro')
    assert(#rig.faults == 0 and rig.packets[5]:match('^SAMPLE4|.*|3|cluster_06_sector001_macro|.*|%-|%-|%-|'))

    -- Direct sampler:reset_baseline() while seat changed fails closed without clearing state.
    sim.controlled, sim.occupied, sim.container = OTHER_SHIP_ID, OTHER_SHIP_ID, OTHER_SHIP_ID
    assert(not rig.sampler():reset_baseline(INDEX))
    assert(rig.sampler():state() == 'failed')
end

-- (6d) Malformed MD replies remain blocked (including after a boundary recheck or suspend/resume).
for _, bad in ipairs({
    {body = 'unavailable', expected = 'sample_reader_response_descriptor_unavailable'},
    {body = 'ok|garbage', expected = 'sample_reader_response_descriptor_invalid'},
    {body = 'ok|' .. OTHER_SHIP_HEX .. '|ship_macro|player|' .. SECTOR_B_HEX .. '|sector_b', expected = 'sample_reader_response_actor_changed'},
    {body = 'ok|' .. TARGET_HEX .. '|ship_macro|player|' .. OTHER_SHIP_HEX .. '|sector_b', expected = 'sample_reader_response_snapshot_callback'},
    {body = 'transit|' .. OTHER_SHIP_HEX, expected = 'sample_reader_response_transit_rejected'},
    {body = 'transit|' .. TARGET_HEX .. '|junk', expected = 'sample_reader_response_transit_rejected'},
    {body = 'ok|' .. TARGET_HEX .. '|ship_macro|player|' .. SECTOR_B_HEX .. '|sector_b', epoch = GENERATION, expected = 'sample_reader_response_response_mismatch'},
    {body = 'ok|' .. TARGET_HEX .. '|ship_macro|player|' .. SECTOR_B_HEX .. '|sector_b', index = INDEX + 1, expected = 'sample_reader_response_response_mismatch'},
}) do
    local rig = make_rig()
    rig.step_ok(0.2, 100, SECTOR_A_HEX, 'cluster_06_sector002_macro')
    local req1 = rig.issue_probe(0.2)
    sim.sector = SECTOR_B_ID
    rig.deliver(req1, 'ok|' .. TARGET_HEX .. '|ship_macro|player|' .. SECTOR_A_HEX .. '|cluster_06_sector002_macro')
    assert(#rig.faults == 0 and rig.gaps[1] == 'superhighway_boundary_recheck')

    local req2 = rig.issue_probe(0.2)
    rig.deliver(req2, bad.body, bad.epoch, bad.index)
    assert(rig.faults[1] == bad.expected, 'expected ' .. bad.expected .. ', got ' .. tostring(rig.faults[1]))
    assert(#rig.packets == 3 and rig.packets[2] == 'GAP' and rig.packets[3] == 'GAP')
end

-- Case 7: Combined suspend/resume + valid sector change + stale late MD replies:
-- Exercises pre-suspend boundary_recheck + pending req_pre + suspend() + valid sector
-- change (sector A -> sector B) + stale late req_pre replies (while suspended, during
-- <0.10 s pre-due resume, and while req_post is pending) + stale origin-sector reply
-- on req_post + stale late req_post + fresh req_post2 in sector B, plus event-triggered
-- pause suspend. Verifies zero pre-suspend poses or velocities escape into the fresh window.
do
    local rig = make_rig()
    rig.step_ok(0.25, 100, SECTOR_A_HEX, 'cluster_06_sector002_macro')
    rig.step_ok(0.25, 140, SECTOR_A_HEX, 'cluster_06_sector002_macro')
    assert(#rig.packets == 2 and rig.packets[2]:match('|160|0|0|'))

    -- Arm pre-suspend boundary_recheck, then issue an in-flight pre-suspend request req_pre.
    local req_br = rig.issue_probe(0.25, 180)
    sim.sector, sim.zone, sim.highway = u64(0), HIGHWAY_ID, HIGHWAY_ID
    rig.deliver(req_br, 'ok|' .. TARGET_HEX .. '|ship_macro|player|' .. SECTOR_A_HEX .. '|cluster_06_sector002_macro')
    assert(#rig.faults == 0 and rig.gaps[1] == 'superhighway_boundary_recheck' and rig.packets[3] == 'GAP')

    local req_pre = rig.issue_probe(0.25, 220)
    assert(req_pre ~= req_br)

    -- Suspend while req_pre is in flight, then complete a valid sector transfer to sector B.
    rig.owner:set_running(false)
    assert(#rig.packets == 4 and rig.packets[4] == 'GAP')
    sim.sector, sim.zone, sim.highway = SECTOR_B_ID, u64(0), u64(0)
    sim.x = 2000

    -- Stale late req_pre arrives while suspended: ignored without emitting pose or faulting.
    rig.deliver(req_pre, 'ok|' .. TARGET_HEX .. '|ship_macro|player|' .. SECTOR_A_HEX .. '|cluster_06_sector002_macro')
    assert(#rig.packets == 4 and #rig.faults == 0)

    -- Resume within <0.10 s of previous completion (reset_baseline runs before next_due):
    -- stale late req_pre arrives before req_post is even dispatched: still ignored.
    rig.owner:set_running(true)
    sim.now = sim.now + 0.05
    sim.game = sim.game + 0.05
    rig.owner:tick()
    rig.deliver(req_pre, 'ok|' .. TARGET_HEX .. '|ship_macro|player|' .. SECTOR_A_HEX .. '|cluster_06_sector002_macro')
    assert(#rig.packets == 4 and #rig.faults == 0)

    -- Fresh window dispatches req_post; stale late req_pre replies (ok, transit, unavailable)
    -- arriving while req_post is pending are all ignored with zero faults or leaked poses.
    local req_post = rig.issue_probe(0.20, 2000)
    assert(req_post ~= req_pre)
    for _, stale_body in ipairs({
        'ok|' .. TARGET_HEX .. '|ship_macro|player|' .. SECTOR_A_HEX .. '|cluster_06_sector002_macro',
        'transit|' .. TARGET_HEX,
        'unavailable',
    }) do
        rig.deliver(req_pre, stale_body)
    end
    assert(#rig.packets == 4 and #rig.faults == 0)

    -- Even if req_post itself receives a delayed origin-sector reply while ship is now in
    -- valid sector B, cleared boundary_recheck lets it recover cleanly as a pose-free GAP.
    rig.deliver(req_post, 'ok|' .. TARGET_HEX .. '|ship_macro|player|' .. SECTOR_A_HEX .. '|cluster_06_sector002_macro')
    assert(#rig.faults == 0 and rig.gaps[2] == 'superhighway_boundary_recheck')
    assert(#rig.packets == 5 and rig.packets[5] == 'GAP')

    -- Next probe req_post2 in fresh window ignores stale req_post and publishes the first
    -- sector B pose with velocity retired (-|-|-), then computes fresh sector B velocity.
    local req_post2 = rig.issue_probe(0.25, 2000)
    assert(req_post2 ~= req_post)
    rig.deliver(req_post, 'ok|' .. TARGET_HEX .. '|ship_macro|player|' .. SECTOR_B_HEX .. '|cluster_06_sector001_macro')
    assert(#rig.packets == 5 and #rig.faults == 0)

    rig.deliver(req_post2, 'ok|' .. TARGET_HEX .. '|ship_macro|player|' .. SECTOR_B_HEX .. '|cluster_06_sector001_macro')
    assert(#rig.faults == 0 and #rig.packets == 6)
    assert(rig.packets[6]:match('^SAMPLE4|.*|3|cluster_06_sector001_macro|.*|2000|0|0|%-|%-|%-|'))

    rig.step_ok(0.25, 2060, SECTOR_B_HEX, 'cluster_06_sector001_macro')
    assert(#rig.faults == 0 and #rig.packets == 7)
    assert(rig.packets[7]:match('^SAMPLE4|.*|4|cluster_06_sector001_macro|.*|2060|0|0|240|0|0|'))

    -- Event-triggered pause suspend: req_pause arrives after sim.paused flips true (before tick),
    -- so company_motion_source suspends and discards req_pause instead of publishing it.
    local req_pause = rig.issue_probe(0.25, 2120)
    sim.paused = true
    rig.deliver(req_pause, 'ok|' .. TARGET_HEX .. '|ship_macro|player|' .. SECTOR_B_HEX .. '|cluster_06_sector001_macro')
    assert(#rig.faults == 0 and #rig.packets == 8 and rig.packets[8] == 'GAP')

    sim.paused = false
    sim.sector = SECTOR_A_ID
    local req_after_pause = rig.issue_probe(0.25, 300)
    assert(req_after_pause ~= req_pause)
    rig.deliver(req_pause, 'ok|' .. TARGET_HEX .. '|ship_macro|player|' .. SECTOR_B_HEX .. '|cluster_06_sector001_macro')
    assert(#rig.packets == 8 and #rig.faults == 0)
    rig.deliver(req_after_pause, 'ok|' .. TARGET_HEX .. '|ship_macro|player|' .. SECTOR_A_HEX .. '|cluster_06_sector002_macro')
    assert(#rig.faults == 0 and #rig.packets == 9)
    assert(rig.packets[9]:match('^SAMPLE4|.*|5|cluster_06_sector002_macro|.*|300|0|0|%-|%-|%-|'))
end

print('highway motion continuity fix and adversarial offline checks passed')
