-- Minimal offline fixture isolating the case where pilot-side Lua observes
-- sector B (or superhighway transit) while Python CompanyMotionSource never
-- receives it over local UDP, contrasted with ordinary in-sector sampling gaps.
-- Uses real unmodified authority_job_descriptor_probe.lua, source_motion_sampler.lua,
-- and company_motion_source.lua with synthetic FFI/MD mocks. Zero production edits;
-- NO live X4 run.

local descriptor = dofile('tools/dev/authority_job_descriptor_probe.lua')
local sampler_mod = dofile('src/authority/lua/source_motion_sampler.lua')
local source_mod = dofile('src/authority/lua/company_motion_source.lua')

local EPOCH = ('a'):rep(32)
local GEN = ('b'):rep(32)
local NONCE = ('c'):rep(32)
local INDEX = 2
local ACTOR = 200
local SECTOR_A, SECTOR_B = 1000, 2000
local SECTOR_A_HEX, SECTOR_B_HEX = '0x3e8', '0x7d0'
local SECTOR_A_MACRO = 'cluster_06_sector002_macro'
local SECTOR_B_MACRO = 'cluster_06_sector001_macro'

local function make_pilot_source()
    local st = {
        now = 100.0,
        gt = 50.0,
        sector = SECTOR_A,
        x = 1000.0,
        sent = {},
        gaps = {},
        timeouts = 0,
        faults = {},
        md_requests = {},
    }

    local function new_reader(row, actor, req_id)
        return assert(descriptor.new({
            enabled = true,
            epoch = EPOCH,
            request_id = req_id,
            timeout = 1.0,
            allow_superhighway_gap = true,
            recheck_superhighway_boundary = true,
            include_local_sector = true,
            include_orientation = true,
            include_capture_time = true,
            capture_clock = function() return st.now end,
            row = row,
            actor = actor,
            saved_baseline = 10,
            issue = function(_, _, args)
                st.md_requests[#st.md_requests + 1] = args.request_id
                return true
            end,
            clock = function() return st.now end,
            game_time = function() return st.gt end,
            guard = function() return true end,
            actor_key = function(a) return tostring(a) end,
            hex_key = function(h) return tostring(tonumber(h:sub(3), 16)) end,
            snapshot = function(_, sector_hex)
                local s = tonumber(sector_hex:sub(3), 16)
                return {
                    sector_local = tostring(s),
                    game_before = st.gt,
                    game_after = st.gt,
                    capture_before = st.now,
                    capture_after = st.now,
                    x = st.x, y = 0, z = 0,
                    yaw = 0, pitch = 0, roll = 0,
                }
            end,
        }))
    end

    local src = source_mod.new({
        epoch = EPOCH,
        index = INDEX,
        available = function() return true end,
        actor = function() return ACTOR end,
        send = function(payload) st.sent[#st.sent + 1] = payload end,
        superhighway_gap = function(reason) st.gaps[#st.gaps + 1] = reason end,
        pending_timeout = function() st.timeouts = st.timeouts + 1 end,
        make_sampler = function(selected, guard)
            return assert(sampler_mod.new({
                enabled = true,
                epoch = EPOCH,
                generation = GEN,
                nonce = NONCE,
                max_tracks = 1,
                scan_budget = 1,
                interval = 0.10,
                timeout = 1.0,
                min_dt = 0.02,
                max_dt = 1.0,
                real_time_motion = true,
                real_time_orientation = true,
                allow_superhighway_gap = true,
                recheck_superhighway_boundary = true,
                recover_expired_pending = true,
                saved_baseline_limit = 10,
                saved_baseline_guard = function(row, entity)
                    return row.index == INDEX and entity == selected
                end,
                clock = function() return st.now end,
                guard = guard,
                binding_guard = function() return false end,
                actor_key = function(a) return tostring(a) end,
                reader_factory = new_reader,
                fault = function(reason) st.faults[#st.faults + 1] = reason end,
            }))
        end,
    })
    src:set_running(true)

    local function poll_ok(dt, sector_id, sector_hex, sector_macro, x)
        st.now = st.now + dt
        st.gt = st.gt + dt
        st.sector = sector_id
        st.x = x
        local before = #st.md_requests
        src:tick()
        assert(#st.md_requests == before + 1)
        local req = st.md_requests[#st.md_requests]
        src:event(string.format('%s|%s|%d|ok|0x%x|ship_test|player|%s|%s',
            req, EPOCH, INDEX, ACTOR, sector_hex, sector_macro))
    end

    local function poll_transit(dt)
        st.now = st.now + dt
        st.gt = st.gt + dt
        local before = #st.md_requests
        src:tick()
        assert(#st.md_requests == before + 1)
        local req = st.md_requests[#st.md_requests]
        src:event(string.format('%s|%s|%d|transit|0x%x', req, EPOCH, INDEX, ACTOR))
    end

    local function trigger_pending_timeout()
        st.now = st.now + 0.15
        st.gt = st.gt + 0.15
        src:tick() -- dispatches MD request
        st.now = st.now + 1.05
        st.gt = st.gt + 1.05
        src:tick() -- hits 1.0 s pending_timeout -> GAP + suspend()
    end

    return {st = st, src = src, poll_ok = poll_ok, poll_transit = poll_transit, trigger_pending_timeout = trigger_pending_timeout}
end

-- =============================================================================
-- Scenario L1: Lua sees sector_a -> sector_b (seq 3) -> sector_a (seq 4 nil, seq 5 vx=1000).
-- Control G1:  Lua stays in sector_a; seq 3 in sector_a, then ordinary in-sector
--              dt > max_dt (1.10 s) produces seq 4 (sector_a, nil), seq 5 (vx=1000).
-- =============================================================================
local s_l1 = make_pilot_source()
s_l1.poll_ok(0.10, SECTOR_A, SECTOR_A_HEX, SECTOR_A_MACRO, 1000) -- seq 1 (A, -)
s_l1.poll_ok(0.10, SECTOR_A, SECTOR_A_HEX, SECTOR_A_MACRO, 1008) -- seq 2 (A, 80)
s_l1.poll_ok(0.10, SECTOR_B, SECTOR_B_HEX, SECTOR_B_MACRO, 500)  -- seq 3 (B, -)  <-- dropped on UDP
s_l1.poll_ok(1.10, SECTOR_A, SECTOR_A_HEX, SECTOR_A_MACRO, 12000) -- seq 4 (A, -)
s_l1.poll_ok(0.10, SECTOR_A, SECTOR_A_HEX, SECTOR_A_MACRO, 12100) -- seq 5 (A, 1000)
assert(#s_l1.st.faults == 0 and #s_l1.st.sent == 5)
assert(s_l1.st.sent[3]:find('|3|' .. SECTOR_B_MACRO .. '|', 1, true) ~= nil)

local s_g1 = make_pilot_source()
s_g1.poll_ok(0.10, SECTOR_A, SECTOR_A_HEX, SECTOR_A_MACRO, 1000) -- seq 1 (A, -)
s_g1.poll_ok(0.10, SECTOR_A, SECTOR_A_HEX, SECTOR_A_MACRO, 1008) -- seq 2 (A, 80)
s_g1.poll_ok(0.10, SECTOR_A, SECTOR_A_HEX, SECTOR_A_MACRO, 1016) -- seq 3 (A, 80) <-- dropped on UDP
s_g1.poll_ok(1.10, SECTOR_A, SECTOR_A_HEX, SECTOR_A_MACRO, 12000) -- seq 4 (A, -) via dt > max_dt
s_g1.poll_ok(0.10, SECTOR_A, SECTOR_A_HEX, SECTOR_A_MACRO, 12100) -- seq 5 (A, 1000)
assert(#s_g1.st.faults == 0 and #s_g1.st.sent == 5)
assert(s_g1.st.sent[3]:find('|3|' .. SECTOR_A_MACRO .. '|', 1, true) ~= nil)

-- Once UDP drops datagram #3, Lua's emitted datagrams #4 and #5 are BYTE-FOR-BYTE IDENTICAL!
assert(s_l1.st.sent[4] == s_g1.st.sent[4], 'first return seq 4 is byte-identical to ordinary in-sector dt gap')
assert(s_l1.st.sent[5] == s_g1.st.sent[5], 'post-return seq 5 is byte-identical to ordinary in-sector resumption')

-- =============================================================================
-- Scenario L3: Lua sees MD superhighway_transit -> emits GAP -> returns seq 3 (A, -), seq 4 (A, 1000).
-- Control G2:  Lua stays in sector_a, hits pending_timeout -> emits GAP -> resumes seq 3 (A, -), seq 4 (A, 1000).
-- =============================================================================
local s_l3 = make_pilot_source()
s_l3.poll_ok(0.10, SECTOR_A, SECTOR_A_HEX, SECTOR_A_MACRO, 1000)
s_l3.poll_ok(0.10, SECTOR_A, SECTOR_A_HEX, SECTOR_A_MACRO, 1008)
s_l3.poll_transit(0.15) -- MD confirmed issuperhighway transit -> emits GAP
s_l3.poll_ok(1.05, SECTOR_A, SECTOR_A_HEX, SECTOR_A_MACRO, 12000)
s_l3.poll_ok(0.10, SECTOR_A, SECTOR_A_HEX, SECTOR_A_MACRO, 12100)
assert(#s_l3.st.faults == 0 and #s_l3.st.gaps == 1 and s_l3.st.gaps[1] == 'superhighway_transit')
assert(s_l3.st.sent[3] == 'GAP')

local s_g2 = make_pilot_source()
s_g2.poll_ok(0.10, SECTOR_A, SECTOR_A_HEX, SECTOR_A_MACRO, 1000)
s_g2.poll_ok(0.10, SECTOR_A, SECTOR_A_HEX, SECTOR_A_MACRO, 1008)
s_g2.trigger_pending_timeout() -- ordinary in-sector pending_timeout -> emits GAP
s_g2.poll_ok(0.0, SECTOR_A, SECTOR_A_HEX, SECTOR_A_MACRO, 12000)
s_g2.poll_ok(0.10, SECTOR_A, SECTOR_A_HEX, SECTOR_A_MACRO, 12100)
assert(#s_g2.st.faults == 0 and s_g2.st.timeouts == 1)
assert(s_g2.st.sent[3] == 'GAP')

-- Both superhighway_transit and ordinary pending_timeout emit BYTE-FOR-BYTE IDENTICAL GAP and return packets!
assert(s_l3.st.sent[3] == s_g2.st.sent[3], 'GAP packet is byte-identical')
assert(s_l3.st.sent[4] == s_g2.st.sent[4], 'post-GAP seq 3 is byte-identical')
assert(s_l3.st.sent[5] == s_g2.st.sent[5], 'post-GAP seq 4 is byte-identical')

-- Emit captured wire payloads for Python CompanyMotionSource loopback verification.
for tag, packets in pairs({L1 = s_l1.st.sent, G1 = s_g1.st.sent, L3 = s_l3.st.sent, G2 = s_g2.st.sent}) do
    for idx, pkt in ipairs(packets) do
        print(string.format('PKT|%s|%d|%s', tag, idx, pkt))
    end
end
print('Lua-saw-B / Python-missed-B fixture passed (L1==G1 after UDP drop, L3==G2 byte-identical)')
