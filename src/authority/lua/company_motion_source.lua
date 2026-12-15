-- Read-only selected-player source. The existing participant owns the update hook.
local M = {}
local armed_seat

-- The native sampler reports only these operations and binding checks. Never
-- log an unrecognized value, which could include an engine event or Lua error.
local fault_labels = {}
local binding_checks = {'actor_key', 'id_convert', 'id_roundtrip', 'dock_values', 'external_binding'}
for _, operation in ipairs({'register', 'tick', 'sample', 'event', 'reset', 'close', 'discard_pending'}) do
    fault_labels[operation] = true
    for _, check in ipairs(binding_checks) do
        fault_labels[operation .. '_' .. check] = true
    end
end

for _, check in ipairs({'clock_invalid', 'clock_regressed', 'deadline', 'guard_error',
                         'guard_rejected', 'request_counter', 'request_format', 'reader_factory'}) do
    fault_labels['tick_' .. check] = true
end
for _, operation in ipairs({'tick_reader_start', 'tick_reader_tick'}) do
    fault_labels[operation] = true
    for _, check in ipairs({'clock_failed', 'clock_invalid', 'clock_timeout', 'context_lost',
                             'guard_failed', 'dispatch', 'reentrant', 'state_changed',
                             'callback_failed', 'unavailable', 'not_waiting', 'not_idle',
                             'actor_id', 'game_time', 'deadline'}) do
        fault_labels[operation .. '_' .. check] = true
    end
end

for _, check in ipairs({'response_type', 'response_mismatch', 'descriptor_unavailable',
                         'descriptor_invalid', 'transit_rejected', 'actor_changed', 'sector_id',
                         'snapshot_callback', 'snapshot_invalid', 'capture_clock_invalid', 'orientation_invalid',
                         'snapshot_ship_invalid', 'snapshot_sector_invalid', 'snapshot_sector_missing',
                         'snapshot_sector_changed', 'snapshot_highway_unconfirmed',
                         'clock_invalid', 'clock_timeout', 'context_lost', 'clock_failed',
                         'guard_failed', 'reentrant', 'state_changed', 'callback_failed', 'unavailable'}) do
    fault_labels['sample_reader_response_' .. check] = true
end
fault_labels.sample_boundary_recheck_exhausted = true

function M.arm(verified_seat)
    assert(armed_seat == nil or armed_seat == verified_seat)
    armed_seat = verified_seat
end

function M.new(options)
    local running, active, reset, failed = false, false, false, false
    local sampler, actor, in_transit
    local visit_sector, visit_start
    local observer = options.observer
    local cockpit_health = options.cockpit_health
    local api = {}

    function api:is_running()
        return running and not failed
    end

    local function available()
        return api:is_running() and options.available() == true
    end

    local function flight_ready()
        return options.flight_ready == nil or options.flight_ready() == true
    end

    local function contact_gap()
        if observer and observer.clear_active_pilot_roster then
            observer:clear_active_pilot_roster()
        end
        if observer and observer.contact_gap then pcall(observer.contact_gap, observer) end
    end

    local function suspend()
        if not active then return end
        active, reset, in_transit = false, true, false
        if sampler and sampler:state() == 'pending' then assert(sampler:discard_pending()) end
        if cockpit_health then cockpit_health:gap() end
        contact_gap()
        options.send('GAP')
    end

    local function sample_outcome(ok, gap)
        if not ok then
            failed = true
        elseif gap == 'superhighway_transit' or gap == 'superhighway_boundary_recheck' then
            local was_in_transit = in_transit
            if not was_in_transit then
                in_transit = true
                if cockpit_health then cockpit_health:gap() end
                contact_gap()
                options.send('GAP')
            end
            if options.superhighway_gap and (not was_in_transit or gap == 'superhighway_boundary_recheck') then
                options.superhighway_gap(gap)
            end
            return false
        elseif gap == 'pending_timeout' then
            if options.pending_timeout then options.pending_timeout() end
        else
            return true
        end
        suspend()
        return false
    end

    local function observe(enabled)
        if observer and not pcall(observer.tick, observer, enabled, enabled and not in_transit) then
            pcall(observer.close, observer)
            observer = nil
            options.observer_fault()
        end
    end

    function api:set_running(value)
        running = value
        if not running then suspend(); observe(false) end
    end

    function api:event(row)
        if not sampler or type(row) ~= 'string' then return end
        local request = sampler:expected_request()
        if not request or row:sub(1, 33) ~= request .. '|' then return end
        if not available() or not flight_ready() then
            suspend()
            return
        end
        local ok, sample, gap = sampler:event(row)
        if not sample_outcome(ok, gap) or not sample then return end
        in_transit = false
        if cockpit_health then cockpit_health:sample(sample.sequence) end
        local rate = sample.real_velocity
        local function number(value) return string.format('%.17g', value) end
        local fields = {
            sample.version == 4 and 'SAMPLE4' or 'SAMPLE3', sample.epoch, tostring(sample.index),
            string.format('%.0f', sample.sequence), sample.sector_macro,
            number(sample.source_time), number(sample.capture_time),
            number(sample.x), number(sample.y), number(sample.z),
            rate and number(rate.x) or '-', rate and number(rate.y) or '-',
            rate and number(rate.z) or '-',
        }
        if sample.version == 4 then
            local orientation = sample.orientation
            fields[#fields + 1] = number(orientation.yaw)
            fields[#fields + 1] = number(orientation.pitch)
            fields[#fields + 1] = number(orientation.roll)
        end
        if options.sector_visit_trial then
            -- The sampler numbers successful measurements consecutively.
            -- Repeat the first sequence of this visit even across local
            -- packet loss. A pause or a velocity gap alone starts no visit.
            if visit_sector ~= sample.sector_macro then
                visit_sector, visit_start = sample.sector_macro, sample.sequence
            end
            fields[#fields + 1] = string.format('%.0f', visit_start)
        end
        fields[#fields + 1] = ''
        options.send(table.concat(fields, '|'))
    end

    function api:active_pilot_revision(index)
        if index ~= options.index and observer and not in_transit and available() then
            return observer:active_pilot_revision(index)
        end
    end

    function api:tick()
        local enabled = available()
        if cockpit_health then cockpit_health:tick() end
        observe(enabled)
        -- Docking is temporary. Do not register a docked ship with the
        -- free-flight sampler or let a late descriptor poison its binding.
        if not enabled or not flight_ready() then suspend(); return end
        if not sampler then
            actor = options.actor()
            if not actor then return end
            sampler = assert(options.make_sampler(actor, available))
            if not sampler:register({
                epoch = options.epoch, index = options.index, classification = 'saved_baseline',
            }, actor) then failed = true; return end
        end
        active = true
        if reset then
            if not sampler:reset_baseline(options.index) then failed = true; suspend(); return end
            reset = false
        end
        local ok, _, gap = sampler:tick()
        sample_outcome(ok, gap)
    end

    return api
end

function M.new_x4(config, save_path, pinned, udp, windows_company_profile, publisher_only, session_seat)
    assert(publisher_only == nil or type(publisher_only) == 'boolean')
    assert(session_seat == nil or type(session_seat.controlled_actor) == 'function')
    local ffi = require('ffi')
    assert(windows_company_profile == nil or ffi.os == 'Windows')
    ffi.cdef[[bool IsGamePaused(void); bool IsPlayerValid(void); const char* GetSaveFolderPath(void);]]
    local C = ffi.C
    local resolve = X4LAN_RESOLVE_STRING
    local normalize_path = X4LAN_REPLICA_MOTION_BINDING.normalize_profile_save_path
    local function normalize(path)
        return normalize_path(path, windows_company_profile)
    end
    local expected = assert(normalize(save_path))
    local net = udp.open('127.0.0.1', config.port)
    local closed = false
    -- One set of startup observations per menu admission. No packet data,
    -- local paths or native identifiers are written to the game log.
    local startup = session_seat and {}
    local function observe_startup(stage)
        if not startup or startup[stage] then return end
        startup[stage] = true
        pcall(DebugError, '[X4LAN] AUTH_COMPANY_MOTION_START ' .. stage)
    end
    local function controlled_actor()
        -- Direct joins arm their seat after construction. Menu joins supply
        -- the seat for this particular admission, even across a retained UI.
        local seat = session_seat or armed_seat
        return seat and seat:controlled_actor()
    end
    local function actor()
        local selected = controlled_actor()
        return selected and resolve.parse_hex(selected) or nil
    end
    local function available()
        if closed or not C.IsPlayerValid() or C.IsGamePaused() then return false end
        if not actor() then
            observe_startup('waiting_for_control')
            return false
        end
        local actual = C.GetSaveFolderPath()
        local matches = actual ~= nil and actual ~= ffi.NULL and normalize(ffi.string(actual)) == expected
        if startup then observe_startup(matches and 'seat_and_profile_ready' or 'profile_unavailable') end
        return matches
    end
    local prefix = 'C|' .. config.lease .. '|' .. config.generation .. '|'
    local cockpit_health
    if config.cockpit_health == true then
        local health = assert(X4LAN_COMPANY_COCKPIT_HEALTH)
        cockpit_health = health.motion_link(health.new({enabled=true, lease=config.nonce,
            epoch=pinned.epoch, index=config.index, clock=udp.monotonic, available=available,
            controlled_actor=controlled_actor,
            read_health=X4LAN_COMBAT_OBSERVER.read_lua_health, trace=config.trace_cockpit_health,
            preview=config.shield_preview_trial == true and health.shield_view(ffi) or nil,
            on_receipt=function(row)
                local fields = {'HEALTH_RESULT', row.generation, row.epoch, row.index,
                    row.window, string.format('%.0f', row.sequence), row.status}
                if row.status == 'confirmed' then
                    for _, key in ipairs({'shield', 'maxshield', 'hull', 'maxhull'}) do
                        fields[#fields + 1] = string.format('%.17g', row[key])
                    end
                end
                return net:send(prefix .. table.concat(fields, '|'))
            end,
        }))
    end
    local function observer_fault()
        DebugError('[X4LAN] AUTH_COMPANY_OBSERVER_UNAVAILABLE')
    end
    local ok, observer = pcall(function()
        if publisher_only then return nil end
        if config.observed_npc_index then
            assert(not config.playback_index and not config.cockpit_radar_playback)
            assert(config.registered_npc_alignment_trial ~= true or config.registered_npc_hold_trial == true)
            local measure = config.registered_npc_local_measurement == true
            assert(not measure or (config.registered_npc_hold_trial ~= true and
                config.index == 1073 and config.observed_npc_index == 943 and config.observed_npc_code == 'MFQ-419'))
            local hold_trial
            local function send_npc_measurement(message)
                local packet = prefix .. message
                return #packet <= 576 and net:send(packet) == true
            end
            local function radar_withdrawn()
                if hold_trial then hold_trial:withdraw() end
            end
            local function npc_reader(mode)
                return assert(X4LAN_NPC_COCKPIT_OBSERVER.new_x4(pinned, config.index, available, {
                    enabled = true, mode = mode, target_index = config.observed_npc_index,
                    target_code = assert(config.observed_npc_code), clock = udp.monotonic,
                    observe_health = config.observe_npc_health == true,
                    local_measurement = measure and mode == 'radar',
                    send_measurement = measure and mode == 'radar' and send_npc_measurement or nil,
                    on_withdrawal = config.registered_npc_hold_trial == true and mode == 'radar' and radar_withdrawn or nil,
                }))
            end
            local readers = {cockpit = npc_reader('radar'), map = npc_reader('map')}
            local shield_sync
            if config.sync_npc_shield == true then
                assert(config.observe_npc_health == true and not measure and not cockpit_health
                    and not config.registered_npc_hold_trial and (config.index == 1073 or config.index == 1074)
                    and config.observed_npc_index == 943 and config.observed_npc_code == 'MFQ-419')
                local shooter_window
                if config.sync_npc_shooter == true then
                    shooter_window = assert(X4LAN_COMPANY_GUN_SOURCE.npc_shield_window)
                end
                shield_sync = X4LAN_NPC_SHIELD_SYNC.new({
                    reader=readers.cockpit, lease=config.nonce, epoch=pinned.epoch,
                    available=available, clock=udp.monotonic, shooter_window=shooter_window,
                })
            end
            if config.registered_npc_hold_trial == true then
                hold_trial = assert(X4LAN_REGISTERED_NPC_HOLD_TRIAL.new_x4({
                    enabled = true, pinned = pinned, own_index = config.index, target_index = config.observed_npc_index,
                    target_code = config.observed_npc_code, radar = readers.cockpit, nonce = config.nonce,
                    expected_save_path = expected, clock = udp.monotonic, guard = available, own_actor = actor,
                    alignment = config.registered_npc_alignment_trial == true,
                }))
            end
            local stream = X4LAN_COMPANY_OBSERVER_STREAM.new(readers, pinned.epoch, net, prefix, udp.monotonic,
                                                             nil, nil, hold_trial, cockpit_health)
            if shield_sync then
                stream:attach_npc_shield(shield_sync, config.sync_npc_shooter == true and config.index or nil)
            end
            return stream
        end
        local map = X4LAN_COMPANY_OBSERVER_MAP.new_x4(pinned, config.index, available)
        local readers, trial, pilot_roster, stream
        local contact
        if config.private_radar_contact == true then
            assert(config.cockpit_radar_playback == true and not config.playback_index)
            contact = {nonce = config.nonce, index = config.index}
        end
        if config.private_radar_placement == true then
            assert(contact, 'private radar placement requires the authenticated cockpit scope')
            contact.placement = function(scope, roster, visible)
                local playback_released
                if config.cockpit_native_velocity == true then
                    playback_released = function(index, actor)
                        return trial ~= nil and trial:radar_placement_released(index, actor) == true
                    end
                end
                return assert(X4LAN_COMPANY_RADAR_PLACEMENT).new_x4({
                    epoch = pinned.epoch, count = pinned.issued_count, own_index = config.index,
                    lease = config.nonce, clock = udp.monotonic, available = available,
                    scope = scope, roster = roster, visible = visible, playback_released = playback_released,
                    retired_transit = trial and trial.retired_transit and function(index)
                        return trial:retired_transit(index)
                    end,
                    consume_transit = trial and trial.consume_transit and function(index, proof)
                        return trial:consume_transit(index, proof)
                    end,
                    early_verify_trial = true,
                    on_arrival = function(index) pilot_roster:refresh_after_arrival(index) end,
                })
            end
        end
        if config.cockpit_radar_playback == true then
            local max_pilots = config.cockpit_max_pilots or (config.playback_index and 1 or 3)
            local playback_mod = assert(X4LAN_COMPANY_COCKPIT_PLAYBACK)
            if max_pilots > 1 or config.playback_index == nil then
                local multi = assert(X4LAN_COMPANY_COCKPIT_OBSERVER).new_multi_x4(pinned, config.index, available, {
                    max_pilots = max_pilots,
                    observe_crewed_pilots = session_seat ~= nil and config.playback_index == nil,
                    track_idle_pilots = session_seat ~= nil and config.playback_index == nil
                        and config.private_radar_placement ~= true and config.private_cockpit_crossing ~= true
                        and (config.cockpit_native_velocity ~= true or (config.cockpit_continuous_playback == true
                            and config.flight_trail_trial == true and config.trial_cockpit_native_velocity_5000 ~= true)),
                    read_radar_range = config.cockpit_continuous_playback == true
                        or config.trial_first_contact == true or config.private_radar_placement == true
                        or config.private_cockpit_crossing == true,
                    read_contact_scope = contact ~= nil,
                    clock = udp.monotonic,
                })
                if config.playback_index == nil then pilot_roster = multi end
                readers = {map = map}
                for slot_name, reader in pairs(multi.readers) do
                    readers[slot_name] = reader
                end
                local function active_revision(index)
                    if stream then
                        local revision, active = stream:active_pilot_revision(index)
                        if active then return revision end
                    end
                end
                local created, candidate = pcall(playback_mod.new_multi_x4,
                                                 config, pinned, multi.readers, available, udp.monotonic, active_revision)
                if created then trial = candidate
                else DebugError('[X4LAN] AUTH_COMPANY_SHIP_PLAYBACK_STOP initialization') end
            else
                local cockpit = assert(X4LAN_COMPANY_COCKPIT_OBSERVER).new_x4(pinned, config.index, available, {
                    radar_fallback = true,
                    target_index = config.playback_index,
                    clock = udp.monotonic,
                })
                readers = {cockpit = cockpit, map = map}
                local created, candidate = pcall(playback_mod.new_x4,
                                                 config, pinned, cockpit, available, udp.monotonic)
                if created then trial = candidate
                else DebugError('[X4LAN] AUTH_COMPANY_SHIP_PLAYBACK_STOP initialization') end
            end
        else
            local cockpit = X4LAN_COMPANY_OBSERVER_TARGET.new_x4(pinned, config.index, available)
            readers = {cockpit = cockpit, map = map}
            if config.playback_index then
                local created, candidate = pcall(X4LAN_COMPANY_HULL_TRIAL and X4LAN_COMPANY_HULL_TRIAL.new_x4,
                                                 config, pinned, cockpit,
                                                 available, udp.monotonic)
                if created then trial = candidate
                else DebugError('[X4LAN] AUTH_COMPANY_SHIP_PLAYBACK_STOP initialization') end
            end
        end
        local map_marker
        local map_timing = config.private_map_marker == true
        if map_timing then
            local created, marker = pcall(X4LAN_COMPANY_MAP_MARKER and X4LAN_COMPANY_MAP_MARKER.new_x4)
            if created and marker then map_marker = marker
            else DebugError('[X4LAN] AUTH_COMPANY_MAP_MARKER_UNAVAILABLE') end
        end
        stream = X4LAN_COMPANY_OBSERVER_STREAM.new(readers, pinned.epoch, net, prefix, udp.monotonic, trial,
                                                pilot_roster, nil, cockpit_health, map_marker, map_timing, contact,
                                                config.flight_trail_trial == true)
        if map_timing and config.cockpit_radar_playback == true and not config.playback_index then
            stream:enable_company_knowledge(config.index, config.nonce, available)
        end
        return stream
    end)
    if not ok then observer = nil; observer_fault() end
    local source = M.new({
        observer = observer, observer_fault = observer_fault,
        cockpit_health = cockpit_health,
        superhighway_gap = function(reason) DebugError('[X4LAN] AUTH_COMPANY_MOTION_SOURCE_GAP ' .. reason) end,
        pending_timeout = function() DebugError('[X4LAN] AUTH_COMPANY_MOTION_SOURCE_GAP pending_timeout') end,
        epoch = pinned.epoch, index = config.index, available = available, actor = actor,
        sector_visit_trial = config.sector_visit_trial == true,
        flight_ready = function()
            local seat = session_seat or armed_seat
            local ready = seat and seat:flight_ready()
            if startup then observe_startup(ready == true and 'flight_ready' or 'waiting_for_flight') end
            return ready
        end,
        send = function(payload)
            local sent = net:send(prefix .. payload)
            if startup and payload ~= 'GAP' then
                observe_startup(sent and 'first_sample_sent' or 'sample_send_failed')
                if sent then startup = nil end
            end
        end,
        make_sampler = function(selected, guard)
            return X4LAN_AUTHORITY_SOURCE_MOTION_SAMPLER.new_x4({
                enabled = true, epoch = pinned.epoch, generation = config.generation,
                nonce = config.nonce, max_tracks = 1, scan_budget = 1,
                interval = .10, timeout = 1, min_dt = .02, max_dt = 1,
                real_time_motion = true, real_time_orientation = true, capture_clock = udp.monotonic, recover_expired_pending = true,
                allow_superhighway_gap = true, recheck_superhighway_boundary = true,
                expected_save_path = expected, normalize_save_path = normalize,
                guard = guard, binding_guard = function() return false end,
                saved_baseline_limit = pinned.issued_count,
                saved_baseline_guard = function(row, entity)
                    return row.index == config.index and entity == selected and actor() == selected
                end,
                descriptor = X4LAN_AUTHORITY_JOB_DESCRIPTOR_PROBE, resolve = resolve,
                diagnostics = true,
                fault = function(reason)
                    local label = fault_labels[reason] and reason or 'unknown'
                    DebugError('[X4LAN] AUTH_COMPANY_MOTION_SOURCE_FAILED ' .. label)
                end,
            })
        end,
    })
    local event_name = 'X4AuthorityJobDescriptorProbe.Result'
    local function on_descriptor(_, row)
        if not closed then source:event(row) end
    end
    assert(RegisterEvent(event_name, on_descriptor) ~= false)
    function source:close()
        if closed then return end
        closed = true
        -- Returning to the title can retain Lua event handlers. Release the
        -- socket even when an observer has already failed during teardown.
        local unregistered, result = pcall(UnregisterEvent, event_name, on_descriptor)
        local stopped = pcall(self.set_running, self, false)
        local observers_closed = not observer or pcall(observer.close, observer)
        local health_closed = not cockpit_health or pcall(cockpit_health.close, cockpit_health)
        net:close()
        assert(unregistered and result ~= false and stopped and observers_closed and health_closed,
               'Company motion source cleanup failed')
    end
    return source
end

X4LAN_COMPANY_MOTION_SOURCE = M
return M
