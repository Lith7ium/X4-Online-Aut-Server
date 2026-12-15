-- Exchange observations between X4 and its own launcher. This reader has no game setters.
local M = {}
local SLOT_NAMES = {'cockpit', 'map'}
local HEARTBEAT_SECONDS = 0.5
local ROSTER_TTL = 3
local MAX_PILOT_INDEX = 200000
local MAX_PILOTS = 3
local MAX_COUNTER = 9007199254740991
local MAX_LEGACY_PACKET, MAX_ORIENTED_PACKET = 576, 640
local ROSTER_SAMPLE_SUFFIX = '|@roster|'
local MAX_ROSTER_SUFFIX_BYTES = #ROSTER_SAMPLE_SUFFIX + 16 + MAX_PILOTS * 7
local TRAIL_SAMPLE_SUFFIX = '|@trail|'
local MAX_NATIVE_PACKET, TRAIL_POINT_CHARS, MAX_TRAIL_POINTS = 768, 96, 3
local BASE64 = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/'
local ffi

local function same_binding(left, right)
    if left == nil or right == nil then return left == right end
    return left.epoch == right.epoch and left.index == right.index and left.sector_macro == right.sector_macro
        and left.actor == right.actor and left.code == right.code
        and left.observation_only == right.observation_only
        and left.idle_captain == right.idle_captain
end

local function counter(text)
    if not text:match('^[1-9]%d*$') or #text > 16 then return nil end
    local value = tonumber(text)
    return value and value <= MAX_COUNTER and value or nil
end

local function coordinate(text, limit)
    if not text:match('^[%d%.eE+%-]+$') then return nil end
    local value = tonumber(text)
    return value and value >= -limit and value <= limit and value or nil
end

local function valid_sample(row)
    if #row[6] ~= 32 or not row[6]:match('^[0-9a-f]+$') or not counter(row[7]) then return false end
    for field = 9, 11 do
        if not coordinate(row[field], 10000000) then return false end
    end
    for field = 15, 16 do
        local timestamp = coordinate(row[field], 1e12)
        if not timestamp or timestamp < 0 then return false end
    end
    if row[12] == '-' and row[13] == '-' and row[14] == '-' then return true end
    for field = 12, 14 do
        if not coordinate(row[field], 5000) then return false end
    end
    return true
end

local function decode_trail(encoded, latest)
    local count = #encoded / TRAIL_POINT_CHARS
    if count < 1 or count > MAX_TRAIL_POINTS or count % 1 ~= 0 or latest[12] == '-' then return nil end
    ffi = ffi or require('ffi')
    if not ffi.abi('le') then return nil end
    -- Nine binary64 values per point. The fixed encoding needs no padding.
    local values = ffi.new('double[?]', count * 9)
    local bytes = ffi.cast('uint8_t *', values)
    local offset = 0
    for start = 1, #encoded, 4 do
        local word = 0
        for i = start, start + 3 do
            local digit = BASE64:find(encoded:sub(i, i), 1, true)
            if not digit then return nil end
            word = word * 64 + digit - 1
        end
        bytes[offset] = math.floor(word / 65536)
        bytes[offset + 1] = math.floor(word / 256) % 256
        bytes[offset + 2] = word % 256
        offset = offset + 3
    end
    local sequence, source, capture = tonumber(latest[7]), tonumber(latest[15]), tonumber(latest[16])
    local points, last_source, last_capture = {}, 0, -1
    for index = 1, count do
        local row = {}
        for field = 1, 9 do row[field] = values[(index - 1) * 9 + field - 1] end
        if row[1] ~= sequence - count + index - 1 or row[1] < 1
                or not (row[2] >= last_source and row[2] <= source)
                or not (row[3] >= 0 and row[3] > last_capture and row[3] < capture and capture - row[3] <= 1) then
            return nil
        end
        for field = 4, 9 do
            local limit = field <= 6 and 10000000 or 5000
            if not (row[field] >= -limit and row[field] <= limit) then return nil end
        end
        points[index], last_source, last_capture = row, row[2], row[3]
    end
    return points
end

local function remote_sample(row, binding, attitude, trail)
    local velocity
    if row[12] ~= '-' then
        velocity = {x=tonumber(row[12]), y=tonumber(row[13]), z=tonumber(row[14])}
    end
    return {version=attitude and 4 or 3, attitude=attitude, epoch=binding.epoch, index=binding.index, sector_macro=binding.sector_macro,
        generation=row[6], sequence=tonumber(row[7]), x=tonumber(row[9]), y=tonumber(row[10]), z=tonumber(row[11]),
        real_velocity=velocity, source_time=tonumber(row[15]), capture_time=tonumber(row[16]), trail=trail}
end

function M.new(readers, epoch, net, prefix, clock, playback_trial, pilot_roster, hold_trial, cockpit_health,
               map_marker, map_timing, contact, flight_trail_trial)
    assert(not hold_trial or not playback_trial)
    assert(not map_marker or map_timing == true)
    local alignment = hold_trial and hold_trial.alignment_enabled
    local slot_names = {'cockpit'}
    local playback_slots = {cockpit = true}
    for _, extra in ipairs({'cockpit2', 'cockpit3'}) do
        if readers[extra] ~= nil then
            slot_names[#slot_names + 1] = extra
            playback_slots[extra] = true
        end
    end
    slot_names[#slot_names + 1] = 'map'
    local slots = {}
    for _, name in ipairs(slot_names) do
        slots[name] = {reader = assert(readers[name]), serial = 0, next_heartbeat = 0}
    end
    local receive_budget = 8 * #slot_names
    local api = {}
    local npc_shield, npc_shooter
    function api:attach_npc_shield(sync, shooter_index)
        assert(not (npc_shield or hold_trial or playback_trial or cockpit_health))
        assert(slots.cockpit.serial == 0 and slots.cockpit.reader.health_values)
        assert(shooter_index == nil or shooter_index == 1073 or shooter_index == 1074)
        npc_shield = assert(sync)
        npc_shooter = shooter_index
    end
    local roster_revision, roster_packet, roster_deadline = 0, nil, nil
    local roster_indices, placement
    -- The wire roster carries indices and its own revision. This local token
    -- also rotates when the same roster becomes live after a clear or when a
    -- cockpit view ends. The provider still verifies admission generations.
    local active_revision, running, closed = 0, false, false
    local knowledge, knowledge_active

    function api:enable_company_knowledge(index, nonce, available)
        if knowledge or closed or not pilot_roster or not map_timing or not X4LAN_COMPANY_MAP_RECEIVER then return end
        local ok, receiver = pcall(X4LAN_COMPANY_MAP_RECEIVER.new, epoch, index, nonce, function()
            return running and not closed and knowledge_active and roster_deadline
                and clock() < roster_deadline and available() == true
        end, function(payload) return net:send(prefix .. payload) end)
        if ok then knowledge = receiver end
    end

    local function renew_active_revision()
        assert(active_revision < MAX_COUNTER, 'active pilot revision exhausted')
        active_revision = active_revision + 1
    end

    local function clear_roster()
        if not roster_deadline then return end
        roster_deadline, roster_indices = nil, nil
        if pilot_roster then pilot_roster:set_pilot_roster({}) end
        if placement then placement:gap() end
    end

    function api:clear_active_pilot_roster()
        clear_roster()
    end

    function api:active_pilot_revision(index)
        if running and not closed and roster_deadline and clock() < roster_deadline then
            -- The authenticated roster excludes our seat. Only the other trial pilot may join.
            if npc_shooter then
                local other = npc_shooter == 1073 and 1074 or 1073
                return nil, index == 943 and (#roster_indices == 0
                    or (#roster_indices == 1 and roster_indices[1] == other))
            end
            if slots.cockpit.reader:is_active_pilot(index) then return active_revision, true end
            -- The cockpit filters out indices beyond its save's local registry.
            -- A filtered pilot still occupies an index in the authenticated roster.
            for _, reserved in ipairs(roster_indices) do
                if reserved == index then return nil end
            end
            return nil, true
        end
    end
    local published_contact
    if contact and contact.placement then
        placement = contact.placement(
            function() return pilot_roster:current_contact_scope() end,
            function(index, revision)
                return roster_deadline ~= nil and clock() < roster_deadline and revision == roster_revision
                    and slots.cockpit.reader:is_active_pilot(index)
            end,
            function(index)
                for name in pairs(playback_slots) do
                    local binding = slots[name].reader:current()
                    if binding and binding.index == index then return true end
                end
                return false
            end)
    end

    local function publish_contact(scope)
        local old = published_contact
        if (not old and not scope) or (old and scope and old.requested_at == scope.requested_at
                and old.revision == scope.revision) then return end
        published_contact = scope
        local fields = {'RADAR_SCOPE', contact.nonce, epoch, tostring(contact.index),
                        ('%.0f'):format((scope or old).revision), scope and scope.sector_macro or '-',
                        scope and ('%.17g'):format(scope.radar_range_m) or '0',
                        ('%.17g'):format(scope and scope.requested_at or clock())}
        net:send(prefix .. table.concat(fields, '|'))
    end

    function api:contact_gap()
        if contact then
            pilot_roster:clear_contact_scope()
            publish_contact(nil)
        end
        if placement then placement:gap() end
    end

    local function map_display(method, ...)
        if map_marker and not pcall(map_marker[method], map_marker, ...) then
            pcall(map_marker.close, map_marker)
            map_marker = nil
        end
    end

    local function publish_view(slot, name, binding, now, running, refresh)
        if slot.serial == 0 and not running then return end
        local changed = refresh or slot.serial == 0 or not same_binding(binding, slot.binding)
        if changed then
            if npc_shield and name == 'cockpit' then npc_shield:withdraw() end
            if placement and playback_slots[name] and slot.binding and slot.pilot_generation
                    and not same_binding(binding, slot.binding) then
                placement:withdraw_arrival(slot.binding.index, slot.pilot_generation)
            end
            if roster_deadline and name ~= 'map' and slot.binding then renew_active_revision() end
            assert(slot.serial < MAX_COUNTER, 'company view serial exhausted')
            slot.serial = slot.serial + 1
            slot.binding = binding
            slot.map_generation, slot.map_early_ends = nil, nil
            slot.pilot_generation = nil
        elseif not running or now < slot.next_heartbeat then
            return
        end
        slot.next_heartbeat = now + HEARTBEAT_SECONDS
        local fields = {'VIEW', name, ('%.0f'):format(slot.serial), epoch}
        if binding then
            fields[5], fields[6], fields[7], fields[8] =
                binding.sector_macro, tostring(binding.index), binding.actor, binding.code
        else
            fields[5], fields[6], fields[7], fields[8] = '-', '0', '-', '-'
        end
        net:send(prefix .. table.concat(fields, '|'))
    end

    local function current_map_binding(slot)
        local binding = slot.binding
        if binding and slot.reader:matches(epoch, binding.sector_macro, binding.index, binding.actor, binding.code) then
            return binding
        end
    end

    local function renew_map_view(slot, generation, now)
        map_display('end_track', slot.serial, generation)
        -- Reissue the live local selection with a fresh serial before
        -- processing queued packets from the ended subscription.
        publish_view(slot, 'map', current_map_binding(slot), now, true, true)
    end

    local function observe_map_end(slot, generation, now)
        if slot.map_generation == generation then
            renew_map_view(slot, generation, now)
        elseif not slot.map_generation then
            -- UDP may deliver END first. Remember a bounded set of
            -- candidates, then act only when a matching REMOTE corroborates
            -- the generation on this selection serial.
            local early = slot.map_early_ends or {}
            for _, ended in ipairs(early) do
                if ended == generation then return end
            end
            if #early < receive_budget then early[#early + 1] = generation end
            slot.map_early_ends = early
        end
    end

    local function observe_roster(row, packet, now, sample_received_at)
        if not (pilot_roster or npc_shooter) or #row < 3 or #row > 3 + MAX_PILOTS or row[2] ~= epoch then return end
        local revision = counter(row[3])
        if not revision or revision < roster_revision then return end
        local deadline = (sample_received_at or now) + ROSTER_TTL
        if deadline <= now then return end
        if revision == roster_revision then
            if packet ~= roster_packet then return end
            if sample_received_at then return roster_deadline ~= nil and roster_deadline > now end
            if roster_deadline then
                roster_deadline = now + ROSTER_TTL
                return true
            end
        end
        if #row == 4 and row[4] == '-' and not sample_received_at then
            clear_roster()
            roster_revision, roster_packet = revision, packet
            return true
        end
        local indices, previous = {}, 0
        for field = 4, #row do
            local index = counter(row[field])
            if not index or index <= previous or index > MAX_PILOT_INDEX then return end
            indices[#indices + 1], previous = index, index
        end
        if pilot_roster and pilot_roster:set_pilot_roster(indices) ~= true then return end
        renew_active_revision()
        roster_revision, roster_packet, roster_deadline = revision, packet, deadline
        roster_indices = indices
        return true
    end

    local function observe(packet, now, contact_running)
        if #packet > MAX_NATIVE_PACKET or packet:sub(1, #prefix) ~= prefix then return end
        local trailer = packet:find(TRAIL_SAMPLE_SUFFIX, #prefix + 1, true)
        local encoded_trail
        if trailer then
            if flight_trail_trial ~= true or not playback_trial then return end
            encoded_trail = packet:sub(trailer + #TRAIL_SAMPLE_SUFFIX)
            packet = packet:sub(1, trailer - 1)
        end
        if #packet > MAX_ORIENTED_PACKET + MAX_ROSTER_SUFFIX_BYTES then return end
        local marker = packet:find(ROSTER_SAMPLE_SUFFIX, #prefix + 1, true)
        local bundled
        if marker then
            if not pilot_roster or #packet - marker + 1 > MAX_ROSTER_SUFFIX_BYTES then return end
            bundled = packet:sub(marker + #ROSTER_SAMPLE_SUFFIX)
            packet = packet:sub(1, marker - 1)
        end
        if #packet > MAX_ORIENTED_PACKET
                or (#packet > MAX_LEGACY_PACKET and packet:sub(#prefix + 1, #prefix + 8) ~= 'REMOTE4|') then return end
        local row = {}
        for field in (packet:sub(#prefix + 1) .. '|'):gmatch('([^|]*)|') do
            row[#row + 1] = field
        end
        if ((bundled or encoded_trail) and row[1] ~= 'REMOTE' and row[1] ~= 'REMOTE4')
                or (encoded_trail and not bundled) then return end
        if npc_shield and row[1] == 'NPC_SHIELD' then
            npc_shield:receive(row)
            return
        end
        if row[1] == 'RADAR_CONTACT' then
            if placement and contact_running then placement:offer(row) end
            return
        end
        if cockpit_health and (row[1] == 'HEALTH' or row[1] == 'HEALTH_CLEAR'
                or row[1] == 'SHIELD_PREVIEW' or row[1] == 'SHIELD_PREVIEW_CLEAR') then
            cockpit_health:receive(row)
            return
        end
        if row[1] == 'ROSTER' then
            observe_roster(row, packet, now)
            return
        end
        if row[1] == 'MAP_APPLY' then
            if knowledge and #row == 7 then
                pcall(knowledge.receive, knowledge, row, counter(row[4]), now)
            end
            return
        end
        local timed_trial = playback_trial and playback_slots[row[2]] and playback_trial
            or alignment and row[2] == 'cockpit' and hold_trial
        -- Wire shape is fixed by the launcher, even if the optional renderer
        -- never started or was dropped after a UI failure.
        local timed_map = map_timing == true and row[2] == 'map'
        local timed_npc = npc_shield and row[2] == 'cockpit'
        local reset_view = row[1] == 'RESET_VIEW' and playback_trial and playback_slots[row[2]]
        if #row == 7 and (reset_view or (row[1] == 'END' and (timed_trial or timed_map or timed_npc))) then
            local slot = slots[row[2]]
            if slot and slot.binding and counter(row[3]) == slot.serial and row[4] == epoch
                    and counter(row[5]) == slot.binding.index and row[7] == slot.binding.sector_macro
                    and #row[6] == 32 and row[6]:match('^[0-9a-f]+$') then
                if reset_view then
                    -- Keep generation revocations and sample watermarks intact.
                    -- Withdraw first, then let the next radar scan republish.
                    publish_view(slot, row[2], nil, now, true, true)
                    playback_trial:view(nil, slot.serial, row[2])
                elseif timed_npc then npc_shield:withdraw(row[6])
                elseif timed_map then observe_map_end(slot, row[6], now)
                else
                    if roster_deadline then renew_active_revision() end
                    if placement then placement:withdraw_arrival(slot.binding.index, row[6]) end
                    timed_trial:end_track(slot.binding, slot.serial, row[6], row[2])
                end
            end
            return
        end
        local version4 = row[1] == 'REMOTE4'
        if not version4 and row[1] ~= 'REMOTE' then return end
        local angle_fields = version4 and 3 or 0
        local received_at
        if #row == 17 + angle_fields and (timed_trial or timed_map or timed_npc) then
            -- Both clocks here belong to the receiving machine. Field 16 is
            -- the original capture clock on the remote pilot's machine.
            received_at = coordinate(row[17], 1e12)
            if not received_at or received_at < 0 or received_at > clock() then return end
        elseif #row ~= 16 + angle_fields then return end
        local attitude
        if version4 then
            local first = received_at and 18 or 17
            local yaw = coordinate(row[first], 2 * math.pi)
            local pitch = coordinate(row[first + 1], 2 * math.pi)
            local roll = coordinate(row[first + 2], 2 * math.pi)
            if not (yaw and pitch and roll) then return end
            attitude = {yaw = yaw, pitch = pitch, roll = roll}
        end
        local slot = slots[row[2]]
        local binding = slot and slot.binding
        if not binding or counter(row[3]) ~= slot.serial or row[4] ~= epoch
                or counter(row[5]) ~= binding.index or row[8] ~= binding.sector_macro
                or not valid_sample(row) then return end
        if not slot.reader:matches(epoch, binding.sector_macro, binding.index, binding.actor, binding.code) then return end
        local trail
        if encoded_trail then
            if not playback_slots[row[2]] or not received_at then return end
            trail = decode_trail(encoded_trail, row)
            if not trail then return end
        end
        if bundled then
            if not playback_slots[row[2]] or not playback_trial or not received_at then return end
            local roster, includes_target = {'ROSTER', epoch}, false
            for field in (bundled .. '|'):gmatch('([^|]*)|') do
                if #roster >= 3 + MAX_PILOTS then return end
                if #roster >= 3 and field == row[5] then includes_target = true end
                roster[#roster + 1] = field
            end
            -- A snapshot may seed membership, but only a standalone heartbeat
            -- may renew the same revision or restore it after expiry.
            if not includes_target or not observe_roster(roster,
                    prefix .. table.concat(roster, '|'), clock(), received_at) then return end
        end
        if timed_map and received_at and not slot.map_generation then
            for _, ended in ipairs(slot.map_early_ends or {}) do
                if row[6] == ended then
                    renew_map_view(slot, row[6], now)
                    return
                end
            end
            slot.map_generation, slot.map_early_ends = row[6], nil
        end
        -- Echo only after reading the live local hull again. Source rates may be absent.
        local receipt = {version4 and 'SEEN4' or 'SEEN', row[2], row[3], epoch, row[5], row[6], row[7], row[8],
                         binding.actor, binding.code, unpack(row, 9, 16)}
        if attitude then
            for index = #row - 2, #row do receipt[#receipt + 1] = row[index] end
        end
        if not version4 and slot.reader.read_health then
            local health = slot.reader:read_health()
            if health then
                receipt[1] = 'SEENHP'
                receipt[#receipt + 1] = health
            end
        end
        local confirmed = net:send(prefix .. table.concat(receipt, '|'))
        if timed_npc then
            if confirmed == true and receipt[1] == 'SEENHP' and received_at then
                npc_shield:pose(binding, row, received_at)
            else
                npc_shield:withdraw()
            end
        end
        if confirmed == true and pilot_roster and playback_slots[row[2]] then
            local previous_generation = slot.pilot_generation
            slot.pilot_generation = row[6]
            if roster_deadline and previous_generation and previous_generation ~= row[6] then
                renew_active_revision()
            end
        end
        if timed_map and received_at and row[6] == slot.map_generation and confirmed == true then
            map_display('sample', slot.serial, remote_sample(row, binding, attitude), received_at)
        end
        -- Contacts without an idle-captain proof can still be acknowledged.
        if binding.observation_only then return end
        if hold_trial and confirmed == true and row[2] == 'cockpit' and not version4 then
            hold_trial:sample(binding, slot.serial, remote_sample(row, binding), received_at)
        end
        if playback_trial and playback_slots[row[2]] and received_at and confirmed == true
                and not (placement and placement:holds(binding.index, binding.actor)) then
            local sample = remote_sample(row, binding, attitude, trail)
            if placement then
                playback_trial:sample(binding, slot.serial, sample, received_at, row[2], placement)
            else
                playback_trial:sample(binding, slot.serial, sample, received_at, row[2])
            end
        end
    end

    function api:tick(enabled, contact_running)
        if closed then return end
        local suspending = running and not enabled
        running = enabled
        knowledge_active = running and contact_running
        local now = clock()
        if not running or (roster_deadline and now >= roster_deadline) then clear_roster() end
        for _, name in ipairs(slot_names) do
            local slot = slots[name]
            local binding
            if running then
                binding = slot.reader:tick()
            end
            publish_view(slot, name, binding, now, running)
        end
        if contact then
            if running and contact_running then publish_contact(pilot_roster:current_contact_scope())
            else self:contact_gap() end
        end
        if playback_trial then
            for _, name in ipairs(slot_names) do
                if playback_slots[name] then
                    local binding = slots[name].binding
                    if binding and binding.observation_only then binding = nil end
                    if binding and placement and placement:holds(binding.index, binding.actor) then binding = nil end
                    playback_trial:view(binding, slots[name].serial, name)
                end
            end
        end
        -- Finish playback withdrawal while the old identity can still
        -- anchor a velocity stop. Then discard pending MD reads, including
        -- callbacks arriving before X4 itself reports a pause.
        if suspending then
            for _, name in ipairs(slot_names) do
                local reader = slots[name].reader
                if reader.suspend then reader:suspend() end
            end
        end
        for _ = 1, receive_budget do
            local packet = net:receive()
            if packet == nil then break end
            if running then observe(packet, now, contact_running) end
        end
        if placement then placement:tick(running and contact_running) end
        if map_marker then
            local slot = slots.map
            map_display('tick', current_map_binding(slot), slot.serial, clock())
        end
        if hold_trial then hold_trial:tick(running) end
        if npc_shield then npc_shield:tick(running) end
        if playback_trial and running then playback_trial:tick(now) end
    end

    function api:close()
        if closed then return end
        closed, running = true, false
        if knowledge then pcall(knowledge.close, knowledge) end
        clear_roster()
        self:contact_gap()
        map_display('close')
        if hold_trial then hold_trial:close() end
        if npc_shield then npc_shield:close() end
        if playback_trial then playback_trial:close() end
        for _, name in ipairs(slot_names) do slots[name].reader:close() end
    end
    return api
end

X4LAN_COMPANY_OBSERVER_STREAM = M
return M
