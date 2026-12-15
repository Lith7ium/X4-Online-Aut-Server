-- Apply fresh authoritative health to this client's admitted, living cockpit.
local M = {}
local SCREEN = 'X4AuthorityCompanyCockpitHealth'
local MAX_COUNTER = 9007199254740991
local MAX_REQUEST = 2147483647
local MAX_WINDOW = 2147483647
local MAX_VALIDITY = 2
local APPLY_VALIDITY = 1
local MD_VALIDITY = 0.25
local BOLT_SHIELD_DEBIT = 26
local MAX_BURST_PREVIEW = 32

local function number(value, minimum, maximum)
    return type(value) == 'number' and value >= minimum and value <= maximum
end

local function integer(value, minimum, maximum)
    return number(value, minimum, maximum) and value % 1 == 0
end

local function token(value)
    return type(value) == 'string' and #value == 32 and value:match('^[0-9a-f]+$') ~= nil
end

local function actor_id(value)
    return type(value) == 'string' and #value <= 18 and value:match('^0x[0-9a-fA-F]+$') ~= nil
        and value:match('[1-9a-fA-F]') ~= nil
end

local function near(actual, expected)
    -- The MD setters take percentages and the engine may round the conversion.
    if expected == 0 then return actual == 0 end
    return type(actual) == 'number' and math.abs(actual - expected) <= math.max(0.0001, expected * 2e-7)
end

local function valid_health(health, row)
    return type(health) == 'table' and health.ok == true and health.shieldmax == row.maxshield
        and health.hullmax == row.maxhull and number(health.shield, 0, row.maxshield)
        and number(health.hull, 0, row.maxhull) and health.hull > 0
end

-- Dedicated passive view; the vanilla shield gauge and engine health stay untouched.
function M.shield_view(ffi)
    ffi.cdef[[
        bool IsHUDActive(void); bool IsExternalTargetMode(void); bool IsExternalViewActive(void);
        uint64_t GetPlayerControlledShipID(void); uint64_t GetPlayerOccupiedShipID(void);
        uint64_t GetPlayerContainerID(void);
    ]]
    local C = ffi.C
    local name = 'X4AuthorityPredictedShield'
    local layer, sidebar_layer = 1, 2
    local registered = false
    local view = {}
    local function passive_sidebar()
        local sidebar
        for _, menu in ipairs(Menus) do
            if type(menu) == 'table' and menu.shown then
                if sidebar or menu.name ~= 'TopLevelMenu' or menu.showTabs or menu.over then return false end
                sidebar = menu
            end
        end
        local stock_frame = sidebar and sidebar.frames and sidebar.frames[sidebar_layer]
        local count, found_sidebar, found_preview = 0, false, false
        for _, entry in ipairs(View.menus) do
            if entry.id == name and entry.type == name and registered and not found_preview
                    and entry.numframes == 1 and entry.framedescriptors[layer] then
                found_preview = true
            elseif stock_frame and not found_sidebar and entry.id == 'Helper2' and entry.type == 'Helper'
                    and entry.name == sidebar.name and not entry.minimized and entry.numframes == 1
                    and entry.framedescriptors[sidebar_layer] and entry.frames[1] == stock_frame
                    and View.frames[sidebar_layer] == stock_frame and entry.properties.useMiniWidgetSystem
                    and entry.properties.playerControls and not entry.properties.exclusiveInteractions then
                found_sidebar = true
            else
                return false
            end
            count = count + 1
        end
        for active_layer in pairs(View.frames) do
            if (active_layer ~= layer or not found_preview)
                    and (active_layer ~= sidebar_layer or not found_sidebar) then return false end
        end
        return count == View.currentFrames and found_preview == registered and found_sidebar == (sidebar ~= nil)
    end
    function view.available()
        if type(View) ~= 'table' or type(View.menus) ~= 'table' or type(View.frames) ~= 'table'
                or type(Helper) ~= 'table' or type(Menus) ~= 'table'
                or not C.IsHUDActive() or C.IsExternalTargetMode() or C.IsExternalViewActive() then return false end
        local ship = C.GetPlayerControlledShipID()
        if ship == 0 or ship ~= C.GetPlayerOccupiedShipID() or ship ~= C.GetPlayerContainerID() then return false end
        return passive_sidebar()
    end
    function view.hide()
        if not registered then return end
        registered = false
        local preview_entry, replaced
        for _, entry in ipairs(View.menus) do
            if entry.id == name then
                preview_entry = entry
            elseif entry.framedescriptors[layer] and entry.layers[layer]
                    and entry.frames[entry.layers[layer]] == View.frames[layer]
                    and View.frames[layer] ~= nil then
                replaced = true
            end
        end
        if not preview_entry then return end
        -- A newly opened stock layer can replace this frame before our next update.
        -- Drop our registration without asking View to close its replacement.
        if replaced then preview_entry.frames = {} end
        View.unregisterMenu(name)
    end
    function view.show(prediction, baseline, on_created, on_closed)
        local width, label_height, bar_height = Helper.scaleX(250), Helper.scaleY(24), Helper.scaleY(10)
        local label = CreateFontString({
            text=string.format('Predicted shield  %.0f / %.0f', prediction.shield, prediction.maxshield),
            fontname=Helper.standardFont, fontsize=Helper.scaleFont(Helper.standardFont, 13),
            color=Color.text_normal, alignment='center',
            size={width=width, height=label_height}, offset={x=0, y=0}, wordwrap=false,
        })
        local bar = CreateStatusBar({
            current=prediction.shield, start=baseline.shield, max=prediction.maxshield,
            valueColor=Color.slider_value, valueGlowFactor=0,
            negChangeColor=Color.statusbar_diff_neg, negChangeGlowFactor=0,
            posChangeColor=Color.statusbar_diff_pos, posChangeGlowFactor=0,
            markerColor=Color.text_normal, markerGlowFactor=0,
            offset={x=0, y=0}, size={width=width, height=bar_height},
        })
        local height = label_height + bar_height + Helper.borderSize
        local grid = CreateTable('', {
            {color=Color.frame_background_black, selectable=false, borderbelow=false, cols={{colspan=1, content=label}}},
            {color=Color.frame_background_black, selectable=false, borderbelow=false, cols={{colspan=1, content=bar}}},
        }, {width}, false, true, 0, false, false, 2, 0, 0, height, {selectedcol=0})
        local frame = CreateFrame2({
            offset={x=(Helper.viewWidth - width) / 2, y=Helper.viewHeight * 0.72},
            size={width=width, height=height}, contentdescriptors={grid}, frameborders={}, layer=layer,
            standardButtons={}, enableDefaultInteractions=false, showBrackets=false,
        })
        local function release_children()
            for _, descriptor in ipairs({label, bar, grid}) do ReleaseDescriptor(descriptor) end
        end
        if not frame then
            release_children()
            return false
        end
        registered = true
        local ok = pcall(View.registerMenu, name, name, function(frames)
            if registered and frames[1] and frames[1] == View.frames[layer] then on_created() end
        end, function()
            on_closed()
        end, {[layer]=frame}, nil, {
            playerControls=true, keepHUDVisible=true, keepCrosshairVisible=true,
            exclusiveInteractions=false, closeOnUnhandledClick=false, useMiniWidgetSystem=true,
            startAnimation=false, blurBackground=false, surpressDisplayErrors=true,
        })
        -- Stock view creation consumes the frame tree during registration.
        release_children()
        if not View.hasMenu({[name]=true}) then
            registered = false
            ReleaseDescriptor(frame)
            return false
        end
        if not ok then
            view.hide()
            return false
        end
        return true
    end
    return view
end

function M.new(options)
    assert(type(options) == 'table' and options.enabled == true, 'explicit cockpit health opt-in required')
    assert(token(options.lease) and token(options.epoch) and integer(options.index, 1, 200000))
    for _, dependency in ipairs({'clock', 'controlled_actor', 'available', 'read_health', 'on_receipt'}) do
        assert(type(options[dependency]) == 'function', 'missing cockpit health ' .. dependency)
    end
    local issue = options.issue or AddUITriggeredEvent
    local register = options.register or RegisterEvent
    assert(type(issue) == 'function' and type(register) == 'function')

    local generation, window, enabled, active, actor, last_time
    local baseline, preview
    local preview_order, preview_baseline = 0, nil
    local preview_witness = 32
    local request, sequence = 0, 0
    local fenced = false
    local trace_remaining = options.trace == true and 128 or 0
    local api = {}

    local function clock()
        local ok, now = pcall(options.clock)
        if not ok or not number(now, last_time or 0, MAX_COUNTER) then return nil end
        last_time = now
        return now
    end

    local function helm()
        local ok, available = pcall(options.available)
        if not ok or available ~= true then return nil end
        local controlled, candidate = pcall(options.controlled_actor)
        if controlled and actor_id(candidate) and (actor == nil or actor == candidate) then return candidate end
    end

    local function witness(row, event, reason)
        if preview_witness == 0 then return end
        preview_witness = preview_witness - 1
        pcall(DebugError, string.format(
            '[X4LAN] AUTH_SHIELD_PREVIEW event=%s index=%d window=%d revision=%.0f shield=%.17g mono=%.6f reason=%s',
            event, options.index, row.window, row.order, row.shield, clock() or 0, reason))
    end

    local function hide_preview(reason)
        local previous = preview
        if not previous then return end
        preview = nil
        local ok = pcall(options.preview.hide)
        if previous.shown and ok then witness(previous, 'hidden', reason) end
    end

    local function can_show_preview()
        local ok, available = pcall(options.preview.available)
        return ok and available == true and actor ~= nil and helm() == actor
    end

    function api:preview(row)
        if not options.preview or not enabled or active or fenced or not baseline or preview
                or preview_baseline == baseline or row.generation ~= generation or row.window ~= window
                or row.epoch ~= options.epoch or row.index ~= options.index
                or not integer(row.order, math.max(preview_order, baseline.revision) + 1, MAX_COUNTER)
                or row.maxshield ~= baseline.maxshield then return false end
        local hit_count = 1
        if row.base_revision ~= nil or row.hit_count ~= nil then
            -- The direct debit is already in this confirmed baseline. Orders
            -- for the other pilot may separate it from the follow-up group.
            if not integer(row.hit_count, 1, MAX_BURST_PREVIEW)
                    or not integer(row.base_revision, 1, row.order - row.hit_count)
                    or row.base_revision ~= baseline.revision then return false end
            hit_count = row.hit_count
        end
        local remaining = baseline.shield - BOLT_SHIELD_DEBIT * hit_count
        if remaining <= 0 or not number(row.shield, 0, baseline.maxshield) or row.shield <= 0
                or not near(row.shield, remaining) or not can_show_preview() then return false end
        local now = clock()
        if not now or not number(row.expires_at, now, now + MAX_VALIDITY) or row.expires_at == now then return false end
        preview, preview_order, preview_baseline = row, row.order, baseline
        local ok, showing = pcall(options.preview.show, row, baseline, function()
            local current = clock()
            if preview ~= row then return end
            if current and current < row.expires_at and can_show_preview() and not row.shown then
                row.shown = true
                witness(row, 'shown', 'view_created')
            end
        end, function() hide_preview('view_closed') end)
        if not ok or showing == false then hide_preview('view_unavailable') end
        return ok and showing == true
    end

    function api:clear_preview(row)
        if not enabled or row.generation ~= generation or row.window ~= window
                or row.epoch ~= options.epoch or row.index ~= options.index
                or not integer(row.order, 1, MAX_COUNTER) then return end
        preview_order = math.max(preview_order, row.order)
        if preview and preview.order <= row.order then hide_preview('preview_clear') end
    end

    local function emit(attempt, status, health, reason)
        active = nil
        if options.preview and status == 'confirmed' then
            baseline = attempt.authority_revision ~= nil
                and {revision=attempt.authority_revision, shield=attempt.shield, maxshield=attempt.maxshield} or nil
        end
        if preview and attempt.authority_revision and attempt.authority_revision >= preview.order then
            hide_preview(status == 'confirmed' and 'authoritative_health' or 'authoritative_health_' .. status)
        end
        if status == 'unknown' then
            fenced = true
            baseline = nil
            hide_preview('unconfirmed_health')
            pcall(DebugError, string.format(
                '[X4LAN] AUTH_COMPANY_COCKPIT_HEALTH_UNCONFIRMED index=%d window=%d sequence=%.0f reason=%s',
                options.index, attempt.window, attempt.sequence, reason))
        end
        local receipt = {generation=attempt.generation, window=attempt.window, epoch=options.epoch,
            index=options.index, sequence=attempt.sequence, status=status}
        if health then
            receipt.shield, receipt.maxshield = health.shield, health.shieldmax
            receipt.hull, receipt.maxhull = health.hull, health.hullmax
        end
        local sent = options.on_receipt(receipt)
        if trace_remaining > 0 then
            trace_remaining = trace_remaining - 1
            local now = clock() or 0
            local detail = reason and string.format(' phase=%s reason=%s',
                attempt.writing and 'apply' or 'prepare', reason) or ''
            pcall(DebugError, string.format(
                '[X4LAN] AUTH_HEALTH_TRACE_NATIVE window=%d sequence=%.0f mono=%.6f left=%.6f status=%s send_ok=%d%s',
                attempt.window, attempt.sequence, now, attempt.expires_at - now, status, sent == true and 1 or 0, detail))
        end
        if health and attempt.authority_revision ~= nil then
            pcall(DebugError, string.format(
                '[X4LAN] AUTH_COMPANY_COCKPIT_HEALTH_CONFIRMED index=%d window=%d sequence=%.0f revision=%.0f'
                .. ' server_shield=%.17g server_hull=%.17g cockpit_shield=%.17g cockpit_hull=%.17g'
                .. ' before_prepare_shield=%.17g before_prepare_hull=%.17g',
                options.index, attempt.window, attempt.sequence, attempt.authority_revision,
                attempt.shield, attempt.hull, health.shield, health.hull,
                attempt.before_prepare_shield, attempt.before_prepare_hull))
        end
    end

    local function withdraw(reason)
        if not active then return end
        local attempt = active
        pcall(issue, SCREEN, 'Clear', {lease=options.lease, request=attempt.request})
        emit(attempt, attempt.writing and 'unknown' or 'rejected', nil, reason)
    end

    local function invalidation_reason(attempt, now)
        if not enabled then return 'window_disabled' end
        if fenced then return 'fenced' end
        if not now then return 'clock_unavailable' end
        if now >= attempt.expires_at then return 'deadline_expired' end
        if generation ~= attempt.generation or window ~= attempt.window then return 'window_changed' end
        if helm() ~= actor then return 'helm_unavailable' end
    end

    function api:set_window(value, revision, reason)
        if value == nil then
            enabled = false
            baseline = nil
            hide_preview(reason or 'window_disabled')
            withdraw(reason or 'window_disabled')
            return not fenced
        end
        if fenced or not token(value) or not integer(revision, 1, MAX_WINDOW)
                or (generation and value ~= generation) or (window and revision < window) then return false end
        if revision ~= window then
            enabled = false
            baseline = nil
            hide_preview('window_changed')
            withdraw('window_changed')
            if fenced then return false end
            sequence = 0
        end
        generation, window, enabled = value, revision, true
        return true
    end

    function api:apply(row)
        local now = clock()
        if not enabled or active or fenced or not now or request >= MAX_REQUEST or type(row) ~= 'table'
                or row.generation ~= generation or row.window ~= window or row.epoch ~= options.epoch
                or row.index ~= options.index or not integer(row.sequence, sequence + 1, MAX_COUNTER)
                or (row.authority_revision ~= nil and not integer(row.authority_revision, 0, MAX_COUNTER))
                or not number(row.maxshield, 0, MAX_COUNTER) or not number(row.shield, 0, row.maxshield)
                or not number(row.maxhull, 0, MAX_COUNTER) or not number(row.hull, 0, row.maxhull)
                or row.hull == 0 or not number(row.expires_at, now, now + MAX_VALIDITY)
                or row.expires_at == now then return false end
        local candidate = helm()
        if not candidate then
            if actor then self:set_window(nil) end
            return false
        end
        local ok, health = pcall(options.read_health, candidate)
        now = clock()
        if not ok or not valid_health(health, row) or not now or now >= row.expires_at
                or helm() ~= candidate then return false end
        actor = candidate
        request, sequence = request + 1, row.sequence
        local deadline = math.min(row.expires_at, now + APPLY_VALIDITY)
        active = {request=request, generation=generation, window=window, sequence=sequence, expires_at=deadline,
            authority_revision=row.authority_revision,
            before_prepare_shield=health.shield, before_prepare_hull=health.hull,
            shield=row.shield, maxshield=row.maxshield, hull=row.hull, maxhull=row.maxhull, writing=false}
        local issued, result = pcall(issue, SCREEN, 'Prepare', {
            lease=options.lease, request=request, generation=generation, window=window, sequence=sequence,
            epoch=options.epoch, index=options.index, actor=actor,
            shield=row.shield, maxshield=row.maxshield, hull=row.hull, maxhull=row.maxhull,
            validity=math.min(MD_VALIDITY, deadline - now),
        })
        if not issued or result == false then withdraw('prepare_dispatch_failed') end
        return issued and result ~= false
    end

    function api:tick()
        if preview then
            local now = clock()
            if not now or now >= preview.expires_at or not can_show_preview() then
                hide_preview('expired_or_view_lost')
            end
        end
        if enabled and actor and helm() ~= actor then
            self:set_window(nil, nil, 'helm_unavailable')
        elseif active then
            local reason = invalidation_reason(active, clock())
            if reason then withdraw(reason) end
        end
    end

    function api:close()
        fenced = true
        self:set_window(nil, nil, 'closed')
    end

    assert(register(SCREEN .. '.Result', function(_, row)
        if not active or type(row) ~= 'string' or #row > 128 then return end
        local lease, serial, status = row:match('^([0-9a-f]+)|(%d+)|([a-z_]+)$')
        local attempt = active
        if lease ~= options.lease or serial ~= tostring(attempt.request) then return end
        if (status == 'prepare_rejected' and not attempt.writing)
                or (status == 'apply_rejected' and attempt.writing) then
            emit(attempt, 'rejected')
            return
        end
        local now = clock()
        local reason = invalidation_reason(attempt, now)
        if reason then
            withdraw(reason)
            return
        end
        if status == 'prepared' and not attempt.writing then
            attempt.writing = true
            local issued, result = pcall(issue, SCREEN, 'Apply', {
                lease=options.lease, request=attempt.request, generation=attempt.generation,
                window=attempt.window, sequence=attempt.sequence,
                validity=math.min(MD_VALIDITY, attempt.expires_at - now),
            })
            if not issued or result == false then withdraw('apply_dispatch_failed') end
        elseif status == 'applied' and attempt.writing then
            local ok, health = pcall(options.read_health, actor)
            if ok and valid_health(health, attempt) and near(health.shield, attempt.shield)
                    and near(health.hull, attempt.hull) then
                local reason = invalidation_reason(attempt, clock())
                if reason then
                    emit(attempt, 'unknown', nil, reason)
                else
                    emit(attempt, 'confirmed', health)
                end
            else
                emit(attempt, 'unknown', nil, 'readback_unconfirmed')
            end
        end
    end) ~= false)
    return api
end

local function decimal(value)
    if not value or #value > 16 or not value:match('^[1-9]%d*$') then return nil end
    local number = tonumber(value)
    if integer(number, 1, MAX_COUNTER) then return number end
end

function M.motion_link(receiver)
    local first, last
    local revision = 0
    local api = {}

    function api:gap()
        first, last = nil, nil
        receiver:set_window(nil, nil, 'motion_gap')
    end

    function api:sample(sequence)
        first = first or sequence
        last = sequence
    end

    function api:receive(row)
        local received_revision = decimal(row[2])
        if not received_revision or received_revision < revision then return end
        if #row == 2 and row[1] == 'HEALTH_CLEAR' then
            -- A snapshot from this revision may have overtaken its clear on local UDP.
            if received_revision > revision then
                revision = received_revision
                receiver:set_window(nil, nil, 'health_clear')
            end
            return
        end
        if received_revision == revision and ((#row == 11 or #row == 13) and row[1] == 'SHIELD_PREVIEW'
                or #row == 7 and row[1] == 'SHIELD_PREVIEW_CLEAR') then
            local binding = {generation=row[3], epoch=row[4], index=decimal(row[5]), window=decimal(row[6])}
            if row[1] == 'SHIELD_PREVIEW_CLEAR' then
                binding.order = decimal(row[7])
                receiver:clear_preview(binding)
            else
                local anchor = decimal(row[7])
                if not first or not anchor or anchor < first or anchor > last then return end
                binding.order, binding.expires_at = decimal(row[8]), tonumber(row[9])
                binding.shield, binding.maxshield = tonumber(row[10]), tonumber(row[11])
                if #row == 13 then
                    binding.base_revision, binding.hit_count = decimal(row[12]), decimal(row[13])
                    if not binding.base_revision or not binding.hit_count then return end
                end
                receiver:preview(binding)
            end
            return
        end
        if (#row ~= 13 and #row ~= 14) or row[1] ~= 'HEALTH' then return end
        local anchor = decimal(row[8])
        if not first or not anchor or anchor < first or anchor > last then return end
        local authority_revision
        if row[14] ~= nil then
            authority_revision = row[14] == '0' and 0 or decimal(row[14])
            if authority_revision == nil then return end
        end
        local generation, window = row[3], decimal(row[6])
        if received_revision > revision then
            revision = received_revision
            receiver:set_window(nil, nil, 'health_revision_changed')
        end
        if receiver:set_window(generation, window) then
            receiver:apply({generation=generation, epoch=row[4], index=decimal(row[5]), window=window,
                sequence=decimal(row[7]), expires_at=tonumber(row[9]), shield=tonumber(row[10]),
                maxshield=tonumber(row[11]), hull=tonumber(row[12]), maxhull=tonumber(row[13]),
                authority_revision=authority_revision})
        end
    end

    function api:tick()
        receiver:tick()
    end

    function api:close()
        receiver:close()
    end

    return api
end

X4LAN_COMPANY_COCKPIT_HEALTH = M
return M
