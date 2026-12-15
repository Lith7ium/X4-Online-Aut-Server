-- Private native stock damage and health requests from the owned provider.
local M = {}
local screen = 'X4AuthorityCompanyGunDamage'
local max_group, group_chunk, max_packet = 32, 8, 512
local max_npc_tail = 63
local shield_hit = 26
local max_health_reads = 4
local health_fields = {'Amount', 'BeforeShield', 'BeforeHull', 'AfterShield', 'AfterHull', 'MaxShield', 'MaxHull'}
local group_modes = {
    GUN_GROUP='Group', GUN_SHIELD_SALVO='ShieldSalvo',
    GUN_NPC_SHIELD_SALVO='NpcShieldSalvo', GUN_NPC_SHIELD_TAIL='NpcShieldTail',
}
local dispatch_modes = {
    ShieldSalvo=' mode=shield_salvo', NpcShieldSalvo=' mode=npc_shield_salvo',
    NpcShieldTail=' mode=npc_shield_tail', OppositeDirects=' mode=opposite_directs',
    OppositeBursts=' mode=opposite_bursts',
}
local npc_modes = {NpcShieldSalvo=true, NpcShieldTail=true}

local function split(row)
    local fields = {}
    for value in (row .. '|'):gmatch('(.-)|') do fields[#fields + 1] = value end
    return fields
end

local function token(value)
    return #value == 32 and value:match('^[0-9a-f]+$')
end

local function number(value, minimum, maximum)
    local parsed = tonumber(value)
    if parsed and parsed >= minimum and parsed <= maximum then return parsed end
end

local function index(value, maximum)
    local parsed = number(value, 1, maximum)
    if parsed and parsed % 1 == 0 and value == string.format('%.0f', parsed) then return parsed end
end

local function near(first, second)
    return type(first) == 'number' and type(second) == 'number'
        and math.abs(first - second) <= math.max(.000001, math.abs(first) * 1e-11)
end

-- MD numeric event parameters truncate floats. A string of bounded integer
-- chunks preserves the sample without relying on MD's display rounding.
local function decode_health(encoded)
    if encoded:sub(-1) ~= ',' then return end
    local chunks = {}
    for value in encoded:gmatch('([^,]*),') do
        if #value > 10 or not value:match('^%-?%d+$') then return end
        chunks[#chunks + 1] = tonumber(value)
    end
    if #chunks ~= #health_fields * 3 then return end
    local health = {}
    for i, field in ipairs(health_fields) do
        local block, whole, fraction = chunks[3*i-2], chunks[3*i-1], chunks[3*i]
        if block < 0 or block > 134217728 or math.abs(whole) > 67108864
                or math.abs(fraction) > 1048576 then return end
        local value = block * 67108864 + whole + fraction / 1048576
        if value < 0 or value > 9007199254740991 then return end
        health[field] = value
    end
    return health
end

local function ship_health(observed)
    local maximum = 9007199254740991
    return type(observed) == 'table' and observed.ok and observed.owner == 'player'
        and type(observed.shieldmax) == 'number' and type(observed.hullmax) == 'number'
        and type(observed.shield) == 'number' and type(observed.hull) == 'number'
        and number(observed.shieldmax, 0, maximum) and number(observed.hullmax, 0, maximum)
        and number(observed.shield, 0, observed.shieldmax)
        and number(observed.hull, 0, observed.hullmax) and observed.hull > 0
end

local function with_capture_time(prefix_length, row, captured_at)
    if captured_at then
        local suffix = string.format('|%.17g', captured_at)
        if prefix_length + #row + #suffix <= max_packet then return row .. suffix end
    end
    return row
end

-- Only installed with the provider's existing native readback timing. The
-- owner holds one previous update and the current one. Only impact events
-- produce log lines, after the measured body has returned when possible.
function M.new_bridge_timing(monotonic)
    local current, previous, previous_poll
    local update_number = 0
    local dispatch_serial, dispatch_update

    local function stamp()
        local ok, value = pcall(monotonic)
        if ok and type(value) == 'number' and value >= 0 and value < math.huge then return value end
    end

    local function fmt(value)
        return value and string.format('%.17g', value) or '-'
    end

    local function emit(message)
        if DebugError then pcall(DebugError, 'AUTH_COMPANY_GUN_OWNER_TIMING ' .. message) end
    end

    local function record_read(read, owner, last_owner)
        emit(string.format('serial=%d event=readback mono=%s owner_update=%s'
            .. ' owner_entry_mono=%s owner_exit_mono=%s previous_owner_exit_mono=%s'
            .. ' owner_updates_after_dispatch=%d',
            read.serial, fmt(read.at), fmt(owner and owner.number), fmt(owner and owner.entry),
            fmt(owner and owner.exit), fmt(last_owner and last_owner.exit),
            read.owner_updates_after_dispatch))
    end

    return {
        begin_update = function()
            update_number = update_number + 1
            current = {number=update_number, entry=stamp()}
        end,
        poll_start = function()
            if current then current.poll_entry = stamp() end
        end,
        poll_end = function()
            if current then current.poll_exit = stamp() end
        end,
        dispatch = function(_, serial, at)
            dispatch_serial, dispatch_update = serial, update_number
            if current then
                current.dispatch_serial, current.dispatch_at = serial, at
            else
                emit(string.format('serial=%d event=dispatch mono=%s owner_update=-', serial, fmt(at)))
            end
        end,
        readback = function(_, serial, at)
            if serial ~= dispatch_serial then return end
            local row = {serial=serial, at=at, owner_updates_after_dispatch=update_number - dispatch_update}
            if current then
                current.readback = row
            else
                record_read(row, nil, previous)
            end
        end,
        end_update = function()
            if not current then return end
            local row = current
            row.exit = stamp()
            current = nil
            if row.dispatch_serial then
                emit(string.format('serial=%d event=dispatch mono=%s owner_update=%d'
                    .. ' previous_owner_entry_mono=%s previous_owner_exit_mono=%s'
                    .. ' previous_poll_entry_mono=%s previous_poll_exit_mono=%s'
                    .. ' owner_entry_mono=%s poll_entry_mono=%s poll_exit_mono=%s owner_exit_mono=%s',
                    row.dispatch_serial, fmt(row.dispatch_at), row.number, fmt(previous and previous.entry),
                    fmt(previous and previous.exit), fmt(previous_poll and previous_poll.poll_entry),
                    fmt(previous_poll and previous_poll.poll_exit), fmt(row.entry), fmt(row.poll_entry),
                    fmt(row.poll_exit), fmt(row.exit)))
            end
            if row.readback then record_read(row.readback, row, previous) end
            previous = row
            if row.poll_entry then previous_poll = row end
        end,
    }
end

function M.new(lease, net, monotonic, paused, read_health, game_time, ordered_hits, capture_readback_time,
               paired_shield_salvos, npc_shield_salvos, trial_opposite_directs, bridge_timing, trial_opposite_bursts,
               shared_npc_salvos)
    local active, next_hello
    local npc_anchors = {}
    local function clear_npc_anchors()
        if next(npc_anchors) then npc_anchors = {} end
    end

    -- At most one verified partner can coexist with the current source.
    -- Never infer a partner from the target's last attacker alone.
    local function npc_partner(source, epoch, index)
        if shared_npc_salvos ~= true then return nil end
        local partner
        for other, anchor in pairs(npc_anchors) do
            if other ~= source then
                if partner or anchor.epoch ~= epoch or anchor.index ~= index then return nil end
                partner = anchor
            end
        end
        return partner
    end
    local reading, last_health_serial = {}, {}
    local last_serial = 0
    local update_number, update_at, previous_update_at = 0, nil, nil

    local function capture_time(force)
        if capture_readback_time == true or force == true then
            local ok, now = pcall(monotonic)
            if ok and type(now) == 'number' and now >= 0 and now < math.huge then return now end
        end
    end

    local function log_dispatch_time(serial, count, mode)
        if capture_readback_time == true then
            active.dispatch_update_number = update_number
            active.dispatch_update_at = update_at
            active.previous_dispatch_update_at = previous_update_at
        end
        local now = (DebugError or bridge_timing) and capture_time(npc_modes[mode])
        if bridge_timing then bridge_timing:dispatch(serial, now) end
        if DebugError and now then
            pcall(DebugError, string.format('AUTH_COMPANY_GUN_DISPATCH_TIME serial=%d count=%d mono=%.17g%s',
                serial, count, now, dispatch_modes[mode] or ''))
        end
    end

    local function log_update_timing(attempt, serial, readback_at, readback_update_number)
        if bridge_timing then bridge_timing:readback(serial, readback_at) end
        if DebugError and attempt.dispatch_update_number and readback_at then
            local previous = attempt.previous_dispatch_update_at
            pcall(DebugError, string.format(
                'AUTH_COMPANY_GUN_UPDATE_TIMING serial=%d previous_update_mono=%s dispatch_update_mono=%.17g'
                .. ' last_readback_mono=%.17g updates_after_dispatch=%d',
                serial, previous and string.format('%.17g', previous) or '-', attempt.dispatch_update_at,
                readback_at, readback_update_number - attempt.dispatch_update_number))
        end
    end

    local function final_readback(target)
        local captured_at = capture_time()
        local readback_update_number = update_number
        local ok, observed = pcall(read_health, target)
        return ok, observed, captured_at, readback_update_number
    end

    local function finish_impact(reply, reason)
        local attempt = active
        active = nil
        if reply == 'refused' and attempt.group and npc_modes[attempt.mode] then
            npc_anchors[attempt.args.source] = nil
        else
            clear_npc_anchors()
        end
        if attempt.group then
            net:send('GUN_GROUP_RESULT|' .. attempt.identity .. '|' .. reply)
            return
        end
        if reason and DebugError then
            local hp, readback = attempt.health, attempt.readback or {}
            local native_numbers = {}
            for _, field in ipairs(health_fields) do
                native_numbers[#native_numbers + 1] = field .. '=' .. tostring(hp[field])
            end
            local result = attempt.result
            local md_age = result and tonumber(result[11]:match('^[^,]+,([^,]+)')) or nil
            local read_age = attempt.read_age
            DebugError(string.format('[X4LAN] AUTH_COMPANY_GUN_DAMAGE_UNKNOWN serial=%d reason=%s '
                .. 'md=%s fixed_point=%s lua_shield=%s lua_hull=%s lua_max_shield=%s lua_max_hull=%s '
                .. 'lua_age=%s elapsed_game_age=%s',
                attempt.serial, reason, result and result[11] or '-', table.concat(native_numbers, ','),
                tostring(readback.shield), tostring(readback.hull), tostring(readback.shieldmax),
                tostring(readback.hullmax), tostring(read_age),
                tostring(read_age and md_age and (read_age - md_age) or nil)))
        end
        net:send('GUN_RESULT|' .. attempt.identity .. '|' .. reply)
    end

    assert(RegisterEvent(screen .. '.Result', function(_, row)
        if not active or active.group or type(row) ~= 'string' or #row > 512 then return end
        if row:sub(1, #active.identity + 1) ~= active.identity .. '|' then return end
        local fields = split(row)
        if #fields ~= 12 or paused() or monotonic() >= active.deadline then
            finish_impact('unknown', 'invalid_native_result_or_deadline')
            return
        end
        local attempt = active
        attempt.result = fields
        local status, source, target, killed, witness, encoded = fields[7], fields[8], fields[9],
            fields[10], fields[11], fields[12]
        if status == 'refused' and witness == '-' and encoded == '-' then
            finish_impact('refused')
            return
        end
        if status ~= 'applied' or witness == '-' then
            finish_impact('unknown', 'md_did_not_confirm')
            return
        end
        attempt.read_age = game_time and game_time()
        local ok, observed, captured_at, readback_update_number = final_readback(target)
        if not ok or type(observed) ~= 'table' or not observed.ok then
            finish_impact('unknown', 'lua_readback_missing')
            return
        end
        attempt.readback = observed
        local hp = decode_health(encoded)
        if not hp then
            finish_impact('unknown', 'invalid_fixed_point_health')
            return
        end
        attempt.health = hp
        if not near(hp.Amount, attempt.amount) then
            finish_impact('unknown', 'amount_mismatch')
            return
        end
        local is_killed = killed == '1' or killed == 'true'
        local immediate_match = near(hp.AfterShield, observed.shield) and near(hp.AfterHull, observed.hull)
            and near(hp.MaxShield, observed.shieldmax) and near(hp.MaxHull, observed.hullmax)
        local wreck_match = is_killed and hp.BeforeHull > 0 and hp.MaxHull > 0
            and hp.AfterShield == 0 and hp.AfterHull == 0
            and observed.shield == 0 and observed.hull == 0
            and observed.shieldmax == 0 and observed.hullmax == 0
        if not (immediate_match or wreck_match) then
            finish_impact('unknown', 'health_readback_mismatch')
            return
        end
        -- The first number binds the wire receipt to the exact input. The
        -- in-game amount has been checked at the fixed-point resolution.
        local numbers = {string.format('%.17g', attempt.amount)}
        for field = 2, #health_fields do
            numbers[#numbers + 1] = string.format('%.17g', hp[health_fields[field]])
        end
        for _, field in ipairs({'shield', 'hull', 'shieldmax', 'hullmax'}) do
            numbers[#numbers + 1] = string.format('%.17g', observed[field])
        end
        local reply = table.concat({'applied', source, target, killed, table.concat(numbers, '|')}, '|')
        local living_capture = not is_killed and observed.hull > 0 and captured_at
        finish_impact(with_capture_time(#'GUN_RESULT|' + #attempt.identity + 1, reply, living_capture))
        log_update_timing(attempt, attempt.serial, captured_at, readback_update_number)
    end) ~= false)

    if ordered_hits == true then
        local function group_result(mode, row)
            local group = active
            if not group or not group.group or group.mode ~= mode
                    or not group.dispatched or type(row) ~= 'string'
                    or #row > 512 or row:sub(1, #group.identity + 1) ~= group.identity .. '|' then return end
            local callback_at = monotonic()
            if paused() or callback_at >= group.deadline then
                finish_impact('unknown')
                return
            end
            local fields = split(row)
            local status = fields[6]
            if #fields == 12 and status == 'row' then
                local position = #group.rows + 1
                local expected = group.impacts[position]
                local hp = decode_health(fields[12])
                if not expected or index(fields[7], group.args.count) ~= position
                        or index(fields[8], 200000) ~= expected.target or not number(fields[9], 0, math.huge)
                        or not fields[10]:match('^0[xX][0-9a-fA-F]+$')
                        or not fields[11]:match('^0[xX][0-9a-fA-F]+$')
                        or not hp or not near(hp.Amount, expected.amount) or hp.AfterHull <= 0 then
                    finish_impact('unknown')
                    return
                end
                if mode == 'OppositeDirects' then
                    local previous = group.rows[position - 1]
                    local split_at = group.args.first_count or 1
                    local remaining = (position <= split_at and split_at or group.args.count) - position
                    local swapped = position == split_at + 1
                    if hp.BeforeShield < shield_hit or not near(hp.BeforeShield - hp.AfterShield, shield_hit)
                            or hp.BeforeHull ~= hp.AfterHull
                            or (group.args.first_count and (hp.Amount ~= shield_hit or tonumber(fields[9]) == math.huge
                                or hp.BeforeShield <= (remaining + 1) * shield_hit
                                or hp.AfterShield <= remaining * shield_hit or hp.BeforeShield > hp.MaxShield
                                or hp.BeforeHull > hp.MaxHull or fields[10] == fields[11]))
                            or (previous and (fields[9] ~= previous.fields[9]
                                or fields[10] ~= previous.fields[swapped and 11 or 10]
                                or fields[11] ~= previous.fields[swapped and 10 or 11]
                                or (not swapped and (hp.BeforeShield ~= previous.hp.AfterShield
                                    or hp.BeforeHull ~= previous.hp.AfterHull
                                    or hp.MaxShield ~= previous.hp.MaxShield or hp.MaxHull ~= previous.hp.MaxHull)))) then
                        finish_impact('unknown')
                        return
                    end
                elseif mode ~= 'Group' then
                    local remaining = #group.impacts - position
                    local previous = group.rows[position - 1]
                    if (mode == 'NpcShieldTail'
                            and (fields[10] ~= group.args.anchor_source or fields[11] ~= group.args.anchor_target))
                            or hp.BeforeShield < shield_hit * (remaining + 1) or hp.AfterShield < shield_hit * remaining
                            or not near(hp.BeforeShield - hp.AfterShield, shield_hit)
                            or hp.BeforeHull ~= hp.AfterHull
                            or (previous and (fields[9] ~= previous.fields[9] or fields[10] ~= previous.fields[10]
                                or fields[11] ~= previous.fields[11]
                                or not near(hp.BeforeShield, previous.hp.AfterShield)
                                or not near(hp.BeforeHull, previous.hp.AfterHull))) then
                        finish_impact('unknown')
                        return
                    end
                end
                group.rows[position] = {fields=fields, hp=hp, target=fields[11], amount=expected.amount}
                if mode == 'NpcShieldTail' and position == 1 then group.first_row_at = callback_at end
                return
            end
            if #fields == 6 and status == 'refused' and #group.rows == 0 then
                finish_impact('refused')
                return
            end
            if #fields ~= 6 or status ~= 'complete' or #group.rows ~= #group.impacts then
                finish_impact('unknown')
                return
            end

            -- A later hit may change a target again. Read its stock health
            -- once, after every MD write, and compare with its final MD row.
            local observed_by_target, capture_times = {}, {}
            local last_readback_at, last_readback_update_number
            for i = #group.rows, 1, -1 do
                local result = group.rows[i]
                if not observed_by_target[result.target] then
                    local ok, observed, captured_at, readback_update_number = final_readback(result.target)
                    last_readback_at, last_readback_update_number = captured_at, readback_update_number
                    local hp = result.hp
                    if not ok or type(observed) ~= 'table' or not observed.ok
                            or (mode == 'OppositeDirects' and not ship_health(observed))
                            or (group.args.first_count and observed.shield <= 0)
                            or (npc_modes[mode] and (type(observed.owner) ~= 'string'
                                or observed.owner == '' or observed.owner == 'player'))
                            or not (near(hp.AfterShield, observed.shield) and near(hp.AfterHull, observed.hull)
                            and near(hp.MaxShield, observed.shieldmax) and near(hp.MaxHull, observed.hullmax)) then
                        finish_impact('unknown')
                        return
                    end
                    observed_by_target[result.target] = observed
                    capture_times[result.target] = captured_at
                end
            end
            local prefix = 'GUN_GROUP_RESULT|' .. group.identity .. '|'
            local function send_group_packet(packet)
                return not paused() and monotonic() < group.deadline and net:send(packet) == true
            end
            local packet = prefix
            for i, result in ipairs(group.rows) do
                local fields, observed = result.fields, observed_by_target[result.target]
                local wire = {'row', i, fields[8], fields[9], 'applied', fields[10], fields[11], '0',
                              string.format('%.17g', result.amount)}
                for j = 2, #health_fields do
                    wire[#wire + 1] = string.format('%.17g', result.hp[health_fields[j]])
                end
                for _, key in ipairs({'shield', 'hull', 'shieldmax', 'hullmax'}) do
                    wire[#wire + 1] = string.format('%.17g', observed[key])
                end
                local captured_at = observed.hull > 0 and capture_times[result.target]
                local wire_row = with_capture_time(#prefix, table.concat(wire, '|'), captured_at)
                if #prefix + #wire_row > max_packet then
                    finish_impact('unknown')
                    return
                end
                if packet == prefix then
                    packet = prefix .. wire_row
                elseif #packet + 1 + #wire_row <= max_packet then
                    packet = packet .. '\n' .. wire_row
                else
                    if not send_group_packet(packet) then
                        finish_impact('unknown')
                        return
                    end
                    packet = prefix .. wire_row
                end
            end
            if not send_group_packet(packet) or not send_group_packet(prefix .. 'complete') then
                finish_impact('unknown')
                return
            end
            if mode == 'NpcShieldTail' and DebugError and group.dispatch_at and group.first_row_at then
                local enqueued_at = capture_time(true)
                if enqueued_at then
                    pcall(DebugError, string.format(
                        'AUTH_COMPANY_GUN_TAIL_TIMING serial=%d count=%d first_row_s=%.9f terminal_callback_s=%.9f receipt_queued_s=%.9f',
                        group.args.serial, #group.rows, group.first_row_at - group.dispatch_at,
                        callback_at - group.dispatch_at, enqueued_at - group.dispatch_at))
                end
            end
            if mode == 'NpcShieldSalvo' and #group.rows == 1 then
                -- The live anchor never belongs to a saved cue or a health read.
                -- The stock last-attacker getter cannot report an overwritten attacker.
                local direct = group.rows[1]
                npc_anchors[group.args.source] = {
                    binding=group.binding, epoch=group.args.epoch, index=group.impacts[1].target,
                    source=direct.fields[10], target=direct.fields[11], hull=direct.hp.AfterHull,
                }
            end
            active = nil
            log_update_timing(group, group.args.serial, last_readback_at, last_readback_update_number)
        end
        assert(RegisterEvent(screen .. '.GroupResult', function(_, row)
            group_result('Group', row)
        end) ~= false)
        if trial_opposite_directs == true then
            assert(RegisterEvent(screen .. '.OppositeDirectsResult', function(_, row)
                group_result('OppositeDirects', row)
            end) ~= false)
        end
        if paired_shield_salvos == true then
            assert(RegisterEvent(screen .. '.ShieldSalvoResult', function(_, row)
                group_result('ShieldSalvo', row)
            end) ~= false)
        end
        if npc_shield_salvos == true then
            assert(RegisterEvent(screen .. '.NpcShieldSalvoResult', function(_, row)
                group_result('NpcShieldSalvo', row)
            end) ~= false)
            assert(RegisterEvent(screen .. '.NpcShieldTailResult', function(_, row)
                group_result('NpcShieldTail', row)
            end) ~= false)
        end
    end

    assert(RegisterEvent(screen .. '.HealthResult', function(_, row)
        if active or type(row) ~= 'string' or #row > 512 then return end
        local fields = split(row)
        if #fields ~= 7 then return end
        local identity = table.concat(fields, '|', 1, 5)
        local slot, attempt
        for index, pending in pairs(reading) do
            if pending.identity == identity then
                slot, attempt = index, pending
                break
            end
        end
        if not attempt then return end
        reading[slot] = nil
        local reply = 'refused'
        if fields[6] == 'registered' and fields[7]:match('^0[xX][0-9a-fA-F]+$')
                and not paused() and monotonic() < attempt.deadline then
            local ok, observed = pcall(read_health, fields[7])
            if ok and ship_health(observed) and monotonic() < attempt.deadline then
                reply = string.format('observed|%s|%.17g|%.17g|%.17g|%.17g', fields[7],
                                      observed.shield, observed.shieldmax, observed.hull, observed.hullmax)
            end
        end
        net:send('GUN_HEALTH_RESULT|' .. attempt.identity .. '|' .. reply)
    end) ~= false)

    local function group_chunk_arrived(fields, now)
        if #fields < 10 or fields[2] ~= lease then return end
        local mode = group_modes[fields[1]]
        local shield_salvo = mode ~= 'Group'
        local serial = index(fields[3], 2147483647)
        local source = index(fields[6], 200000)
        local limit = mode == 'NpcShieldTail' and max_npc_tail or max_group
        local offset, count = index(fields[7], limit), index(fields[8], limit)
        local deadline = number(fields[9], now, now + 30)
        if not (serial and source and token(fields[4]) and token(fields[5]) and offset and count
                and deadline and deadline > now and offset <= count and (mode ~= 'ShieldSalvo' or count >= 2)
                and #fields == 9 + math.min(group_chunk, count - offset + 1)) then return end
        local identity = table.concat(fields, '|', 2, 6)
        if active then
            if not active.group or active.dispatched or identity ~= active.identity
                    or mode ~= active.mode
                    or deadline ~= active.deadline or count ~= active.args.count
                    or offset ~= #active.impacts + 1 then return end
        elseif offset ~= 1 or serial <= last_serial then return end

        local chunk = {}
        local salvo_target = shield_salvo and active and active.impacts[1].target
        for i = 10, #fields do
            local target_text, amount_text = fields[i]:match('^([^,]+),([^,]+)$')
            local target = target_text and index(target_text, 200000)
            local amount = amount_text and number(amount_text, 0, 9007199254740991)
            if not target or target == source or not amount or amount == 0 then return end
            if shield_salvo then
                if amount ~= shield_hit or (salvo_target and target ~= salvo_target) then return end
                salvo_target = target
            end
            chunk[#chunk + 1] = {target=target, amount=amount}
        end
        if not active then
            last_serial, reading = serial, {}
            local binding = table.concat(fields, '|', 4, 6)
            local args = {lease=lease, serial=serial, generation=fields[4], epoch=fields[5],
                          source=source, count=count}
            if mode == 'NpcShieldTail' then
                local npc_anchor = npc_anchors[source]
                if not npc_anchor or npc_anchor.binding ~= binding or npc_anchor.index ~= salvo_target then
                    npc_anchors[source] = nil
                    net:send('GUN_GROUP_RESULT|' .. identity .. '|refused')
                    return true
                end
                args.anchor_source, args.anchor_target = npc_anchor.source, npc_anchor.target
                local partner = npc_partner(source, args.epoch, salvo_target)
                if partner and partner.target == npc_anchor.target and partner.source ~= npc_anchor.source then
                    args.partner_source = partner.source
                end
                args.anchor_block = math.floor(npc_anchor.hull / 67108864)
                local remainder = npc_anchor.hull - args.anchor_block * 67108864
                args.anchor_whole = math.floor(remainder)
                args.anchor_fraction = math.floor((remainder - args.anchor_whole) * 1048576)
            elseif mode == 'NpcShieldSalvo' and npc_partner(source, args.epoch, salvo_target) then
                npc_anchors[source] = nil
            else
                clear_npc_anchors()
            end
            active = {group=true, mode=mode, binding=binding, identity=identity, deadline=deadline,
                      rows={}, impacts={}, args=args}
        end
        for _, impact in ipairs(chunk) do
            local position = #active.impacts + 1
            active.impacts[position] = impact
            active.args['target' .. position] = impact.target
            active.args['amount' .. position] = impact.amount
        end
        if #active.impacts == count then
            active.dispatched = true
            log_dispatch_time(serial, count, mode)
            if mode == 'NpcShieldTail' then active.dispatch_at = capture_time(true) end
            pcall(AddUITriggeredEvent, screen, mode, active.args)
            return true
        end
    end

    local function dispatch(packet, now)
        if type(packet) ~= 'string' or #packet > 512 then return end
        local fields = split(packet)
        if ordered_hits == true and (fields[1] == 'GUN_GROUP'
                or (paired_shield_salvos == true and fields[1] == 'GUN_SHIELD_SALVO')
                or (npc_shield_salvos == true and npc_modes[group_modes[fields[1]]])) then
            return group_chunk_arrived(fields, now)
        end
        if active then return end
        local bursts = fields[1] == 'GUN_OPPOSITE_BURSTS' and #fields == 11
            and trial_opposite_bursts == true and paired_shield_salvos == true
        if trial_opposite_directs == true and ordered_hits == true and fields[2] == lease
                and (bursts or (#fields == 9 and fields[1] == 'GUN_OPPOSITE_DIRECTS')) then
            local serial = index(fields[3], 2147483647)
            local source, peer = index(fields[6], 200000), index(fields[8], 200000)
            local deadline = number(fields[9], now, now + 30)
            local first, second = 1, 1
            if bursts then
                first, second = index(fields[10], max_group), index(fields[11], max_group)
                if not first or not second or fields[4] == fields[7] then return end
            end
            if not (serial and serial > last_serial and source and peer and source ~= peer
                    and deadline and deadline > now and token(fields[4]) and token(fields[5])
                    and token(fields[7])) then return end
            last_serial, reading = serial, {}
            clear_npc_anchors()
            local args = {lease=lease, serial=serial, generation=fields[4], epoch=fields[5],
                          source=source, peer=peer, peer_generation=fields[7], count=first + second}
            if bursts then args.first_count, args.second_count = first, second end
            local impacts = {}
            for i = 1, args.count do
                impacts[i] = {target=i <= first and peer or source, amount=shield_hit}
            end
            active = {group=true, mode='OppositeDirects', identity=table.concat(fields, '|', 2, 6),
                      deadline=deadline, rows={}, impacts=impacts, args=args, dispatched=true}
            log_dispatch_time(serial, args.count, bursts and 'OppositeBursts' or active.mode)
            pcall(AddUITriggeredEvent, screen, active.mode, args)
            return true
        end
        if (#fields == 7 or #fields == 8) and fields[1] == 'GUN_HEALTH' and fields[2] == lease then
            local serial = index(fields[3], 2147483647)
            local source = index(fields[6], 200000)
            local deadline = number(fields[7], now, now + 2)
            local slot = index(fields[8] or '1', max_health_reads)
            if not serial or not slot or serial <= (last_health_serial[slot] or 0)
                    or not token(fields[4]) or not token(fields[5])
                    or not source or not deadline or deadline == now then return end
            last_health_serial[slot] = serial
            return {identity=table.concat(fields, '|', 2, 6), deadline=deadline, slot=slot,
                args={lease=lease, serial=serial, generation=fields[4], epoch=fields[5], source=source}}
        end
        if #fields ~= 9 or fields[1] ~= 'GUN_IMPACT' or fields[2] ~= lease then return end
        local serial = index(fields[3], 2147483647)
        local source, target = index(fields[6], 200000), index(fields[7], 200000)
        local amount = number(fields[8], 0, 9007199254740991)
        local deadline = number(fields[9], now, now + 30)
        if not serial or serial <= last_serial or not token(fields[4]) or not token(fields[5])
                or not source or not target or target == source
                or not amount or amount == 0 or not deadline or deadline == now then return end
        last_serial = serial
        reading = {}
        clear_npc_anchors()
        active = {identity=table.concat(fields, '|', 2, 7), deadline=deadline, amount=amount, serial=serial, health={}}
        -- Record the attempt before calling the engine. Never reissue on failure.
        log_dispatch_time(serial, 1)
        pcall(AddUITriggeredEvent, screen, 'Impact', {lease=lease, serial=serial,
            generation=fields[4], epoch=fields[5], source=source, target=target, amount=amount})
        return true
    end

    return function()
        local now = monotonic()
        if not now or not (now >= 0 and now < math.huge) then return end
        if capture_readback_time == true then
            -- Count adapter entries with a valid clock, including updates that skip polling.
            update_number = update_number + 1
            previous_update_at, update_at = update_at, now
        end
        if not next_hello or now >= next_hello then
            net:send('GUN_HELLO|' .. lease)
            next_hello = now + 1
        end
        if active and now >= active.deadline then finish_impact('unknown', 'native_observations_timed_out') end
        for slot, attempt in pairs(reading) do
            if now >= attempt.deadline then reading[slot] = nil end
        end
        if paused() then
            clear_npc_anchors()
            return
        end
        if active and (not active.group or active.dispatched) then return end
        local next_reads = {}
        for _ = 1, 8 do
            if not net:pending() then break end
            local command = dispatch(net:receive(), now)
            if command == true then return end  -- A queued impact takes precedence over a read in this tick.
            if command then next_reads[command.slot] = command end
        end
        if active then return end
        for slot = 1, max_health_reads do
            local read = next_reads[slot]
            if read and not paused() and monotonic() < read.deadline then
                reading[slot] = read
                pcall(AddUITriggeredEvent, screen, 'Health', read.args)
            end
        end
    end
end

X4LAN_AUTHORITY_COMPANY_GUN_DAMAGE = M
