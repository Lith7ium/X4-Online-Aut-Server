-- Only emit sanitized records for exact, unmodified primary-gun contacts.
local cfg = X4LAN_CONFIG and X4LAN_CONFIG.authority_company_gun
local ffi = require('ffi')
local C = ffi.C
for _, definition in ipairs({
    'typedef uint64_t UniverseID;',
    [[typedef struct {
        const char* Name; const char* RawName; const char* Ware; uint32_t Quality; const char* PropertyType;
        float DamageFactor; float CoolingFactor; float ReloadFactor; float SpeedFactor; float LifeTimeFactor;
        float MiningFactor; float StickTimeFactor; float ChargeTimeFactor; float BeamLengthFactor;
        uint32_t AddedAmount; float RotationSpeedFactor; float SurfaceElementFactor;
    } UIWeaponMod;]],
    'bool IsGamePaused(void);',
    'UniverseID GetPlayerControlledShipID(void);',
    'UniverseID GetPlayerOccupiedShipID(void);',
    'size_t GetNumUpgradeSlots(UniverseID componentid, const char* macroname, const char* upgradetypename);',
    'UniverseID GetUpgradeSlotCurrentComponent(UniverseID componentid, const char* upgradetypename, size_t slot);',
    'bool GetInstalledWeaponMod(UniverseID weaponid, UIWeaponMod* weaponmod);',
    'const char* GetWeaponLaunchedMacro(UniverseID weaponid);',
}) do pcall(ffi.cdef, definition) end

local M = {}
local actor, admitted_actor, armed, request, sequence, disabled = nil, nil, false, 0, 0, false
local screen = 'X4AuthorityCompanyGunSource'
local legacy_bolt = 'weapon_gen_s_gatling_01_mk2_macro'
local stock_weapons = {
    [legacy_bolt] = {bullet='bullet_gen_s_gatling_01_mk2_macro', damage=26},
    weapon_gen_s_laser_01_mk1_macro = {bullet='bullet_gen_s_laser_01_mk1_macro', damage=36},
}
local other_channels = {
    'shieldonlydpshot', 'hullonlydpshot', 'hullnoshielddpshot',
    'hullshieldareadpshot', 'shieldonlyareadpshot', 'hullonlyareadpshot', 'hullnoshieldareadpshot',
}

-- Only shield burst trials use this bounded observation. Every new native window
-- starts with a direct stock contact and reserves each witnessed shot once.
local burst_enabled = cfg and cfg.shield_burst == true
local session_nonce
local burst, pending_anchor, pilot_lease
local settled_npc
local shots, shot_ids = {}, {}
local BOLT_PROJECTILE = stock_weapons[legacy_bolt].bullet
-- Current stock Bolt Repeater Mk2 has a 1.3-second projectile lifetime.
local MAX_SHOT_AGE, MIN_CLOSE_AGE, MAX_CLOSE_AGE = 1300, 699, 851
local MAX_PROJECTILES, MAX_DEBITS, HEALTH_EPSILON = 256, 64, .001
-- The native close uses game time. This watchdog handles a missing callback.
local END_WATCHDOG_SECONDS = 3
local last_fire, latest_window = -1, 0
local NPC_AIM_GAP_MS = 400
local last_aim_fire, aim_serial = nil, 0
local FIRE_REPORT_INTERVAL, MAX_FIRE_REPORT = 2, 65535
local fire_report_count, next_fire_report = 0, 0
local native_declines = {
    direct_overlap=true, competing_attack=true, target_changed=true,
    shield_invalid=true, hull_damage=true, collision=true, timer_late=true,
}

local function clear_shots()
    shots, shot_ids = {}, {}
    last_fire = -1
end

local function decline_burst(reason)
    if burst and not burst.failure then burst.failure = reason end
    clear_shots()
end

local function finish_burst(reason, inferred)
    local closed = burst
    burst, pending_anchor = nil, nil
    clear_shots()
    settled_npc = nil
    if closed and cfg and cfg.pve_target_index == closed.target
            and (reason == 'validated' or (reason == 'no_extra_debits' and closed.debits == 1)) then
        settled_npc = {index=closed.target, actor=closed.target_actor, last=sequence, window=closed.window}
    end
    if closed then
        local count = inferred or 0
        DebugError(string.format('[X4LAN] AUTH_PVP_SHIELD_WINDOW %s|%s|%d|%d',
            count > 0 and 'closed' or 'declined', reason, closed.observed, count))
    end
end

local function lease_for(index)
    if type(pilot_lease) ~= 'function' then return nil end
    local ok, lease = pcall(pilot_lease, index)
    if ok and type(lease) == 'number' and lease > 0 and lease % 1 == 0 then return lease end
end

local function pve_target_index()
    local index = cfg.pve_target_index
    if type(index) == 'number' and index >= 1 and index <= 200000
            and index % 1 == 0 and index ~= cfg.index then return index end
end

local function target_proof(index, target_actor, expected_code)
    if cfg.pve_target_index == nil then return lease_for(index) end
    if index == nil or index ~= pve_target_index() or type(pilot_lease) ~= 'function' then return nil end
    -- Prove absence from a current roster before using the live local selection.
    local roster_available, lease, fresh = pcall(pilot_lease, index)
    if not roster_available or lease ~= nil or fresh ~= true then return nil end
    local checked, visible = pcall(function()
        local target = GetPlayerTarget()
        local id = target and ConvertIDTo64Bit(target)
        if not id or id == 0 or id == ConvertIDTo64Bit(actor)
                or (target_actor and id ~= ConvertIDTo64Bit(target_actor)) then return false end
        if expected_code then
            local code = C.GetObjectIDCode(id)
            if code == nil or code == ffi.NULL or ffi.string(code) ~= expected_code then return false end
        end
        local owner, known, radar, stored = GetComponentData(target, 'owner', 'isknown', 'isradarvisible', 'isinternallystored')
        return type(owner) == 'string' and owner ~= '' and owner ~= 'player'
            and known == true and radar == true and stored == false
    end)
    if checked and visible then return true end
end

-- A server correction must never be sampled as a second debit in our own salvo.
-- Match the last hit of the closed local window, including any inferred tail.
function M.npc_shield_window(epoch, index, target_actor, confirmed_through)
    if armed and not disabled and not C.IsGamePaused() and not burst and not pending_anchor
        and settled_npc ~= nil and cfg.epoch == epoch and settled_npc.index == index
        and settled_npc.actor == target_actor and settled_npc.last == sequence
        and confirmed_through == sequence and target_proof(index, target_actor) == true then
        return settled_npc.window
    end
end

local function target_loss_reason()
    return cfg.pve_target_index == nil and 'pilot_changed' or 'target_changed'
end

local function flush_fire_report()
    if fire_report_count == 0 then return end
    DebugError(string.format('[X4LAN] AUTH_PVP_BOLT_FIRED %d', fire_report_count))
    fire_report_count = 0
end

function M.stop()
    if not actor then return end
    actor, armed = nil, false
    finish_burst('shooter_changed')
    flush_fire_report()
    next_fire_report = 0
    latest_window = 0
    last_aim_fire = nil
    AddUITriggeredEvent(screen, 'Disarm', {nonce=session_nonce or 'legacy', request=request})
end

function M.clear_session()
    M.stop()
    cfg, admitted_actor, pilot_lease = nil, nil, nil
    burst_enabled, session_nonce, disabled, sequence = false, nil, false, 0
    aim_serial = 0
end

function M.bind_session(settings, nonce)
    assert(not cfg and type(nonce) == 'string' and #nonce == 32 and nonce:match('^[0-9a-f]+$'))
    cfg, burst_enabled, session_nonce = settings, settings.shield_burst == true, nonce
end

local function session_row(value)
    if type(value) ~= 'string' then return nil end
    if session_nonce then
        local prefix = session_nonce .. ':'
        if value:sub(1, #prefix) == prefix then return value:sub(#prefix + 1), true end
    elseif value:sub(1, 7) == 'legacy:' then
        return value:sub(8), true
    else
        return value
    end
end

function M.tick(seat, active_pilot_lease)
    if not cfg then return end
    if burst_enabled then
        pilot_lease = active_pilot_lease
        local now = (burst or fire_report_count > 0) and GetCurRealTime()
        if C.IsGamePaused() then
            finish_burst('paused')
        elseif burst and now >= burst.deadline then
            finish_burst(burst.failure or 'end_missing')
        elseif burst and burst.proof and target_proof(burst.target, burst.target_actor) ~= burst.proof then
            decline_burst(target_loss_reason())
        end
        if fire_report_count > 0 and now >= next_fire_report then
            flush_fire_report()
            next_fire_report = now + FIRE_REPORT_INTERVAL
        end
    end
    local controlled = seat and seat:controlled_actor()
    if controlled and admitted_actor and controlled ~= admitted_actor and not disabled then
        disabled = true
        DebugError('[X4LAN] AUTH_COMPANY_GUN_STATUS unavailable')
    end
    if disabled or not controlled then
        M.stop()
        return
    end
    if not actor then
        actor = controlled
        admitted_actor = controlled
        request = request + 1
        local arm = {epoch=cfg.epoch, index=cfg.index, request=request, nonce=session_nonce or "legacy",
                     shield_burst=burst_enabled}
        if burst_enabled then
            arm.pve_target_index = pve_target_index()
            if cfg.pve_target_index == nil and cfg.allow_target_component == true then
                arm.allow_target_component = true
            end
        end
        assert(AddUITriggeredEvent(screen, 'Arm', arm) ~= false)
    end
end

RegisterEvent(screen .. '.Ready', function(_, receipt)
    if actor and session_row(receipt) == string.format('%d|%s|%d', request, cfg.epoch, cfg.index) then
        if not armed then
            armed = true
            DebugError(string.format('[X4LAN] AUTH_COMPANY_GUN_STATUS armed|%s|%d', cfg.epoch, cfg.index))
        end
    end
end)

local function stock_primary(source, weapon, macro, profile)
    local ship = ConvertIDTo64Bit(source)
    local gun = ConvertIDTo64Bit(weapon)
    if not ship or ship == 0 or not gun or gun == 0
            or C.GetPlayerControlledShipID() ~= ship or C.GetPlayerOccupiedShipID() ~= ship then return false end
    local slots = tonumber(C.GetNumUpgradeSlots(ship, '', 'weapon'))
    if not slots or slots < 1 or slots > 64 then return false end
    local primary = false
    for slot = 1, slots do
        if C.GetUpgradeSlotCurrentComponent(ship, 'weapon', slot) == gun then
            primary = true
            break
        end
    end
    if not primary or C.GetInstalledWeaponMod(gun, ffi.new('UIWeaponMod')) then return false end
    local bullet = C.GetWeaponLaunchedMacro(gun)
    if bullet == nil or bullet == ffi.NULL or ffi.string(bullet) ~= profile.bullet then return false end
    local entry = GetLibraryEntry(GetMacroData(macro, 'infolibrary'), macro)
    if type(entry) ~= 'table' or tonumber(entry.hullshielddpshot) ~= profile.damage then return false end
    local beam = entry.isbeamweapon
    if beam ~= nil and beam ~= false and tonumber(beam) ~= 0 then return false end
    for _, channel in ipairs(other_channels) do
        if entry[channel] ~= nil and tonumber(entry[channel]) ~= 0 then return false end
    end
    return true
end

local function contact(value)
    local row, tagged = session_row(value)
    if not actor or not armed or C.IsGamePaused() or not row then return end
    if tagged then
        local callback_request
        callback_request, row = row:match('^(%d+)|(.*)$')
        if tonumber(callback_request) ~= request then return end
    end
    local epoch, shooter, target, source, weapon, suffix =
        row:match('^([0-9a-f]+)|(%d+)|(%d+)|(0x%x+)|(0x%x+)(.*)$')
    target = tonumber(target)
    if epoch ~= cfg.epoch or tonumber(shooter) ~= cfg.index or source ~= actor
            or not target or target < 1 or target > 200000 or target == cfg.index then return end
    -- The earlier MD cue could emit only a Bolt contact and omitted its macro.
    local macro = suffix == '' and legacy_bolt or suffix:match('^|([a-z0-9_]+)$')
    local profile = stock_weapons[macro]
    if not profile or not stock_primary(source, weapon, macro, profile) then return end
    if burst_enabled then
        local proof = macro == legacy_bolt and target_proof(target)
        if burst then
            decline_burst('direct_overlap')
        elseif pending_anchor or not proof then
            clear_shots()
        end
        pending_anchor = proof and {id=sequence + 1, target=target, weapon=weapon, proof=proof} or nil
        if cfg.sync_npc_shooter and not proof then
            -- A stray contact must not consume an ID or reopen a previous window.
            settled_npc = nil
            return
        end
    end
    assert(sequence < 9007199254740991)
    sequence = sequence + 1
    local log_suffix = macro == legacy_bolt and '' or '|' .. macro
    DebugError(string.format('[X4LAN] AUTH_COMPANY_GUN %s|%d|%d|%.0f%s', epoch, cfg.index, target, sequence, log_suffix))
end

RegisterEvent(screen .. '.Contact', function(_, value)
    if disabled then return end
    local ok = pcall(contact, value)
    if not ok then
        disabled = true
        pcall(M.stop)
        DebugError('[X4LAN] AUTH_COMPANY_GUN_STATUS unavailable')
    end
end)


local function finite(value)
    local n = tonumber(value)
    if n and n == n and math.abs(n) < math.huge then return n end
end

local function milliseconds(value)
    local age = finite(value)
    if age and age >= 0 and age % 1 == 0 then return age end
end

local function positive_decimal(value)
    if value:match('^[1-9]%d*$') then return finite(value) end
end

local function near(a, b)
    return a and b and math.abs(a - b) <= HEALTH_EPSILON
end

local function native_actor(value)
    return #value <= 18 and value:match('^0x[1-9a-f][0-9a-f]*$')
end

local function prune_shots(age)
    while shots[1] and shots[1].age < age - MAX_SHOT_AGE do
        shot_ids[table.remove(shots, 1).id] = nil
    end
end

local function handle_fired(row)
    if burst and burst.failure then return end
    local age, weapon, projectile = milliseconds(row[2]), row[4], row[6]
    if not age or age < last_fire or row[3] ~= actor or not native_actor(weapon)
            or not native_actor(projectile) or row[5] ~= legacy_bolt or row[7] ~= BOLT_PROJECTILE
            or not stock_primary(actor, weapon, legacy_bolt, stock_weapons[legacy_bolt]) then
        decline_burst('weapon_changed')
        return
    end
    if not burst then prune_shots(age) end
    if shot_ids[projectile] or #shots >= MAX_PROJECTILES then
        decline_burst('projectile_budget')
        return
    end
    last_fire = age
    shot_ids[projectile] = true
    shots[#shots + 1] = {id=projectile, age=age, weapon=weapon}
    fire_report_count = math.min(MAX_FIRE_REPORT, fire_report_count + 1)

    -- BurstFired has no target actor. Check the isolated trial's ship code
    -- before reporting aim, independently of any contact or shield window.
    if cfg.sync_npc_shooter ~= true then return end
    if last_aim_fire and age - last_aim_fire <= NPC_AIM_GAP_MS then
        last_aim_fire = math.max(last_aim_fire, age)
        return
    end
    local index = pve_target_index()
    if index == 943 and target_proof(index, nil, 'MFQ-419') == true then
        last_aim_fire = age
        aim_serial = aim_serial + 1
        DebugError(string.format('[X4LAN] AUTH_NPC_AIM %s|%d|%d|%.0f', cfg.epoch, cfg.index, index, aim_serial))
    end
end

local function handle_open(row)
    local window = milliseconds(row[7])
    if not window or window <= latest_window then return end
    local anchor = pending_anchor
    if burst then finish_burst(burst.failure or 'window_replaced') end
    pending_anchor = nil
    latest_window = window
    local target, age, shield, hull = tonumber(row[2]), milliseconds(row[4]), finite(row[5]), finite(row[6])
    local proof = target_proof(target, row[3])
    burst = {window=window, target=target, target_actor=row[3], proof=proof, observed=0,
        deadline=GetCurRealTime() + END_WATCHDOG_SECONDS}
    if not proof then
        decline_burst(cfg.pve_target_index == nil and 'pilot_unavailable' or 'target_changed')
    elseif not anchor or anchor.id ~= sequence or target ~= anchor.target or proof ~= anchor.proof
            or not native_actor(row[3]) or row[3] == actor then
        decline_burst('anchor_missing')
    elseif not age or not shield or shield <= 26 or not hull or hull <= 0 then
        decline_burst('invalid_open')
    else
        prune_shots(age)
        burst.id, burst.weapon = anchor.id, anchor.weapon
        burst.started, burst.age = age, age
        burst.shield, burst.hull, burst.debits = shield, hull, 0
        burst.used_mounts, burst.component_matches = {}, 0
    end
end

local function handle_shield(row)
    if not burst or tonumber(row[6]) ~= burst.window then return end
    local ordinal, age, shield, hull = milliseconds(row[2]), milliseconds(row[3]), finite(row[4]), finite(row[5])
    if ordinal and ordinal <= MAX_DEBITS then burst.observed = math.max(burst.observed, ordinal) end
    if burst.failure then return end
    if target_proof(burst.target, burst.target_actor) ~= burst.proof then
        decline_burst(target_loss_reason())
        return
    end
    if ordinal ~= burst.debits + 1 or ordinal > MAX_DEBITS or not age or age < burst.age
            or age - burst.started > MAX_CLOSE_AGE then
        decline_burst('debit_sequence')
        return
    end
    if not shield or shield <= 0 or not near(burst.shield - shield, 26) or not near(hull, burst.hull) then
        decline_burst('health_mismatch')
        return
    end
    -- A shot born in the impact frame cannot fund the debit. Match the first
    -- debit to the confirmed direct weapon, then spend older witnessed rounds.
    local shot
    for _, candidate in ipairs(shots) do
        if candidate.age >= age then break end
        if not candidate.used and age - candidate.age <= MAX_SHOT_AGE
                and (ordinal > 1 or candidate.weapon == burst.weapon) then
            shot = candidate
            break
        end
    end
    if not shot then
        decline_burst('projectile_budget')
        return
    end
    shot.used = true
    burst.used_mounts[shot.weapon] = true
    burst.debits, burst.age, burst.shield = ordinal, age, shield
end

local function handle_component(row)
    if burst.failure then return end
    local window, ordinal, weapon = positive_decimal(row[2]), positive_decimal(row[3]), row[4]
    if window ~= burst.window or ordinal ~= burst.component_matches + 1 or ordinal > MAX_DEBITS then
        return decline_burst('component_sequence')
    end
    if not native_actor(weapon) or not stock_primary(actor, weapon, legacy_bolt, stock_weapons[legacy_bolt]) then
        return decline_burst('weapon_changed')
    end
    -- This pair verifies a mount for the native window. Only shield callbacks spend shots.
    burst.component_matches = ordinal
    burst.used_mounts[weapon] = true
end

local function handle_end(row)
    local closed = burst
    if not closed then return end
    local component_close = row[8] ~= nil
    if component_close and positive_decimal(row[7]) ~= closed.window then
        return decline_burst('component_sequence')
    end
    if tonumber(row[7]) ~= closed.window then return end
    local age, debits = milliseconds(row[3]), milliseconds(row[4])
    if debits and debits <= MAX_DEBITS + 1 then closed.observed = math.max(closed.observed, debits) end
    if closed.failure then return finish_burst(closed.failure) end
    if row[2] ~= 'complete' then
        if component_close then return finish_burst('invalid_callback') end
        return finish_burst(native_declines[row[2]] and row[2] or 'invalid_callback')
    end
    local expected_components = component_close and positive_decimal(row[8]) or 0
    if (component_close and expected_components == 0) or expected_components ~= closed.component_matches then
        return finish_burst('component_sequence')
    end
    if sequence ~= closed.id then return finish_burst('direct_overlap') end
    if target_proof(closed.target, closed.target_actor) ~= closed.proof then
        return finish_burst(target_loss_reason())
    end
    -- MD can deliver the final debit and its closing readback in the same game millisecond.
    -- The debit count and terminal health below verify that Lua received the complete window.
    if not age or age < closed.age or age - closed.started < MIN_CLOSE_AGE
            or age - closed.started > MAX_CLOSE_AGE or GetCurRealTime() >= closed.deadline then
        return finish_burst('close_timing')
    end
    if debits ~= closed.debits then return finish_burst('debit_sequence') end
    if debits < 2 then return finish_burst('no_extra_debits') end
    if not near(finite(row[5]), closed.shield) or not near(finite(row[6]), closed.hull) then
        return finish_burst('health_mismatch')
    end
    if sequence + debits - 1 > 9007199254740991 then return finish_burst('sequence_limit') end
    for weapon in pairs(closed.used_mounts) do
        if not stock_primary(actor, weapon, legacy_bolt, stock_weapons[legacy_bolt]) then
            return finish_burst('weapon_changed')
        end
    end
    -- The direct contact already owns the first ID. One damage record carries
    -- the contiguous IDs for all extra hits from this validated window.
    if expected_components > 0 then
        DebugError(string.format('[X4LAN] AUTH_PVP_SHIELD_COMPONENT_CONFIRMED window=%d pairs=%d debits=%d',
                                 closed.window, expected_components, debits))
    end
    local extra_hits = debits - 1
    DebugError(string.format('[X4LAN] AUTH_COMPANY_GUN_PVP_BURST %s|%d|%d|%.0f|%d',
        cfg.epoch, cfg.index, closed.target, closed.id, extra_hits))
    sequence = sequence + extra_hits
    finish_burst('validated', extra_hits)
end

local function listen_burst(event, field_count, handler, component_trial)
    RegisterEvent(screen .. event, function(_, value)
        if not burst_enabled or not actor or not armed or disabled then return end
        if component_trial and (cfg.pve_target_index ~= nil or cfg.allow_target_component ~= true or not burst) then return end
        if C.IsGamePaused() then
            finish_burst('paused')
            return
        end
        value = session_row(value)
        if value == nil and session_nonce then return end
        if type(value) ~= 'string' or #value > 512 then
            decline_burst('invalid_callback')
            return
        end
        local row = {}
        for field in (value .. '|'):gmatch('([^|]*)|') do row[#row + 1] = field end
        if tonumber(row[1]) ~= request then return end
        if #row ~= field_count or not pcall(handler, row) then
            decline_burst('invalid_callback')
        end
    end)
end

if not cfg or burst_enabled then
    listen_burst('.BurstFired', 7, handle_fired)
    listen_burst('.BurstOpen', 7, handle_open)
    listen_burst('.BurstShield', 6, handle_shield)
    listen_burst('.BurstEnd', 7, handle_end)
    listen_burst('.BurstComponent', 4, handle_component, true)
    listen_burst('.BurstComponentEnd', 8, handle_end, true)
end

X4LAN_COMPANY_GUN_SOURCE = M
return M
