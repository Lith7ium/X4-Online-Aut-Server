local sampler = dofile('src/authority/lua/source_motion_sampler.lua')
local source = dofile('src/authority/lua/company_motion_source.lua')
local epoch, generation, nonce = ('a'):rep(32), ('b'):rep(32), ('c'):rep(32)
local index, actor = 1961, 716
local selected, clock, frame, key, position = false, 1, 'sector_a', '111', 10
local request, packets, closed = nil, {}, 0
local binding, timeouts, faults = true, 0, {}
local free_flight = false
local report_visits = arg and arg[1] == 'sector-visits'

local owner = source.new({
    epoch = epoch, index = index,
    sector_visit_trial = report_visits,
    actor = function() assert(selected); return actor end,
    available = function() return selected end,
    flight_ready = function() return free_flight end,
    pending_timeout = function() timeouts = timeouts + 1 end,
    send = function(payload) packets[#packets+1] = payload end,
    make_sampler = function(id, guard)
        assert(id == actor)
        return sampler.new({
            enabled = true, epoch = epoch, generation = generation, nonce = nonce,
            max_tracks = 1, scan_budget = 1, interval = .10, timeout = 1,
            min_dt = .02, max_dt = 1, real_time_motion = true, recover_expired_pending = true,
            real_time_orientation = report_visits,
            clock = function() return clock end, guard = guard, actor_key = tostring,
            binding_guard = function() return false end,
            saved_baseline_limit = 2000,
            saved_baseline_guard = function(row, value)
                return row.index == index and value == actor and selected and binding
            end,
            reader_factory = function(row, value, id)
                assert(row.index == index and value == actor)
                return {
                    start = function() request = id; return true end,
                    close = function() closed = closed + 1; return true end,
                    tick = function() return true end,
                    response = function(_, raw)
                        assert(raw == id .. '|reply')
                        return true, {epoch = epoch, index = index, sector_macro = frame,
                            local_sector_key = key, descriptor_atomic = false, sector_identity_proven = false,
                            game_before_pose = 10, game_after_pose = 10,
                            capture_before_pose = clock - .001, capture_after_pose = clock,
                            yaw = 0.25, pitch = -0.5, roll = 0,
                            x = position, y = 0, z = 0}
                    end,
                }
            end,
            fault = function(reason) faults[#faults+1] = reason end,
        })
    end,
})

local function capture(t, x)
    clock, position = t, x
    owner:tick()
    assert(request)
    owner:event(request .. '|reply')
end

owner:tick()
assert(not request)
selected = true
owner:tick()
assert(not request)
owner:set_running(true)
owner:tick()
assert(not request and #packets == 0 and owner:is_running())
free_flight = true
capture(1, 10)
if report_visits then
    capture(1.5, 15)
    frame, key = 'sector_b', '112'
    capture(2, 220)
    frame, key = 'sector_a', '111'
    capture(2.5, 800)
    capture(3, 810)
    capture(3.5, 820)
    owner:set_running(false)
    owner:set_running(true)
    capture(4, 850)
    capture(4.5, 855)
    frame, key = 'sector_b', '112'
    capture(5, 240)
    frame, key = 'sector_a', '111'
    capture(5.5, 1200)
    capture(6, 1210)
    assert(#faults == 0 and #packets == 12 and packets[7] == 'GAP')
    for _, packet in ipairs(packets) do print(packet) end
    return
end
assert(packets[1] == 'SAMPLE3|' .. epoch .. '|1961|1|sector_a|10|1|10|0|0|-|-|-|')
capture(1.5, 15)
assert(packets[2] == 'SAMPLE3|' .. epoch .. '|1961|2|sector_a|10|1.5|15|0|0|10|0|0|')
clock = 2
owner:tick()
local canceled = request
owner:set_running(false)
owner:event(canceled .. '|reply')
assert(closed == 1 and packets[3] == 'GAP' and #packets == 3)
owner:set_running(true)
capture(2.5, 300)
assert(request ~= canceled and packets[4]:match('|3|sector_a.-|%-|%-|%-|$'))
frame, key = 'sector_b', '112'
capture(3, 900)
assert(packets[5]:match('|4|sector_b.-|%-|%-|%-|$'))
selected = false
owner:tick()
assert(packets[6] == 'GAP')
owner:tick()
assert(#packets == 6)

-- Once the owner is available again it must use fresh correlators, retain the
-- outgoing sequence and establish a fresh rate baseline. Both a tick and a
-- late matching MD event can be the first operation after the deadline.
selected = true
capture(4, 40)
assert(packets[7]:match('|5|sector_b.-|%-|%-|%-|$'))
for pass = 1, 2 do
    clock = 5 + (pass-1)*3
    owner:tick()
    local late = request
    clock = clock + 1
    local before = #packets
    if pass == 1 then owner:tick() else owner:event(late .. '|reply') end
    assert(packets[before + 1] == 'GAP' and timeouts == pass)
    assert(closed == 1 + pass and #faults == 0)
    owner:event(late .. '|reply')
    owner:tick()
    assert(request ~= late)
    owner:event(late .. '|reply')
    assert(#packets == before + 1)
    owner:event(request .. '|reply')
    assert(packets[before + 2]:match('|' .. (5+pass) .. '|sector_b.-|%-|%-|%-|$'))
end

-- A descriptor requested in flight can arrive after docking. Discard it,
-- stay silent at the berth and estimate velocity only from the new flight.
clock = 10
owner:tick()
local in_flight, before_docking = request, #packets
free_flight = false
owner:event(in_flight .. '|reply')
owner:tick()
owner:event(in_flight .. '|reply')
assert(owner:is_running() and #packets == before_docking + 1 and packets[#packets] == 'GAP')
free_flight = true
capture(11, 1200)
assert(request ~= in_flight and packets[#packets]:match('|8|sector_b.-|%-|%-|%-|$'))
capture(11.5, 1205)
assert(packets[#packets]:match('|9|sector_b.-|10|0|0|$') and #faults == 0)

-- An expired request cannot hide a changed controlled actor. The next reset
-- fails the binding check, and no further sample is emitted even if it returns.
clock = 12
owner:tick()
binding = false
clock = 13
owner:tick()
assert(timeouts == 3 and #faults == 0)
owner:tick()
assert(#faults == 1 and faults[1] == 'reset')
local final_count = #packets
binding = true
capture(14, 40)
assert(#packets == final_count and #faults == 1)

-- Exercise the native adapter's actual diagnostic callback without invoking X4.
local lines, native_options = {}, nil
DebugError = function(line) lines[#lines + 1] = line end
RegisterEvent = function() return true end
X4LAN_REPLICA_MOTION_BINDING = {normalize_profile_save_path = function(path) return path end}
X4LAN_AUTHORITY_SOURCE_MOTION_SAMPLER = {new_x4 = function(options) return options end}
local make_source = source.new
source.new = function(options) native_options = options; return {} end
source.new_x4({port = 1, lease = 'test', generation = generation, nonce = nonce, index = index},
              '/private/save', {epoch = epoch, issued_count = index}, {open = function() return {} end})
local config = native_options.make_sampler(actor, function() return true end)
assert(config.real_time_motion and config.real_time_orientation and not config.include_orientation)
assert(config.diagnostics and config.recover_expired_pending and config.allow_superhighway_gap
    and config.recheck_superhighway_boundary)
native_options.superhighway_gap('superhighway_boundary_recheck')
assert(lines[#lines] == '[X4LAN] AUTH_COMPANY_MOTION_SOURCE_GAP superhighway_boundary_recheck')
local prefix = '[X4LAN] AUTH_COMPANY_MOTION_SOURCE_FAILED '
for _, reason in ipairs({'register', 'tick', 'sample', 'event', 'reset', 'close', 'discard_pending',
                         'sample_dock_values', 'register_actor_key', 'reset_id_roundtrip',
                         'tick_external_binding', 'tick_id_convert', 'tick_guard_rejected',
                         'tick_reader_start_dispatch', 'tick_reader_tick_clock_timeout',
                         'sample_reader_response_snapshot_callback', 'sample_reader_response_descriptor_unavailable',
                         'sample_reader_response_snapshot_ship_invalid', 'sample_reader_response_snapshot_sector_invalid',
                         'sample_reader_response_snapshot_sector_missing', 'sample_reader_response_snapshot_sector_changed',
                         'sample_reader_response_snapshot_highway_unconfirmed',
                         'sample_reader_response_descriptor_invalid', 'sample_reader_response_transit_rejected',
                         'sample_boundary_recheck_exhausted'}) do
    config.fault(reason)
    assert(lines[#lines] == prefix .. reason)
end
for _, reason in ipairs({'event_dock_values|payload', 'sample_private_error', 'tick_reader_start_raw error or payload', 17, {}}) do
    config.fault(reason)
    assert(lines[#lines] == prefix .. 'unknown')
end
config.fault(nil)
assert(lines[#lines] == prefix .. 'unknown')

dofile('src/authority/lua/replica_motion_binding.lua')
local current_path = 'C:\\Users\\Player\\45858\\save\\'
package.loaded.ffi = {
    os = 'Windows', NULL = {}, cdef = function() end, string = function(value) return value end,
    C = {
        GetSaveFolderPath = function() return current_path end,
        IsPlayerValid = function() return true end,
        IsGamePaused = function() return false end,
    },
}
X4LAN_RESOLVE_STRING = {parse_hex = function() return actor end}
local docked = true
source.arm({controlled_actor = function() return '0x41' end,
            flight_ready = function() return not docked end})
local windows_path = 'C:/Users/Player/45858/save'
local motion_config = {port = 1, lease = 'test', generation = generation, nonce = nonce, index = index}
local pinned = {epoch = epoch, issued_count = index}
local udp = {open = function() return {} end}
assert(not pcall(source.new_x4, motion_config, windows_path, pinned, udp))
source.new_x4(motion_config, windows_path, pinned, udp, '45858')
assert(native_options.available())
-- Returning to the menu can leave this module loaded while the next
-- admission constructs a different seat. Each source must keep its own seat.
local saved_resolver = X4LAN_RESOLVE_STRING
X4LAN_RESOLVE_STRING = {parse_hex = function(value) return value end}
local first_seat = {controlled_actor = function() return '0x71' end}
local next_seat = {controlled_actor = function() return '0x72' end}
source.new_x4(motion_config, windows_path, pinned, udp, '45858', true, first_seat)
local first_actor = native_options.actor
source.new_x4(motion_config, windows_path, pinned, udp, '45858', true, next_seat)
assert(first_actor() == '0x71' and native_options.actor() == '0x72')
first_seat.controlled_actor = function() return nil end
assert(first_actor() == nil and native_options.actor() == '0x72')
-- A paused observer, a GAP or a failed local send is not a first pose.
-- Only fixed labels may be reported, once per stage and per admission.
do
    local sent = false
    local transport = {open = function() return {send = function() return sent end} end}
    local offset = #lines
    next_seat.flight_ready = function() return not docked end
    source.new_x4(motion_config, windows_path, pinned, transport, '45858', true, next_seat)
    for _ = 1, 3 do
        assert(native_options.available() and not native_options.flight_ready())
    end
    native_options.send('GAP')
    docked = false
    assert(native_options.flight_ready())
    native_options.send('SAMPLE4|private')
    sent = true
    native_options.send('SAMPLE4|private')
    native_options.send('SAMPLE4|private')
    local expected = {'seat_and_profile_ready', 'waiting_for_flight', 'flight_ready',
                      'sample_send_failed', 'first_sample_sent'}
    assert(#lines == offset + #expected)
    for i, stage in ipairs(expected) do
        assert(lines[offset + i] == '[X4LAN] AUTH_COMPANY_MOTION_START ' .. stage)
    end
    docked = true
    source.new_x4(motion_config, windows_path, pinned, transport, '45858', true, first_seat)
    assert(not native_options.available())
    assert(lines[#lines] == '[X4LAN] AUTH_COMPANY_MOTION_START waiting_for_control')
end
X4LAN_RESOLVE_STRING = saved_resolver
source.new_x4(motion_config, windows_path, pinned, udp, '45858')
config = native_options.make_sampler(actor, function() return true end)
assert(config.expected_save_path == windows_path)
assert(config.normalize_save_path(current_path) == windows_path)
assert(config.normalize_save_path('C:/Users/Player/45857/save') == nil)
current_path = 'C:/Users/Other/45858/save'
assert(not native_options.available())

-- Launch configuration negotiates the wire independently of optional UI
-- construction. Exercise real native-wrapper wiring for both startup faults.
X4LAN_COMPANY_OBSERVER_STREAM = dofile('src/authority/lua/company_observer_stream.lua')
local map_binding = {epoch=epoch, sector_macro='sector_a', index=2, actor='0xd', code='ABC-123'}
X4LAN_COMPANY_OBSERVER_TARGET = {new_x4=function()
    return {tick=function() end, matches=function() return false end, close=function() end}
end}
X4LAN_COMPANY_OBSERVER_MAP = {new_x4=function()
    return {tick=function() return map_binding end, matches=function() return true end, close=function() end}
end}
motion_config.private_map_marker = true
udp.monotonic = function() return 30 end
for _, marker in ipairs({false, {new_x4=function() error('renderer initialization failed') end}}) do
    X4LAN_COMPANY_MAP_MARKER = marker or nil
    local sent = {}
    local local_prefix = 'C|test|' .. generation .. '|'
    local sample = local_prefix .. table.concat(
        {'REMOTE','map','1',epoch,2,generation,1,'sector_a',1,2,3,'-','-','-',4,5,30}, '|')
    udp.open = function()
        return {
            send=function(_, row) sent[#sent + 1] = row; return true end,
            receive=function() local row = sample; sample = nil; return row end,
        }
    end
    source.new_x4(motion_config, windows_path, pinned, udp, '45858')
    assert(lines[#lines] == '[X4LAN] AUTH_COMPANY_MAP_MARKER_UNAVAILABLE')
    assert(native_options.observer)
    native_options.observer:tick(true)
    assert(sent[2] == local_prefix .. 'VIEW|map|1|' .. epoch .. '|sector_a|2|0xd|ABC-123')
    assert(#sent == 3 and sent[3]:sub(#local_prefix+1):match('^SEEN|map|1|'))
    native_options.observer:close()
end
X4LAN_COMPANY_MAP_MARKER = nil

-- Exercise the observer returned by the real constructor. Both configured
-- NPC readers must publish their own view and release it when the source ends.
do
    local npc = {epoch=epoch, sector_macro='sector_a', index=943, actor='0x41', code='MFQ-419'}
    local packets, closed_modes = {}, {}
    local config = {port=1, lease='test', generation=generation, nonce=nonce, index=index,
                    observed_npc_index=npc.index, observed_npc_code=npc.code}
    X4LAN_NPC_COCKPIT_OBSERVER = {new_x4=function(_, own_index, _, options)
        assert(own_index == index and options.target_index == npc.index and options.target_code == npc.code)
        return {tick=function() return npc end,
                close=function() closed_modes[options.mode] = true end}
    end}
    udp.open = function()
        return {send=function(_, packet) packets[#packets+1] = packet; return true end,
                receive=function() return nil end}
    end
    source.new_x4(config, windows_path, pinned, udp, '45858')
    local npc_stream = assert(native_options.observer)
    npc_stream:tick(true)
    local prefix = 'C|test|' .. generation .. '|VIEW|'
    local view = '|1|' .. epoch .. '|sector_a|943|0x41|MFQ-419'
    assert(packets[1] == prefix .. 'cockpit' .. view and packets[2] == prefix .. 'map' .. view,
           'configured NPC radar and map views must reach the movement channel')
    npc_stream:close()
    assert(closed_modes.radar and closed_modes.map)
end

-- A pure publisher does not construct an observer, and still emits native samples.
source.new = make_source
motion_config.private_map_marker = nil
current_path = windows_path
local sent, event, socket_closes = {}, nil, 0
RegisterEvent = function(_, callback) event = callback; return true end
UnregisterEvent = function(name, callback)
    assert(name == 'X4AuthorityJobDescriptorProbe.Result' and callback == event)
    event = nil
end
udp.open = function()
    return {
        send = function(_, row) assert(socket_closes == 0); sent[#sent + 1] = row; return true end,
        close = function() socket_closes = socket_closes + 1 end,
    }
end
X4LAN_COMPANY_OBSERVER_MAP.new_x4 = function() error('publisher created an observer') end
X4LAN_AUTHORITY_SOURCE_MOTION_SAMPLER.new_x4 = function(options)
    assert(options.guard() and options.capture_clock() == 30)
    return {
        register = function(_, row, entity) return options.saved_baseline_guard(row, entity) end,
        tick = function() return true end,
        state = function() return 'ready' end,
        expected_request = function() return nonce end,
        event = function()
            return true, {epoch=epoch, index=index, sequence=1, sector_macro='sector_a',
                          source_time=29, capture_time=30, x=1, y=2, z=3}
        end,
    }
end
local before = #lines
local publisher = source.new_x4(motion_config, windows_path, pinned, udp, '45858', true)
publisher:set_running(true)
publisher:tick()
assert(#sent == 0 and publisher:is_running())
docked = false
publisher:tick()
event(nil, nonce .. '|response')
assert(#lines == before and #sent == 1)
assert(sent[1] == 'C|test|' .. generation .. '|SAMPLE3|' .. epoch ..
                 '|' .. index .. '|1|sector_a|29|30|1|2|3|-|-|-|')
local old_callback = event
publisher:close()
publisher:close()
assert(event == nil and socket_closes == 1 and #sent == 2 and sent[2]:match('|GAP$'))
old_callback(nil, nonce .. '|response')
assert(#sent == 2)

-- Exercise the real correlated descriptor, sampler, and Company owner.
local descriptor = dofile('tools/dev/authority_job_descriptor_probe.lua')
local function transit_case(response, allow_gap, return_to_origin, oriented, suspend_in_transit)
    local now, current_actor, x = 1, actor, 10
    local issued, sent, failed = {}, {}, {}
    local client = make_source({
        epoch = epoch, index = index,
        actor = function() return current_actor end,
        available = function() return true end,
        send = function(payload) sent[#sent + 1] = payload end,
        make_sampler = function(id, guard)
            return sampler.new({
                enabled = true, epoch = epoch, generation = generation, nonce = nonce,
                max_tracks = 1, scan_budget = 1, interval = .10, timeout = 1,
                min_dt = .02, max_dt = 1, real_time_motion = true,
                allow_superhighway_gap = allow_gap, real_time_orientation = oriented,
                clock = function() return now end, guard = guard, actor_key = tostring,
                binding_guard = function() return false end, saved_baseline_limit = index,
                saved_baseline_guard = function(row, value)
                    return row.index == index and value == id and current_actor == id
                end,
                reader_factory = function(row, value, rid)
                    return descriptor.new({
                        enabled = true, epoch = epoch, request_id = rid, timeout = 1,
                        row = row, actor = value, saved_baseline = index,
                        allow_superhighway_gap = allow_gap, guard = guard,
                        include_local_sector = true, include_capture_time = true, include_orientation = oriented,
                        capture_clock = function() return now end,
                        clock = function() return now end, game_time = function() return now end,
                        actor_key = tostring, hex_key = function(hex) return tostring(tonumber(hex)) end,
                        issue = function(_, _, args)
                            assert(args.allow_superhighway_gap == (allow_gap and true or nil))
                            issued[#issued + 1] = args.request_id
                            return true
                        end,
                        snapshot = function(_, sector)
                            return {sector_local = tostring(tonumber(sector)), x = x, y = 0, z = 0,
                                game_before = now, game_after = now,
                                capture_before = now, capture_after = now,
                                yaw = now == 1 and 0 or 3, pitch = -.25, roll = .5}
                        end,
                    })
                end,
                fault = function(reason) failed[#failed + 1] = reason end,
            })
        end,
    })
    local function reply(t, result, response_epoch, response_index)
        now = t
        client:tick()
        client:event(table.concat({assert(issued[#issued]), response_epoch or epoch,
            response_index or index, result}, '|'))
    end
    local old = 'ok|0x2cc|ship_macro|owner|0x111|sector_a'
    local new = return_to_origin and old or 'ok|0x2cc|ship_macro|owner|0x112|sector_b'
    local result_sector = return_to_origin and 'sector_a' or 'sector_b'
    client:set_running(true)
    reply(1, old)
    x = 12
    reply(1.2, old)
    local format = oriented and 'SAMPLE4' or 'SAMPLE3'
    local angles = oriented and '3|%-0%.25|0%.5|' or ''
    assert(sent[1] == format .. '|' .. epoch .. '|1961|1|sector_a|1|1|10|0|0|-|-|-|'
        .. (oriented and '0|-0.25|0.5|' or ''))
    assert(sent[2]:match('^' .. format .. '|.*|2|sector_a.*|10%.?[%d]*|0|0|' .. angles .. '$'))
    if response then
        now = 1.4
        client:tick()
        local rid = issued[#issued]
        if response == 'binding' then current_actor = actor + 1 end
        local packet = table.concat({rid, response == 'epoch' and generation or epoch,
            response == 'index' and index + 1 or index, ({
                binding = 'transit|0x2cc', epoch = 'transit|0x2cc', index = 'transit|0x2cc',
            })[response] or response}, '|')
        client:event(packet)
        assert(#failed == 1 and sent[3] == 'GAP')
        current_actor = actor
        reply(2, new)
        assert(#issued == 3 and #sent == 3)
        return
    end

    reply(1.4, 'transit|0x2cc')
    assert(sent[3] == 'GAP' and #issued == 3)
    local stale = issued[3]
    now = 1.45
    client:tick()
    assert(#issued == 3)
    reply(1.6, 'transit|0x2cc')
    assert(#sent == 3 and #issued == 4)
    if suspend_in_transit then
        client:set_running(false)
        assert(sent[4] == 'GAP')
        client:set_running(true)
        reply(1.8, 'transit|0x2cc')
        assert(sent[5] == 'GAP', 'a new flight window needs its own transit notice')
        reply(2, new)
        assert(#failed == 0 and sent[6]:match('|3|' .. result_sector .. '.*|%-|%-|%-|' .. angles .. '$'))
        return
    end
    now = 1.8
    client:tick()
    client:event(stale .. '|' .. epoch .. '|' .. index .. '|transit|0x2cc')
    assert(#sent == 3 and #issued == 5)
    x = 700
    reply(1.8, new)
    assert(#failed == 0 and sent[4]:match('|3|' .. result_sector .. '.*|%-|%-|%-|' .. angles .. '$'))
    x = 702
    reply(2, new)
    assert(sent[5]:match('|4|' .. result_sector .. '.*|10%.?[%d]*|0|0|' .. angles .. '$'))
end

transit_case(nil, true)
transit_case(nil, true, true)
transit_case(nil, true, false, true)
transit_case(nil, true, false, true, true)
for _, response in ipairs({'unavailable', 'transit|0x2cd', 'transit|0x2cc|junk',
                            'transit0x2cc', 'binding', 'epoch', 'index'}) do
    transit_case(response, true)
end
transit_case('transit|0x2cc', false)
