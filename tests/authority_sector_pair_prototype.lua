-- Offline evaluation of Astra's smaller alternative: carrying
-- (prev_sector_last_seq, cur_sector_first_seq) on each valid local pilot sample,
-- held until the next real sector change.
-- Drives real unmodified authority_job_descriptor_probe.lua, source_motion_sampler.lua,
-- and company_motion_source.lua with synthetic FFI/MD mocks; zero production edits,
-- NO live X4 run.

local descriptor = dofile('tools/dev/authority_job_descriptor_probe.lua')
local sampler_mod = dofile('src/authority/lua/source_motion_sampler.lua')
local source_mod = dofile('src/authority/lua/company_motion_source.lua')

local EPOCH = ('a'):rep(32)
local GEN = ('b'):rep(32)
local NONCE = ('c'):rep(32)
local PREFIX = 'C|' .. ('d'):rep(32) .. '|' .. ('e'):rep(32) .. '|'
local INDEX = 2
local ACTOR = 200
local SECTOR_A, SECTOR_B = 1000, 2000
local SECTOR_A_HEX, SECTOR_B_HEX = '0x3e8', '0x7d0'
local SECTOR_A_MACRO = 'cluster_06_sector002_macro'
local SECTOR_B_MACRO = 'cluster_06_sector001_macro'

local function make_pilot_rig()
    local st = {
        now = 100.0,
        gt = 50.0,
        sector = SECTOR_A,
        boundary_sector = nil,
        x = 1000.0,
        sent = {},
        pairs = {},
        gaps = {},
        timeouts = 0,
        faults = {},
        md_requests = {},
        -- Candidate pair state maintained strictly on real sector changes:
        cur_sector = nil,
        last_valid_seq = 0,
        prev_sector_last_seq = 0,
        cur_sector_first_seq = 0,
    }

    local function attach_pair(payload)
        if payload == 'GAP' then return payload end
        local fields = {}
        for f in (payload .. '|'):gmatch('([^|]*)|') do fields[#fields + 1] = f end
        -- SAMPLE4|epoch|index|seq|sector|... (trailing '' produces #fields == 17)
        local seq = tonumber(fields[4])
        local sector = fields[5]
        assert(seq and sector)
        if st.cur_sector == nil then
            st.cur_sector = sector
            st.prev_sector_last_seq = 0
            st.cur_sector_first_seq = seq
        elseif sector ~= st.cur_sector then
            st.prev_sector_last_seq = st.last_valid_seq
            st.cur_sector_first_seq = seq
            st.cur_sector = sector
        end
        st.last_valid_seq = seq
        st.pairs[#st.pairs + 1] = {
            seq = seq, sector = sector,
            prev_last = st.prev_sector_last_seq,
            cur_first = st.cur_sector_first_seq,
        }
        -- Append bare pair fields before the trailing empty field: ...|prev_last|cur_first|
        return payload .. string.format('%.0f|%.0f|', st.prev_sector_last_seq, st.cur_sector_first_seq)
    end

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
                if st.boundary_sector ~= nil then
                    return {
                        sector_local = tostring(s),
                        game_before = st.gt,
                        game_after = st.gt,
                        capture_before = st.now,
                        capture_after = st.now,
                        boundary = true,
                    }
                end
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
        send = function(payload) st.sent[#st.sent + 1] = attach_pair(payload) end,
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
        st.boundary_sector = nil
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

    local function poll_boundary_recheck(dt, reported_hex, reported_macro, current_sector_id)
        st.now = st.now + dt
        st.gt = st.gt + dt
        st.boundary_sector = current_sector_id
        local before = #st.md_requests
        src:tick()
        assert(#st.md_requests == before + 1)
        local req = st.md_requests[#st.md_requests]
        src:event(string.format('%s|%s|%d|ok|0x%x|ship_test|player|%s|%s',
            req, EPOCH, INDEX, ACTOR, reported_hex, reported_macro))
        st.boundary_sector = nil
    end

    local function trigger_timeout()
        st.now = st.now + 0.15
        st.gt = st.gt + 0.15
        src:tick()
        st.now = st.now + 1.05
        st.gt = st.gt + 1.05
        src:tick()
    end

    local function pause_and_resume(dt_pause)
        st.now = st.now + 0.05
        st.gt = st.gt + 0.05
        src:set_running(false)
        st.now = st.now + dt_pause
        src:set_running(true)
        src:tick() -- resets baseline and dispatches next MD read
        local req = st.md_requests[#st.md_requests]
        return req
    end

    return {
        st = st, src = src, poll_ok = poll_ok, poll_transit = poll_transit,
        poll_boundary_recheck = poll_boundary_recheck, trigger_timeout = trigger_timeout,
        pause_and_resume = pause_and_resume,
    }
end

-- 1. Confirmed A -> B -> A (supports L1, L2, delayed packets, double round-trip).
local r_aba = make_pilot_rig()
r_aba.poll_ok(0.10, SECTOR_A, SECTOR_A_HEX, SECTOR_A_MACRO, 1000)  -- seq 1: (0,1)
r_aba.poll_ok(0.10, SECTOR_A, SECTOR_A_HEX, SECTOR_A_MACRO, 1008)  -- seq 2: (0,1)
r_aba.poll_ok(0.10, SECTOR_B, SECTOR_B_HEX, SECTOR_B_MACRO, 500)   -- seq 3: (2,3)
r_aba.poll_ok(0.10, SECTOR_A, SECTOR_A_HEX, SECTOR_A_MACRO, 12000) -- seq 4: (3,4)
r_aba.poll_ok(0.10, SECTOR_A, SECTOR_A_HEX, SECTOR_A_MACRO, 12100) -- seq 5: (3,4)
r_aba.poll_ok(0.10, SECTOR_B, SECTOR_B_HEX, SECTOR_B_MACRO, 600)   -- seq 6: (5,6)
r_aba.poll_ok(0.10, SECTOR_A, SECTOR_A_HEX, SECTOR_A_MACRO, 15000) -- seq 7: (6,7)
assert(#r_aba.st.faults == 0 and #r_aba.st.pairs == 7)
assert(r_aba.st.pairs[1].prev_last == 0 and r_aba.st.pairs[1].cur_first == 1)
assert(r_aba.st.pairs[2].prev_last == 0 and r_aba.st.pairs[2].cur_first == 1)
assert(r_aba.st.pairs[3].prev_last == 2 and r_aba.st.pairs[3].cur_first == 3)
assert(r_aba.st.pairs[4].prev_last == 3 and r_aba.st.pairs[4].cur_first == 4)
assert(r_aba.st.pairs[5].prev_last == 3 and r_aba.st.pairs[5].cur_first == 4)
assert(r_aba.st.pairs[7].prev_last == 6 and r_aba.st.pairs[7].cur_first == 7)

-- 2. Pause/resume + ordinary in-sector gaps (dt > max_dt, pending_timeout, >5000 m/s, Z1->Z2):
--    Pair MUST remain constant (0,1) in initial sector AND constant (2,3) after a prior crossing.
local r_gap = make_pilot_rig()
r_gap.poll_ok(0.10, SECTOR_A, SECTOR_A_HEX, SECTOR_A_MACRO, 1000)  -- seq 1: (0,1)
r_gap.poll_ok(0.10, SECTOR_A, SECTOR_A_HEX, SECTOR_A_MACRO, 1008)  -- seq 2: (0,1)
r_gap.poll_ok(1.10, SECTOR_A, SECTOR_A_HEX, SECTOR_A_MACRO, 1088)  -- seq 3: dt > max_dt -> vel=nil, pair (0,1)
r_gap.poll_ok(0.10, SECTOR_A, SECTOR_A_HEX, SECTOR_A_MACRO, 2000)  -- seq 4: |v|=9120 > 5000 -> vel=nil, pair (0,1)
r_gap.trigger_timeout()                                            -- GAP (pending_timeout)
r_gap.poll_ok(0.00, SECTOR_A, SECTOR_A_HEX, SECTOR_A_MACRO, 5050)  -- seq 5: post-timeout + in-sector Z2, pair (0,1)
local req_post = r_gap.pause_and_resume(0.50)                      -- GAP (suspend/pause)
r_gap.st.x = 5100
r_gap.src:event(string.format('%s|%s|%d|ok|0x%x|ship_test|player|%s|%s',
    req_post, EPOCH, INDEX, ACTOR, SECTOR_A_HEX, SECTOR_A_MACRO))  -- seq 6: post-pause in A, pair (0,1)
assert(#r_gap.st.faults == 0 and #r_gap.st.pairs == 6)
for i = 1, 6 do
    assert(r_gap.st.pairs[i].prev_last == 0 and r_gap.st.pairs[i].cur_first == 1,
        'ordinary gap/pause must not change pair at sample ' .. i)
end

-- 3. Post-crossing pause (B -> A -> pause -> A): pair stays (1,2) with prev_last > 0!
local r_postpause = make_pilot_rig()
r_postpause.poll_ok(0.10, SECTOR_B, SECTOR_B_HEX, SECTOR_B_MACRO, 500)  -- seq 1: (0,1)
r_postpause.poll_ok(0.10, SECTOR_A, SECTOR_A_HEX, SECTOR_A_MACRO, 1000) -- seq 2: (1,2)
local req_pp = r_postpause.pause_and_resume(0.50)
r_postpause.st.x = 1050
r_postpause.src:event(string.format('%s|%s|%d|ok|0x%x|ship_test|player|%s|%s',
    req_pp, EPOCH, INDEX, ACTOR, SECTOR_A_HEX, SECTOR_A_MACRO))         -- seq 3: (1,2)
assert(#r_postpause.st.faults == 0 and #r_postpause.st.pairs == 3)
assert(r_postpause.st.pairs[2].prev_last == 1 and r_postpause.st.pairs[2].cur_first == 2)
assert(r_postpause.st.pairs[3].prev_last == 1 and r_postpause.st.pairs[3].cur_first == 2)

-- 4. Transit WITHOUT a confirmed B sample (treated separately — Counterexample #1):
--    (T1) MD superhighway_transit (A -> transit -> A): pair STAYS (0,1)!
local r_t1 = make_pilot_rig()
r_t1.poll_ok(0.10, SECTOR_A, SECTOR_A_HEX, SECTOR_A_MACRO, 1000)   -- seq 1: (0,1)
r_t1.poll_ok(0.10, SECTOR_A, SECTOR_A_HEX, SECTOR_A_MACRO, 1008)   -- seq 2: (0,1)
r_t1.poll_transit(0.15)                                            -- MD superhighway_transit -> GAP
r_t1.poll_ok(0.50, SECTOR_A, SECTOR_A_HEX, SECTOR_A_MACRO, 12000)  -- seq 3: STILL (0,1)!
r_t1.poll_ok(0.10, SECTOR_A, SECTOR_A_HEX, SECTOR_A_MACRO, 12100)  -- seq 4: STILL (0,1)!
assert(#r_t1.st.faults == 0 and #r_t1.st.gaps == 1 and r_t1.st.gaps[1] == 'superhighway_transit')
assert(r_t1.st.pairs[3].prev_last == 0 and r_t1.st.pairs[3].cur_first == 1)
assert(r_t1.st.pairs[4].prev_last == 0 and r_t1.st.pairs[4].cur_first == 1)

--    (T2) FFI nonzero sector boundary recheck (A -> B mid-read -> A, no accepted B sample): pair STAYS (0,1)!
local r_t2 = make_pilot_rig()
r_t2.poll_ok(0.10, SECTOR_A, SECTOR_A_HEX, SECTOR_A_MACRO, 1000)   -- seq 1: (0,1)
r_t2.poll_boundary_recheck(0.10, SECTOR_A_HEX, SECTOR_A_MACRO, SECTOR_B) -- boundary -> GAP
r_t2.poll_ok(0.15, SECTOR_A, SECTOR_A_HEX, SECTOR_A_MACRO, 12000)  -- seq 2: STILL (0,1)!
assert(#r_t2.st.faults == 0 and #r_t2.st.gaps == 1 and r_t2.st.gaps[1] == 'superhighway_boundary_recheck')
assert(r_t2.st.pairs[2].prev_last == 0 and r_t2.st.pairs[2].cur_first == 1)

-- 5. Exact worst-case packet size measurements using LuaJIT's actual %.17g formatter!
local function num(v) return string.format('%.17g', v) end
local worst_pos_t = num(1.1111111111111111e-308)   -- non-negative worst-case %.17g (23 bytes)
local worst_signed = num(-1.1111111111111111e-308) -- signed worst-case %.17g (24 bytes)
local worst_macro = ('s'):rep(128)
local max_seq = '9007199254740991'
local prev_seq = '9007199254740990'

local function sample_bytes(kind, include_orient, suffix)
    local fields = {
        kind, EPOCH, '200000', max_seq, worst_macro,
        worst_pos_t, worst_pos_t,
        worst_signed, worst_signed, worst_signed,
        worst_signed, worst_signed, worst_signed,
    }
    if include_orient then
        fields[#fields + 1] = worst_signed
        fields[#fields + 1] = worst_signed
        fields[#fields + 1] = worst_signed
    end
    fields[#fields + 1] = ''
    local pkt = PREFIX .. table.concat(fields, '|') .. (suffix or '')
    return #pkt
end

local s3_base = sample_bytes('SAMPLE3', false, '')
local s4_base = sample_bytes('SAMPLE4', true, '')
local pair_bare = prev_seq .. '|' .. max_seq .. '|'
local pair_tagged = '@sector|' .. prev_seq .. '|' .. max_seq .. '|'
local visit_bare = max_seq .. '|'

print(string.format('SIZES|pos_t=%d|signed=%d|s3_base=%d|s4_base=%d|s3_pair=%d|s4_pair=%d|s4_tagged=%d|s4_visit=%d',
    #worst_pos_t, #worst_signed,
    s3_base, s4_base,
    sample_bytes('SAMPLE3', false, pair_bare),
    sample_bytes('SAMPLE4', true, pair_bare),
    sample_bytes('SAMPLE4', true, pair_tagged),
    sample_bytes('SAMPLE4', true, visit_bare)))

for tag, packets in pairs({
    ABA = r_aba.st.sent,
    GAP = r_gap.st.sent,
    POSTPAUSE = r_postpause.st.sent,
    T1 = r_t1.st.sent,
    T2 = r_t2.st.sent,
}) do
    for idx, pkt in ipairs(packets) do
        print(string.format('PKT|%s|%d|%s', tag, idx, pkt))
    end
end
print('Sector sequence pair prototype Lua fixture passed')
