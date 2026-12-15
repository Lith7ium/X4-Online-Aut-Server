"""First real Undock click with the stock X4 9.00 Docked menu while the client holds departure (offline, no X4).

The Undock row, the stock click handler and its permission predicate come from the installed game. They are read into
memory after the existing probe's MD5 check, never copied. They run with the real company_undock_hold.lua (install_x4
and new_ipc). Native calls, the MD lock answers and the server receipts are fakes. Set X4_GAME_DIR to the install.
"""
import os
from pathlib import Path
import unittest

try:
    import lupa.luajit21 as lupa
except ImportError:  # pragma: no cover - depends on the local Python
    lupa = None

import company_stock_undock_click_probe as probe

ROOT = Path(__file__).resolve().parents[1]
GAME = Path(os.environ.get('X4_GAME_DIR', r'C:\Program Files (x86)\Steam\steamapps\common\X4 Foundations'))
NONCE, REQUEST, OLD_REQUEST, EPOCH = 'd' * 32, 'e' * 32, 'c' * 32, 'ef' * 16
BERTH = ('cluster_01_sector001_macro', 'BIM-169', '507326418098681806', 'bay_macro', 'area_macro')

HARNESS = r'''
local row_code, functions, hold_source, nonce, request, epoch, lifecycle = ...
return function(redraw, hidden)
    local w = {packets = {}, native = {}, dispatch = 0, closed = 0, lock = false, clock = 1, draws = 0, now = 100}
    local SHIP, STATION = 0x1234, 0x99
    local cell = {handlers = {}}
    function cell:createButton(properties) self.properties = properties; return self end
    function cell:setText() return self end
    local menu = {name = 'DockedMenu', shown = not hidden, mode = 'docked', currentplayership = SHIP,
        currentcontainer = STATION, frame = {update = function() end}}
    w.menu = menu
    local C = {
        UndockPlayerShip = function(check_only)
            if not check_only and not w.lock then w.dispatch = w.dispatch + 1 end
            return w.lock and 'impossible' or 'granted'
        end,
        GetContextByClass = function(id) return id == SHIP and STATION or 0 end,
    }
    local ffi = {string = function(value) return value end, typeof = function() end, cdef = function() end, C = C}
    local stock_env = {menu = menu, row = {[2] = cell}, C = C, ffi = ffi,
        Color = setmetatable({}, {__index = function(_, key) return key end}),
        Helper = {closeMenu = function() w.closed = w.closed + 1; menu.shown = false end,
            closeMenuAndOpenNewMenu = function() error('unexpected construction path') end},
        GetComponentData = function(id, key) return id == SHIP and key == 'isdocked' end,
        GetLocalizedKeyName = function() return '' end, ReadText = function() return '' end,
        DebugError = function() end, getElapsedTime = function() return w.now end,
        SelectRow = function() end, SelectColumn = function() end,
        getElement = function() end, unregisterForEvent = function() end, UnregisterEvent = function() end}
    setfenv(assert(loadstring(functions, '@installed menu_docked.lua')), stock_env)()
    setfenv(assert(loadstring(lifecycle, '@installed menu_docked.lua')), stock_env)()   -- cleanup, onUpdate
    local stock = menu.buttonUndock

    function menu.display()   -- the stock draw, reduced to the Undock row it binds
        w.draws = w.draws + 1
        menu.frame = {update = function() end}
        w.row()
    end
    local function request_redraw()   -- the candidate under test, not in production code
        if redraw == 'install_unguarded' then
            menu.refresh = stock_env.getElapsedTime() - 1
        elseif menu.shown then
            menu.refresh = menu.refresh or (stock_env.getElapsedTime() - 1)
        end
    end

    local events, change = {}, nil
    local hold_env = setmetatable({
        Menus = {menu}, require = function(name) assert(name == 'ffi'); return ffi end,
        X4LAN_RESOLVE_STRING = {parse_hex = function(text) return tonumber(text:sub(3), 16) end},
        RegisterEvent = function(name, callback) events[name] = callback; return true end,
        AddUITriggeredEvent = function(_, _, args) change = args; w.native[#w.native + 1] = args.action; return true end,
        DebugError = function() end,
    }, {__index = _G})
    local hold = setfenv(assert(loadstring(hold_source, '@company_undock_hold.lua')), hold_env)()
    local install_x4 = hold.install_x4
    hold.install_x4 = function(options)
        w.controller = install_x4(options)
        if redraw == 'install' or redraw == 'install_unguarded' then request_redraw() end
        return w.controller
    end
    local berth = {sector = 'cluster_01_sector001_macro', station_code = 'BIM-169', bay_seed = '507326418098681806',
        bay_macro = 'bay_macro', dockarea_macro = 'area_macro', external = true, occupied_by_ship = true}
    local seat = {controlled_actor = function() return '0x1234' end,
        read_occupied_berth = function(_, reply) reply(berth); return true end}
    local ipc = hold.new_ipc({lease = 'lease', undock_nonce = nonce, undock_request = request, epoch = epoch, index = 7354},
        {send = function(_, packet) w.packets[#w.packets + 1] = packet end},
        function() return w.clock end, function() return true end)

    function w.row()   -- what the stock menu.display() binds when it builds the Undock row
        setfenv(assert(loadstring(row_code, '@installed menu_docked.lua')), stock_env)()
        w.on_screen = cell.handlers.onClick
        return cell.handlers.onClick, cell.properties.bgColor()
    end
    function w.kind() return w.on_screen == stock and 'stock' or (w.on_screen == menu.buttonUndock and 'hook' or 'other') end
    function w.open()   -- the state stock onShowMenu sets for a docked ship, then its draw
        menu.shown, menu.mode, menu.currentplayership, menu.currentcontainer = true, 'docked', SHIP, STATION
        menu.display()
    end
    function w.hide() menu.shown = false; menu.cleanup() end   -- another menu takes over
    function w.update(dt)   -- the UI calls onUpdate only for a shown menu
        w.now = w.now + (dt or 0.1)
        if menu.shown then menu.onUpdate() end
    end
    function w.start() ipc:set_running(true); ipc:tick(seat) end
    function w.tick() ipc:tick(seat); w.clock = w.clock + 0.3; ipc:tick(seat) end
    function w.answer(ok)   -- the MD cue's reply to the last Change; it moves the global lock first
        local action = change.action
        if ok then w.lock = action == 'set' end
        events['X4AuthorityClientUndock.Result'](nil, change.nonce .. '|' .. action .. '|' .. (ok and 'ok' or 'refused'))
        if redraw == 'held' and w.controller:state() == 'held' then request_redraw() end
    end
    function w.receipt(outcome, request, seed)
        ipc:result({'UNDOCK_RESULT', outcome, request, berth.sector, berth.station_code, seed or berth.bay_seed,
            berth.bay_macro, berth.dockarea_macro})
    end
    function w.state() return w.controller:state() end
    return w
end
'''


@unittest.skipUnless(lupa is not None and (GAME / '08.cat').is_file(), 'needs lupa and an installed X4 9.00 (X4_GAME_DIR)')
class StockDockedMenu(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        lines = probe.read_menu(GAME)   # raises unless the installed Docked menu has the probed MD5
        row, functions = '\n'.join(lines[1178:1180]), '\n'.join(lines[1256:1275] + lines[1477:1491])
        lifecycle = '\n'.join(lines[246:268] + lines[1562:1592])   # menu.cleanup and menu.onUpdate
        hold = (ROOT / 'src/authority/lua/company_undock_hold.lua').read_text(encoding='utf-8')
        cls.factory = lupa.LuaRuntime().execute(HARNESS, row, functions, hold, NONCE, REQUEST, EPOCH, lifecycle)

    def packets(self, world):
        return list(world.packets.values())

    def request_sent(self, world):
        self.assertEqual(set(self.packets(world)), {'T|lease|UNDOCK|' + REQUEST + '|' + '|'.join(BERTH)})


@unittest.skipUnless(lupa is not None and (GAME / '08.cat').is_file(), 'needs lupa and an installed X4 9.00 (X4_GAME_DIR)')
class FirstUndockClick(StockDockedMenu):
    def held(self, row_before_install=False):
        world = self.factory()
        early = world.row()[0] if row_before_install else None
        world.start()
        self.assertEqual(list(world.native.values()), ['set'])
        world.answer(True)
        self.assertEqual((world.state(), world.lock), ('held', True))
        return world, early

    def test_row_built_before_the_hook_drops_every_click_until_the_menu_redraws(self):
        world, early = self.held(row_before_install=True)
        self.assertEqual(world.kind(), 'stock')
        for _ in range(3):
            early()
            world.tick()
        self.assertEqual(self.packets(world), [], 'the early row reached the hold')
        self.assertEqual((world.dispatch, world.closed, world.state(), world.lock), (0, 0, 'held', True))

        redrawn, colour = world.row()
        self.assertEqual(colour, 'button_background_inactive')   # the grey button Astra's trial clicked
        self.assertEqual(world.kind(), 'hook')
        redrawn()
        world.tick()
        self.assertEqual(self.packets(world)[0], 'T|lease|UNDOCK|' + REQUEST + '|' + '|'.join(BERTH))

    def test_matching_confirmation_releases_and_replays_stock_once(self):
        world, _ = self.held()
        world.row()[0]()
        world.tick()
        world.receipt('confirmed', REQUEST)
        world.tick()
        self.assertEqual(list(world.native.values()), ['set', 'release'])
        world.answer(True)
        self.assertEqual((world.lock, world.dispatch, world.closed, world.state()), (False, 1, 1, 'consumed'))
        world.answer(True)
        self.assertEqual(world.dispatch, 1)

    def test_stale_and_refused_receipts_keep_departure_held(self):
        world, _ = self.held()
        world.row()[0]()
        world.tick()
        sent = len(self.packets(world))
        world.receipt('confirmed', OLD_REQUEST)          # an earlier admission's request
        world.receipt('confirmed', REQUEST, '999')       # the right request for another bay
        world.tick()
        self.assertGreater(len(self.packets(world)), sent, 'a stale receipt stopped the retries')
        self.assertEqual((list(world.native.values()), world.lock, world.dispatch), (['set'], True, 0))

        world.receipt('refused', REQUEST)
        world.tick()
        sent = len(self.packets(world))
        world.row()[0]()
        world.receipt('confirmed', REQUEST)              # too late: the refusal ended this request
        world.tick()
        self.assertEqual(len(self.packets(world)), sent, 'a click after the refusal sent a new request')
        self.assertEqual((list(world.native.values()), world.lock, world.dispatch, world.state()),
                         (['set'], True, 0, 'pending'))

    def test_a_refused_hold_leaves_an_active_looking_button_that_does_nothing(self):
        world = self.factory()
        world.start()
        world.answer(False)
        self.assertEqual((world.state(), world.lock), ('failed', False))
        click, colour = world.row()
        self.assertEqual(colour, 'button_background_default')
        click()
        world.tick()
        self.assertEqual((self.packets(world), world.dispatch, list(world.native.values())), ([], 0, ['set']))


@unittest.skipUnless(lupa is not None and (GAME / '08.cat').is_file(), 'needs lupa and an installed X4 9.00 (X4_GAME_DIR)')
class RedrawAfterInstall(StockDockedMenu):
    """Candidate, test-only: after install_x4, if the menu is shown, menu.refresh = menu.refresh or getElapsedTime() - 1.

    The stock onUpdate then redraws on its next update. 'held' requests the same redraw only once the MD confirms the
    hold; 'install_unguarded' sets menu.refresh unconditionally.
    """

    def test_pre_existing_row_is_redrawn_once_and_the_first_click_reaches_the_hold(self):
        world = self.factory('install')
        world.open()                                   # stock drew the row before admission
        world.start()
        world.answer(True)
        self.assertEqual((world.draws, world.kind(), world.lock), (1, 'stock', True))
        for _ in range(3):
            world.update()
        self.assertEqual((world.draws, world.kind(), world.dispatch), (2, 'hook', 0))
        world.on_screen()
        world.tick()
        self.request_sent(world)
        world.receipt('confirmed', REQUEST)
        world.tick()
        world.answer(True)
        world.update()
        self.assertEqual((world.dispatch, world.closed, world.state(), world.draws), (1, 1, 'consumed', 2))

    def test_hidden_menu_is_not_redrawn_and_opens_with_the_hook(self):
        world = self.factory('install', True)
        world.start()
        world.answer(True)
        world.update()
        self.assertEqual((world.menu.refresh, world.draws), (None, 0))
        world.open()
        world.update()
        world.update()
        self.assertEqual((world.draws, world.kind()), (1, 'hook'))
        world.on_screen()
        world.tick()
        self.request_sent(world)

        unguarded = self.factory('install_unguarded', True)   # stock cleanup keeps menu.refresh while hidden
        unguarded.start()
        unguarded.answer(True)
        unguarded.open()
        unguarded.update()
        self.assertEqual(unguarded.draws, 2, 'an unguarded request should draw again right after opening')

        closing = self.factory('install')   # shown at install, hidden before the next update
        closing.open()
        closing.start()
        closing.answer(True)
        closing.hide()
        closing.update()
        closing.open()
        closing.update()
        self.assertEqual((closing.draws, closing.kind()), (3, 'hook'))   # one extra draw after reopening

    def test_failed_hold_install_redraw_fails_closed_held_redraw_leaves_the_stock_row(self):
        world = self.factory('install')
        world.open()
        world.start()
        world.answer(False)
        world.update()
        self.assertEqual((world.state(), world.lock, world.draws, world.kind()), ('failed', False, 2, 'hook'))
        world.on_screen()
        world.tick()
        self.assertEqual((self.packets(world), world.dispatch, world.closed), ([], 0, 0))

        late = self.factory('held')
        late.open()
        late.start()
        late.answer(False)
        late.update()
        self.assertEqual((late.draws, late.kind()), (1, 'stock'))
        late.on_screen()
        self.assertEqual((late.dispatch, late.closed, self.packets(late)), (1, 1, []))   # no lock, no server answer

    def test_a_pending_stock_redraw_keeps_its_time(self):
        world = self.factory('install')
        world.open()
        world.menu.refresh = world.now + 0.11          # what stock menu.dropdownMode sets
        pending = world.menu.refresh
        world.start()
        world.answer(True)
        self.assertEqual(world.menu.refresh, pending)
        world.update(0.05)
        self.assertEqual(world.draws, 1)
        world.update(0.1)
        world.update()
        self.assertEqual((world.draws, world.kind()), (2, 'hook'))

        unguarded = self.factory('install_unguarded')
        unguarded.open()
        unguarded.menu.refresh = unguarded.now + 0.11
        unguarded.start()
        unguarded.answer(True)
        unguarded.update(0.05)
        unguarded.update(0.1)
        self.assertEqual(unguarded.draws, 2)   # drawn before the stock delay, and the delayed draw is gone

    def test_redraws_and_repeated_clicks_never_dispatch_twice(self):
        world = self.factory('install')
        world.open()
        world.start()
        world.answer(True)
        world.update()
        world.on_screen()
        world.tick()
        for _ in range(2):                             # stock redraws while the request is pending
            world.menu.refresh = world.now - 1
            world.update()
            world.on_screen()
        world.tick()
        self.request_sent(world)
        world.receipt('confirmed', REQUEST)
        world.tick()
        self.assertEqual(list(world.native.values()), ['set', 'release'])
        world.menu.refresh = world.now - 1             # and once more while the release is in flight
        world.update()
        world.on_screen()
        world.answer(True)
        world.on_screen()
        self.assertEqual((world.dispatch, world.closed, world.state(), world.draws), (1, 1, 'consumed', 5))


if __name__ == '__main__':
    unittest.main()
