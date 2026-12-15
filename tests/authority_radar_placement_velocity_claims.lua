local root = ROOT or '.'
local playback = dofile(root .. '/src/authority/lua/company_hull_playback_x4.lua')
local placement = dofile(root .. '/src/authority/lua/company_radar_placement.lua')

local epoch, generation, lease = ('a'):rep(32), ('b'):rep(32), ('c'):rep(32)

local function fixture()
    local claims, commands = {}, {}
    local now, settling, report, stopping = 1, nil, nil, false
    local function present() return true end
    local adapter = playback.new({
        enabled = true, pinned = {epoch = epoch, issued_count = 8}, own_index = 1,
        observer = {matches = present}, guard = present, exclusive_claims = claims,
        velocity = {
            stop = function() stopping = true; return true end,
            has_pending_stop = function() return stopping end,
            on_pending_stops_settled = function(_, settled) settling = settled end,
        },
    }, {
        cockpit = function() return {actor = 17, sector = 32} end,
        target = function(actor) return {actor = tonumber(actor), sector = 32, sector_macro = 'sector_a', code = 'ABC-123'} end,
    })
    local reply
    local consumer = placement.new({
        epoch = epoch, lease = lease, own_index = 1, count = 8,
        clock = function() return now end,
        scope = function() return {own_actor = 17, own_index = 1, sector_macro = 'sector_a',
            revision = 2, requested_at = now, radar_range_m = 1000} end,
        available = present, roster = present, visible = function() return false end,
        playback_released = function(index, actor) return playback.radar_placement_released(claims, index, actor) end,
        parse_actor = tonumber,
        register = function(callback) reply = callback; return true end,
        issue = function(control, args) commands[#commands + 1] = {control, args.request_id}; return true end,
        report = function(status) report = status end,
    })
    return {
        claims = claims, consumer = consumer, commands = commands,
        bind = function(index, actor)
            return assert(adapter:bind({slot = 'cockpit', epoch = epoch, index = index, actor = actor or '0x000028',
                generation = generation, sector_macro = 'sector_a', code = 'ABC-123'}))
        end,
        settle = function(confirmed) stopping = false; assert(settling)(confirmed, 'unconfirmed_stop') end,
        advance = function(interval) now = now + interval end,
        report = function() return report end,
        offer = function() return {'RADAR_CONTACT', epoch, '2', 'ABC-123', generation, 'sector_a',
            '4', '23', '120', '0', '0', '2', tostring(now + .4), '1'} end,
        reply = function(control, status, age, x)
            local fields = {commands[#commands][2], control, status, generation, 4}
            if age then
                for _, value in ipairs({epoch, 1, '0x11', '0x20', 'sector_a', 0, 0, 0, 1000,
                        2, '0x28', 'ABC-123', '0x20', 'sector_a', x, 0, 0, age}) do
                    fields[#fields + 1] = value
                end
            end
            reply(nil, table.concat(fields, '|'))
        end,
    }
end

local closed = fixture()
local session = closed.bind(2)
assert(not closed.consumer:offer(closed.offer()), 'active motion ownership must not reserve the MD visit')
assert(session:close())
closed.advance(.1)
assert(not closed.consumer:offer(closed.offer()), 'pending STOP must not reserve the MD visit')
assert(#closed.commands == 0)
closed.settle(true)
closed.advance(.1)
assert(closed.consumer:offer(closed.offer()), 'confirmed release must allow a fresh offer for the same visit')
assert(closed.consumer:holds(2) and not closed.consumer:holds(3), 'combined mode must fence playback before Read')
closed.consumer:tick(true)
closed.reply('Read', 'CANDIDATE', 90, 1200)
closed.consumer:tick(true)
assert(#closed.commands == 2 and closed.commands[2][1] == 'Dispatch')
closed.reply('Dispatch', 'DISPATCHED')
closed.advance(.75)
closed.consumer:tick(true)
closed.reply('Verify', 'VERIFIED', 91, 120)
assert(closed.report() == 'verified' and not closed.consumer:holds(2))
assert(not closed.consumer:holds(3, '0x0028'))
assert(not closed.consumer:offer(closed.offer()), 'verified warp must hold duplicate visits')

local read_only = fixture()
assert(read_only.consumer:offer(read_only.offer()))
read_only.consumer:tick(true)
read_only.reply('Read', 'CANDIDATE', 90, 1200)
assert(read_only.consumer:holds(3, '0X0028'))
read_only.consumer:gap()
assert(not read_only.consumer:holds(2, '0x28') and not read_only.consumer:holds(3, '0X0028'))

for _, interruption in ipairs({'clock_timeout', 'lost_contact', 'wrong_position'}) do
    local trial = fixture()
    assert(trial.consumer:offer(trial.offer()))
    trial.consumer:tick(true)
    trial.reply('Read', 'CANDIDATE', 90, 1200)
    trial.consumer:tick(true)
    assert(trial.commands[2][1] == 'Dispatch')
    if interruption == 'lost_contact' then
        trial.consumer:gap()
    elseif interruption == 'clock_timeout' then
        trial.advance(2.1)
        trial.consumer:tick(true)
    else
        trial.reply('Dispatch', 'DISPATCHED')
        trial.advance(.75)
        trial.consumer:tick(true)
        trial.reply('Verify', 'VERIFIED', 91, 180)
    end
    assert(trial.report() == 'uncertain')
    assert(trial.consumer:holds(2, '0x28'), 'unconfirmed placement must keep velocity off its target')
    assert(trial.consumer:holds(3, '0X0028'), 'another slot must not move the same unresolved actor')
    assert(not trial.consumer:holds(3, '0x29'), 'an unrelated pilot must keep playing')
end

local uncertain = fixture()
assert(uncertain.bind(2):close())
uncertain.settle(false)
assert(not uncertain.consumer:offer(uncertain.offer()), 'uncertain STOP must fence later offers by registry identity')
assert(not playback.radar_placement_released(uncertain.claims, 3, '0x28'), 'uncertain actor remains fenced across aliases')
assert(#uncertain.commands == 0)

local resolved = fixture()
resolved.bind(3)
assert(resolved.consumer:offer(resolved.offer()), 'different index may be considered until native identity is known')
resolved.consumer:tick(true)
resolved.reply('Read', 'CANDIDATE', 90, 1200)
resolved.consumer:tick(true)
assert(#resolved.commands == 1 and resolved.commands[1][1] == 'Read', 'dispatch must check the resolved native actor')
assert(not resolved.consumer:holds(2) and not resolved.report())

for _, state in ipairs({'active', 'pending', 'uncertain'}) do
    local independent = fixture()
    local other = independent.bind(3, '0x29')
    if state ~= 'active' then assert(other:close()) end
    if state == 'uncertain' then independent.settle(false) end
    assert(not playback.radar_placement_released(independent.claims, 3, '0x29'))
    assert(independent.consumer:offer(independent.offer()), state .. ' claim for another ship must not block Read')
    assert(independent.consumer:holds(2) and not independent.consumer:holds(3))
    independent.consumer:tick(true)
    independent.reply('Read', 'CANDIDATE', 90, 1200)
    independent.consumer:tick(true)
    assert(#independent.commands == 2 and independent.commands[2][1] == 'Dispatch',
        state .. ' claim for another ship must not block Dispatch')
end
