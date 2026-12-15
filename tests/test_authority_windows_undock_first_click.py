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
local row_code, functions, hold_source, nonce, request, epoch = ...
return function()
    local w = {packets = {}, native = {}, dispatch = 0, closed = 0, lock = false, clock = 1}
    local SHIP, STATION = 0x1234, 0x99
    local cell = {handlers = {}}
    function cell:createButton(properties) self.properties = properties; return self end
    function cell:setText() return self end
    local menu = {name = 'DockedMenu', shown = true, mode = 'docked', currentplayership = SHIP,
        currentcontainer = STATION, cleanup = function() end}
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
        Helper = {closeMenu = function() w.closed = w.closed + 1 end,
            closeMenuAndOpenNewMenu = function() error('unexpected construction path') end},
        GetComponentData = function(id, key) return id == SHIP and key == 'isdocked' end,
        GetLocalizedKeyName = function() return '' end, ReadText = function() return '' end,
        DebugError = function() end}
    setfenv(assert(loadstring(functions, '@installed menu_docked.lua')), stock_env)()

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
    hold.install_x4 = function(options) w.controller = install_x4(options); return w.controller end
    local berth = {sector = 'cluster_01_sector001_macro', station_code = 'BIM-169', bay_seed = '507326418098681806',
        bay_macro = 'bay_macro', dockarea_macro = 'area_macro', external = true, occupied_by_ship = true}
    local seat = {controlled_actor = function() return '0x1234' end,
        read_occupied_berth = function(_, reply) reply(berth); return true end}
    local ipc = hold.new_ipc({lease = 'lease', undock_nonce = nonce, undock_request = request, epoch = epoch, index = 7354},
        {send = function(_, packet) w.packets[#w.packets + 1] = packet end},
        function() return w.clock end, function() return true end)

    function w.row()   -- what the stock menu.display() binds when it builds the Undock row
        setfenv(assert(loadstring(row_code, '@installed menu_docked.lua')), stock_env)()
        return cell.handlers.onClick, cell.properties.bgColor()
    end
    function w.start() ipc:set_running(true); ipc:tick(seat) end
    function w.tick() ipc:tick(seat); w.clock = w.clock + 0.3; ipc:tick(seat) end
    function w.answer(ok)   -- the MD cue's reply to the last Change; it moves the global lock first
        local action = change.action
        if ok then w.lock = action == 'set' end
        events['X4AuthorityClientUndock.Result'](nil, change.nonce .. '|' .. action .. '|' .. (ok and 'ok' or 'refused'))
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
class FirstUndockClick(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        lines = probe.read_menu(GAME)   # raises unless the installed Docked menu has the probed MD5
        row, functions = '\n'.join(lines[1178:1180]), '\n'.join(lines[1256:1275] + lines[1477:1491])
        hold = (ROOT / 'src/authority/lua/company_undock_hold.lua').read_text(encoding='utf-8')
        cls.factory = lupa.LuaRuntime().execute(HARNESS, row, functions, hold, NONCE, REQUEST, EPOCH)

    def held(self, row_before_install=False):
        world = self.factory()
        early = world.row()[0] if row_before_install else None
        world.start()
        self.assertEqual(list(world.native.values()), ['set'])
        world.answer(True)
        self.assertEqual((world.state(), world.lock), ('held', True))
        return world, early

    def packets(self, world):
        return list(world.packets.values())

    def test_row_built_before_the_hook_drops_every_click_until_the_menu_redraws(self):
        world, early = self.held(row_before_install=True)
        for _ in range(3):
            early()
            world.tick()
        self.assertEqual(self.packets(world), [], 'the early row reached the hold')
        self.assertEqual((world.dispatch, world.closed, world.state(), world.lock), (0, 0, 'held', True))

        redrawn, colour = world.row()
        self.assertEqual(colour, 'button_background_inactive')   # the grey button Astra's trial clicked
        self.assertIsNot(redrawn, early)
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


if __name__ == '__main__':
    unittest.main()
