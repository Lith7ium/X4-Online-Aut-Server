local module = assert(loadfile(arg[1]))()
local lease, epoch, generation = ('a'):rep(32), ('b'):rep(32), ('c'):rep(32)
local logs = {}
function DebugError(message) logs[#logs + 1] = message end

local function fixture(trace, preview)
    local f = {now=100, helm='0x4071', available=true, receipts={}, calls={}, read_count=0,
        health={ok=true, shield=30, shieldmax=2366, hull=3600, hullmax=3600}}
    f.api = module.new({enabled=true, trace=trace, preview=preview, lease=lease, epoch=epoch, index=1074,
        clock=function() return f.now end,
        controlled_actor=function() return f.helm end,
        available=function() return f.available end,
        read_health=function(actor)
            assert(actor == f.helm)
            f.read_count = f.read_count + 1
            return f.health
        end,
        on_receipt=function(receipt)
            f.receipts[#f.receipts + 1] = receipt
            return f.send_ok
        end,
        register=function(name, callback)
            assert(name == 'X4AuthorityCompanyCockpitHealth.Result')
            f.event = callback
        end,
        issue=function(screen, command, args)
            assert(screen == 'X4AuthorityCompanyCockpitHealth')
            f.calls[#f.calls + 1] = {command=command, args=args}
            return f.fail_command ~= command
        end,
    })
    function f:row(sequence, updates)
        local result = {generation=generation, window=3, epoch=epoch, index=1074, sequence=sequence,
            shield=4, maxshield=2366, hull=3578, maxhull=3600, expires_at=self.now + 0.1,
            authority_revision=6}
        for key, value in pairs(updates or {}) do result[key] = value end
        return result
    end
    function f:reply(serial, status, proof)
        self.event(nil, (proof or lease) .. '|' .. serial .. '|' .. status)
    end
    assert(f.api:set_window(generation, 3))
    return f
end

assert(not pcall(module.new, {enabled=false}))

do
    local f = fixture()
    for _, invalid in ipairs({{generation=('d'):rep(32)}, {window=1}, {epoch=lease}, {index=1073},
        {sequence=0}, {hull=0}, {hull=3601}, {shield=-1}, {shield=2367}, {shield=0/0},
        {maxshield=math.huge}, {expires_at=99}, {expires_at=103}}) do
        assert(not f.api:apply(f:row(1, invalid)))
    end
    assert(not f.api:set_window(epoch, 4))
    assert(not f.api:set_window(generation, 2))
    f.available = false
    assert(not f.api:apply(f:row(1)))
    f.available, f.helm = true, '0x0'
    assert(not f.api:apply(f:row(1)))
    f.helm, f.health.hull = '0x4071', 0
    assert(not f.api:apply(f:row(1)))
    f.health.hull, f.health.shieldmax = 3600, 2367
    assert(not f.api:apply(f:row(1)))
    assert(#f.calls == 0)
end

do
    local f = fixture()
    local link = module.motion_link(f.api)
    local function packet(revision, reply, anchor)
        return {'HEALTH', tostring(revision), generation, epoch, '1074', '3', tostring(reply),
            tostring(anchor), '100.1', '4', '2366', '3578', '3600', '0'}
    end
    link:sample(100)
    link:receive(packet(1, 1, 100))
    assert(f.calls[1].command == 'Prepare')
    f:reply(1, 'prepare_rejected')
    link:gap()
    link:receive(packet(1, 2, 100))
    link:sample(101)
    link:receive(packet(1, 2, 100))
    link:receive(packet(1, 2, 102))
    link:receive({'HEALTH_CLEAR', '2'})
    link:receive(packet(1, 2, 101))
    assert(#f.calls == 1)
    link:receive(packet(2, 2, 101))
    assert(f.calls[2].command == 'Prepare' and f.calls[2].args.sequence == 2)
    assert(#logs == 0)
    f:reply(2, 'prepared')
    f.health.shield, f.health.hull = 4, 3578
    f:reply(2, 'applied')
    f:reply(2, 'applied')
    assert(#logs == 1 and logs[1] == '[X4LAN] AUTH_COMPANY_COCKPIT_HEALTH_CONFIRMED'
        .. ' index=1074 window=3 sequence=2 revision=0 server_shield=4 server_hull=3578 cockpit_shield=4 cockpit_hull=3578'
        .. ' before_prepare_shield=30 before_prepare_hull=3600')
    local legacy = packet(2, 3, 101)
    legacy[14] = 'invalid'
    link:receive(legacy)
    assert(#f.calls == 3)
    legacy[14] = nil
    link:receive(legacy)
    f:reply(3, 'prepared')
    f:reply(3, 'applied')
    assert(f.receipts[#f.receipts].sequence == 3 and f.receipts[#f.receipts].status == 'confirmed')
    assert(#logs == 1)
end

do
    local f = fixture()
    assert(f.api:apply(f:row(28)))
    assert(#f.calls == 1 and f.calls[1].command == 'Prepare' and f.read_count == 1)
    local request = f.calls[1].args
    assert(request.lease == lease and request.generation == generation and request.window == 3
        and request.sequence == 28 and request.actor == f.helm and request.index == 1074
        and request.epoch == epoch and request.shield == 4 and request.hull == 3578)
    assert(not f.api:apply(f:row(29)))
    f:reply(2, 'prepared')
    f:reply(1, 'prepared', epoch)
    assert(#f.calls == 1 and #f.receipts == 0)
    f:reply(1, 'prepared')
    assert(#f.calls == 2 and f.calls[2].command == 'Apply')
    f:reply(1, 'prepared')
    f:reply(1, 'prepare_rejected')
    assert(#f.calls == 2 and #f.receipts == 0)
    f.health.shield, f.health.hull = 4, 3578
    f:reply(1, 'applied')
    local result = f.receipts[1]
    assert(#logs == 2 and logs[2]:find('sequence=28 revision=6', 1, true))
    assert(f.read_count == 2 and result.status == 'confirmed' and result.generation == generation
        and result.window == 3 and result.epoch == epoch and result.index == 1074 and result.sequence == 28
        and result.shield == 4 and result.hull == 3578 and result.maxshield == 2366 and result.maxhull == 3600)

    assert(f.api:set_window(nil) and f.api:set_window(generation, 3))
    assert(not f.api:apply(f:row(28)))
    assert(f.api:apply(f:row(29, {shield=50, hull=3600})))
    f:reply(2, 'prepared')
    f.health.shield, f.health.hull = 50, 3600
    f:reply(2, 'applied')
    assert(f.receipts[2].status == 'confirmed' and f.receipts[2].hull == 3600)
    assert(logs[#logs]:find('cockpit_shield=50 cockpit_hull=3600 before_prepare_shield=4 before_prepare_hull=3578', 1, true))
    f.helm = '0x4072'
    assert(not f.api:apply(f:row(30)))
    f.helm = '0x4071'
    assert(f.api:set_window(generation, 4))
    assert(not f.api:apply(f:row(30)))
    assert(f.api:apply(f:row(1, {window=4})))
    f:reply(3, 'prepare_rejected')
    assert(f.receipts[3].status == 'rejected')
end

do
    local f = fixture()
    assert(f.api:apply(f:row(10)))
    f.now = 100.1
    f:reply(1, 'prepared')
    assert(#f.calls == 2 and f.calls[2].command == 'Clear' and f.receipts[1].status == 'rejected')
    f:reply(1, 'applied')
    assert(#f.receipts == 1 and not f.api:apply(f:row(10)))
    assert(f.api:apply(f:row(11)))
    f.helm = nil
    f.api:tick()
    assert(f.calls[#f.calls].command == 'Clear' and f.receipts[2].status == 'rejected')
    f.helm = '0x4071'
    assert(not f.api:apply(f:row(12)))
    assert(f.api:set_window(generation, 3))
    assert(f.api:apply(f:row(12)))
    f:reply(3, 'prepared')
    f:reply(3, 'apply_rejected')
    assert(f.receipts[3].status == 'rejected' and f.api:apply(f:row(13)))
    f.api:close()
    assert(f.receipts[4].status == 'rejected' and not f.api:set_window(generation, 4))
end

do
    local f = fixture()
    assert(f.api:apply(f:row(1)))
    f:reply(1, 'prepared')
    assert(not f.api:set_window(nil))
    assert(f.calls[#f.calls].command == 'Clear' and f.receipts[1].status == 'unknown')
    f:reply(1, 'applied')
    assert(#f.receipts == 1 and not f.api:set_window(generation, 4) and not f.api:apply(f:row(2)))
end

do
    local f = fixture()
    assert(f.api:apply(f:row(1)))
    f:reply(1, 'prepared')
    f.health.hull = 3578
    -- Shield readback disagrees even though the MD result reports both setters ran.
    f:reply(1, 'applied')
    assert(logs[#logs]:find('reason=readback_unconfirmed', 1, true))
    assert(f.receipts[1].status == 'unknown' and not f.api:apply(f:row(2)))
end

do
    local f = fixture()
    f.fail_command = 'Apply'
    assert(f.api:apply(f:row(1)))
    f:reply(1, 'prepared')
    assert(logs[#logs]:find('reason=apply_dispatch_failed', 1, true))
    assert(f.receipts[1].status == 'unknown' and not f.api:apply(f:row(2)))
end

do
    local f = fixture()
    assert(f.api:apply(f:row(1, {expires_at=101.75})))
    assert(f.calls[1].args.validity == 0.25)
    f.now = 101
    f:reply(1, 'prepared')
    assert(f.calls[2].command == 'Clear' and f.receipts[1].status == 'rejected')
end

-- The local bridge clears each revision before sending its first snapshot.
-- UDP can duplicate the clear or deliver it after that snapshot.
do
    local f = fixture()
    local link = module.motion_link(f.api)
    local function begin_apply(revision, sequence)
        link:receive({'HEALTH', tostring(revision), generation, epoch, '1074', '3',
            tostring(sequence), '100', '100.1', '4', '2366', '3578', '3600', '6'})
        f:reply(sequence, 'prepared')
        assert(f.calls[#f.calls].command == 'Apply')
    end
    link:sample(100)
    begin_apply(1, 1)
    link:receive({'HEALTH_CLEAR', '1'})
    link:receive({'HEALTH_CLEAR', '1'})
    assert(#f.receipts == 0, 'a late clear for the current revision interrupted its health write')
    f.health.shield, f.health.hull = 4, 3578
    f:reply(1, 'applied')
    assert(f.receipts[1].status == 'confirmed')
    begin_apply(1, 2)
    link:receive({'HEALTH_CLEAR', '2'})
    assert(f.receipts[2].status == 'unknown', 'a newer revision must still invalidate a pending write')
    f:reply(2, 'applied')
    assert(#f.receipts == 2 and not f.api:set_window(generation, 4))
    assert(logs[#logs] == '[X4LAN] AUTH_COMPANY_COCKPIT_HEALTH_UNCONFIRMED'
        .. ' index=1074 window=3 sequence=2 reason=health_clear')
end

do
    local f = fixture(true)
    assert(f.api:apply(f:row(1)))
    f.now = 100.1
    f:reply(1, 'prepared')
    assert(f.calls[2].command == 'Clear' and f.receipts[1].status == 'rejected')
    assert(logs[#logs]:find('phase=prepare reason=deadline_expired', 1, true))

    assert(f.api:apply(f:row(2)))
    f:reply(2, 'prepared')
    assert(f.calls[4].command == 'Apply')
    f.now = f.calls[3].args.validity + f.now
    f.api:tick()
    assert(f.calls[5].command == 'Clear' and f.receipts[2].status == 'unknown')
    assert(logs[#logs]:find('phase=apply reason=deadline_expired', 1, true))
    assert(not f.api:apply(f:row(3)))
end

do
    local f = fixture(true)
    local first = #logs + 1
    assert(f.api:apply(f:row(1)))
    f:reply(1, 'prepared')
    f.health.shield, f.health.hull = 4, 3578
    f.send_ok = false
    f:reply(1, 'applied')
    assert(logs[first]:find('mono=100.000000 left=0.100000 status=confirmed send_ok=0', 1, true))
    assert(logs[first+1]:find('AUTH_COMPANY_COCKPIT_HEALTH_CONFIRMED', 1, true))
    f.send_ok = true
    for sequence = 2, 130 do
        assert(f.api:apply(f:row(sequence)))
        f:reply(sequence, 'prepare_rejected')
    end
    assert(#f.receipts == 130 and #logs - first + 1 == 129)
    assert(logs[#logs]:find('sequence=128', 1, true))
    assert(logs[#logs]:find('status=rejected send_ok=1', 1, true))
end

local function preview_fixture(initial_shield)
    initial_shield = initial_shield or 30
    local view = {shows=0, hides=0, open=true}
    view.available = function() return view.open end
    view.show = function(prediction, baseline, created, closed)
        view.shows = view.shows + 1
        view.created, view.closed = created, closed
        view.shield, view.base = prediction.shield, baseline.shield
        return true
    end
    view.hide = function() view.hides = view.hides + 1 end
    local f = fixture(false, view)
    f.link = module.motion_link(f.api)
    f.link:sample(12)
    f.link:receive({'HEALTH','1',generation,epoch,'1074','3','1','12','100.1',
        tostring(initial_shield),'2366','3600','3600','6'})
    assert(f.calls[1].command == 'Prepare')
    f:reply(1, 'prepared')
    f.health.shield = initial_shield
    f:reply(1, 'applied')
    assert(f.receipts[1].status == 'confirmed')
    f.preview = {'SHIELD_PREVIEW','1',generation,epoch,'1074','3','12','7','100.2',
        tostring(initial_shield - 26),'2366'}
    return f, view
end

do
    local f, view = preview_fixture()
    for _, wrong in ipairs({{2,'0'}, {2,'2'}, {3,lease}, {4,lease}, {5,'1073'}, {6,'4'},
            {7,'13'}, {8,'6'}, {9,'100'}, {9,'103'}, {10,'5'}, {11,'123'}}) do
        local packet = {unpack(f.preview)}
        packet[wrong[1]] = wrong[2]
        f.link:receive(packet)
    end
    assert(view.shows == 0)
    f.link:receive(f.preview)
    assert(view.shows == 1 and #f.calls == 2 and f.health.shield == 30)
    assert(view.shield == 4 and view.base == 30)
    view.created()
    assert(logs[#logs]:find('event=shown.*revision=7 shield=4'))
    f.link:receive({'SHIELD_PREVIEW_CLEAR','1',generation,epoch,'1074','3','6'})
    assert(view.hides == 0)
end

do
    local f, view = preview_fixture(1000)
    f.link:receive(f.preview)
    assert(view.shows == 1 and view.shield == 974)
    f.link:receive({'HEALTH','1',generation,epoch,'1074','3','2','12','100.1','974','2366','3600','3600','7'})
    f:reply(2, 'prepared')
    f.health.shield = 974
    f:reply(2, 'applied')
    local burst = {'SHIELD_PREVIEW','1',generation,epoch,'1074','3','12','41','100.2','142','2366','7','32'}
    for _, wrong in ipairs({{8,'38'}, {10,'116'}, {11,'2000'}, {12,'6'}, {12,'bad'}, {13,'0'}, {13,'bad'}}) do
        local packet = {unpack(burst)}
        packet[wrong[1]] = wrong[2]
        f.link:receive(packet)
    end
    f.link:receive({'SHIELD_PREVIEW','1',generation,epoch,'1074','3','12','41','100.2','116','2366','7','33'})
    assert(view.shows == 1)
    f.link:receive(burst)
    f.link:receive(burst)
    assert(view.shows == 2 and view.shield == 142 and view.base == 974)
    assert(#f.calls == 4 and f.health.shield == 974)
    f.link:receive({'SHIELD_PREVIEW_CLEAR','1',generation,epoch,'1074','3','41'})
    burst[8] = '42'
    f.link:receive(burst)
    assert(view.shows == 2 and view.hides == 2)
end

do
    local f, view = preview_fixture(52)
    f.link:receive({'SHIELD_PREVIEW','1',generation,epoch,'1074','3','12','8','100.2','0','2366','6','2'})
    assert(view.shows == 0 and f.health.shield == 52)
end

for _, correction in ipairs({{revision=7, shield=4}, {revision=8, shield=30}, {revision=8, shield=2}}) do
    local f, view = preview_fixture()
    f.link:receive(f.preview)
    view.created()
    f.link:receive({'HEALTH','1',generation,epoch,'1074','3','2','12','100.1',
        tostring(correction.shield),'2366','3600','3600',tostring(correction.revision)})
    assert(view.hides == 0 and f.calls[3].command == 'Prepare' and f.health.shield == 30)
    f:reply(2, 'prepared')
    assert(view.hides == 0 and f.calls[4].command == 'Apply')
    f.health.shield = correction.shield
    f:reply(2, 'applied')
    assert(view.hides == 1 and f.receipts[2].status == 'confirmed')
    assert(logs[#logs-1]:find('event=hidden.*reason=authoritative_health$'))
end

for _, termination in ipairs({'prepare_rejected','apply_rejected','readback_unconfirmed'}) do
    local f, view = preview_fixture()
    f.link:receive(f.preview)
    view.created()
    f.link:receive({'HEALTH','1',generation,epoch,'1074','3','2','12','100.1','4','2366','3600','3600','7'})
    assert(view.hides == 0)
    if termination ~= 'prepare_rejected' then f:reply(2, 'prepared') end
    f:reply(2, termination == 'readback_unconfirmed' and 'applied' or termination)
    local outcome = termination == 'readback_unconfirmed' and 'unknown' or 'rejected'
    assert(view.hides == 1 and f.receipts[2].status == outcome and f.health.shield == 30)
end

do
    local f, view = preview_fixture()
    f.link:receive(f.preview)
    view.created()
    f.link:receive({'HEALTH','1',generation,epoch,'1074','3','2','12','100.1','4','2366','3600','3600','6'})
    f:reply(2, 'prepare_rejected')
    assert(view.hides == 0 and f.receipts[2].status == 'rejected')
end

for _, invalidation in ipairs({'clear', 'expired', 'closed', 'paused', 'actor', 'gap', 'health_clear'}) do
    local f, view = preview_fixture()
    f.link:receive(f.preview)
    view.created()
    if invalidation == 'clear' then
        f.link:receive({'SHIELD_PREVIEW_CLEAR','1',generation,epoch,'1074','3','7'})
    elseif invalidation == 'health_clear' then
        f.link:receive({'HEALTH_CLEAR','2'})
    elseif invalidation == 'gap' then
        f.link:gap()
    elseif invalidation == 'closed' then
        view.closed()
    else
        if invalidation == 'expired' then f.now = 100.2 end
        if invalidation == 'paused' then f.available = false end
        if invalidation == 'actor' then f.helm = '0x4072' end
        f.link:tick()
    end
    assert(view.hides == 1 and #f.calls == 2 and f.health.shield == 30)
    f.preview[8], f.preview[9] = '8', '100.4'
    f.link:receive(f.preview)
    assert(view.shows == 1)
end

do
    local callbacks, descriptors = {}, {}
    local function descriptor(kind, data)
        descriptors[kind] = data
        return kind
    end
    local released, unregistered = {}, 0
    CreateFontString = function(data) return descriptor('label', data) end
    CreateStatusBar = function(data) return descriptor('bar', data) end
    CreateTable = function(_, rows) return descriptor('table', rows) end
    CreateFrame2 = function(data) return descriptor('frame', data) end
    ReleaseDescriptor = function(value) released[#released + 1] = value end
    Helper = {scaleX=function(n) return n end, scaleY=function(n) return n end,
        scaleFont=function(_, n) return n end, standardFont='Zekton', viewWidth=1280, viewHeight=720, borderSize=1}
    Color = {text_normal={}, slider_value={}, statusbar_diff_neg={}, statusbar_diff_pos={}, frame_background_black={}}
    Menus = {{shown=false}}
    View = {currentFrames=0, menus={}, frames={},
        registerMenu=function(id, kind, created, closed, frames, _, properties)
            assert(id == 'X4AuthorityPredictedShield' and kind == id and frames[1] == 'frame')
            assert(properties.playerControls and properties.keepHUDVisible and properties.keepCrosshairVisible)
            assert(not properties.exclusiveInteractions and not properties.closeOnUnhandledClick)
            callbacks.created, callbacks.closed = created, closed
            View.frames[1] = 4
            table.insert(View.menus, {id=id, type=kind, numframes=1, framedescriptors=frames, frames={4}, layers={[1]=1}})
            View.currentFrames = View.currentFrames + 1
        end,
        hasMenu=function(kinds)
            for _, entry in ipairs(View.menus) do
                if kinds[entry.type] then return true end
            end
            return false
        end,
        unregisterMenu=function(id)
            assert(id == 'X4AuthorityPredictedShield')
            unregistered = unregistered + 1
            for index, entry in ipairs(View.menus) do
                if entry.id == id then
                    if #entry.frames == 1 then View.frames[1] = nil end
                    table.remove(View.menus, index)
                    View.currentFrames = View.currentFrames - 1
                    return
                end
            end
            error('unexpected unregister')
        end,
    }
    local stock = {IsHUDActive=function() return true end, IsExternalViewActive=function() return false end,
        IsExternalTargetMode=function() return false end, GetPlayerControlledShipID=function() return 7 end,
        GetPlayerOccupiedShipID=function() return 7 end, GetPlayerContainerID=function() return 7 end}
    local view = module.shield_view({cdef=function() end, C=stock})
    assert(view.available())
    Menus[1].shown = true
    assert(not view.available())
    Menus[1].shown = false
    View.currentFrames = 1
    assert(not view.available())
    View.currentFrames = 0
    local shown = 0
    assert(view.show({shield=4,maxshield=2366}, {shield=30}, function() shown = shown + 1 end, function() end))
    assert(shown == 0 and view.available())
    callbacks.created({})
    assert(shown == 0)
    callbacks.created({4})
    assert(shown == 1)
    assert(descriptors.label.text == 'Predicted shield  4 / 2366')
    assert(descriptors.bar.current == 4 and descriptors.bar.start == 30 and descriptors.bar.max == 2366)
    assert(not descriptors.table[1].selectable and not descriptors.table[2].selectable)
    assert(#released == 3)
    view.hide()
    view.hide()
    callbacks.created({4})
    assert(unregistered == 1 and shown == 1)

    local sidebar = {name='TopLevelMenu', shown=true, frames={[2]=5}}
    local stock_entry = {id='Helper2', type='Helper', name='TopLevelMenu', numframes=1,
        framedescriptors={[2]='sidebar'}, frames={5}, layers={[2]=1},
        properties={playerControls=true, useMiniWidgetSystem=true}}
    Menus, View.menus, View.frames, View.currentFrames = {sidebar}, {stock_entry}, {[2]=5}, 1
    assert(view.available())
    sidebar.showTabs = true
    assert(not view.available())
    sidebar.showTabs, sidebar.over = false, true
    assert(not view.available())
    sidebar.over, stock_entry.properties.useMiniWidgetSystem = false, false
    assert(not view.available())
    stock_entry.properties.useMiniWidgetSystem = true
    Menus[2] = {name='MapMenu', shown=true}
    assert(not view.available())
    Menus[2] = nil
    View.frames[3] = 13
    assert(not view.available())
    View.frames[3] = nil
    assert(view.show({shield=4,maxshield=2366}, {shield=30}, function() shown = shown + 1 end, function() end))
    callbacks.created({4})
    assert(view.available() and shown == 2 and View.frames[2] == 5)
    view.hide()
    assert(View.frames[2] == 5 and View.frames[1] == nil and View.currentFrames == 1)
    assert(view.show({shield=4,maxshield=2366}, {shield=30}, function() shown = shown + 1 end, function() end))
    table.insert(View.menus, {id='helptext', numframes=1, framedescriptors={[1]='help'}, frames={9}, layers={[1]=1}})
    View.frames[1], View.currentFrames = 9, 3
    assert(not view.available())
    view.hide()
    assert(View.frames[1] == 9 and View.frames[2] == 5 and View.currentFrames == 2 and unregistered == 3)
end
