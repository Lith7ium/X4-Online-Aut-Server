"""Offline checks behind reports/AUTHORITY-WINDOWS-MENU-FLEET-TRADE-REVIEW-20261215.md.

Both tests describe today's behaviour, not a wanted one. They pass while the problem they describe is present.
"""
from pathlib import Path
import socket
import time
import unittest

from authority.company_fleet_source import CompanyFleetSource

ROOT = Path(__file__).resolve().parents[1]
EPOCH = 'ab' * 16


def fleet_frame(lease, serial):
    order_id = lease[:24] + f'{serial:08x}'
    return f'F|{lease}|ORDER|{order_id}|7354|WRN-302|cluster_01_sector001_macro|1|0|2|append'.encode('ascii')


class FleetOrdersAfterUiRestart(unittest.TestCase):
    def setUp(self):
        self.source = CompanyFleetSource(version=2)
        self.settings = self.source.configure(EPOCH)
        self.source.bind_validator(lambda peer: True)   # stands in for WindowsMotionPeer: every sender is X4
        self.sockets = []

    def tearDown(self):
        for item in self.sockets:
            item.close()
        self.source.close()

    def game_socket(self):
        # As net.c net_open: a new connected UDP socket with an OS-chosen local port.
        item = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        item.connect(('127.0.0.1', self.settings['port']))
        self.sockets.append(item)
        return item

    def offered(self, receipt=None):
        deadline = time.monotonic() + 1
        while True:
            order = self.source.exchange(receipt)
            receipt = None
            if order is not None or time.monotonic() >= deadline:
                return order
            time.sleep(.01)

    def finish(self, order):
        self.assertIsNone(self.source.exchange({**order, 'outcome': 'accepted'}))

    def test_orders_from_a_restarted_ui_are_dropped(self):
        lease = self.settings['lease']
        first_ui = self.game_socket()
        first_ui.send(fleet_frame(lease, 1))
        first = self.offered()
        self.assertEqual(first['order_id'], lease[:24] + '00000001')
        self.finish(first)

        # company_fleet_source.lua restarts serial at 0 in a fresh Lua state and opens a new socket.
        restarted_ui = self.game_socket()
        restarted_ui.send(fleet_frame(lease, 1))
        self.assertIsNone(self.offered())
        restarted_ui.send(fleet_frame(lease, 2))   # even a higher serial: the first sender stays pinned
        self.assertIsNone(self.offered())

        # Control: the first socket can still place its next order.
        first_ui.send(fleet_frame(lease, 2))
        self.assertEqual(self.offered()['order_id'], lease[:24] + '00000002')


TICKET = '''{world_epoch='epoch_1',connection_handle=1,baseline_id=1,load_generation=1,
 checkpoint_id='checkpoint-'..('0'):rep(32),sha256=('a'):rep(64),attempt_id=('b'):rep(32),slot='save_009'}'''

SETUP = '''
loads, logs, update = {}, {}, nil
package.loaded.ffi = {cdef=function() end, C={GetSaveFolderPath=function() return 'C:/X4/45841/save' end},
  os='Windows', string=function(value) return value end}
X4LAN_CONFIG = {authority_download_load=true, test_profile='45841', authority_load_save_path='C:/X4/45841/save',
  authority_ticket=TICKET}
X4LAN_AUTHORITY_X4_CLIENT_LOAD_ENGINE = {new=function() return {
  in_startmenu=function() return true end, save_available=function() return true end,
  load=function(slot) loads[#loads+1]=slot end, player_valid=function() return false end,
  is_paused=function() return false end, pause=function() end, refresh=function() end} end}
function DebugError(text) logs[#logs+1]=text end
function SetScript(name, callback) update=callback end
'''.replace('TICKET', TICKET)


class FreshUiAtTitle(unittest.TestCase):
    def test_a_fresh_ui_at_the_start_menu_reloads_the_join_save(self):
        from lupa.luajit21 import LuaRuntime

        lua = LuaRuntime()
        lua.execute(SETUP)
        lua.execute((ROOT / 'src/authority/lua/client_load_barrier.lua').read_text(encoding='utf-8'))
        lua.execute((ROOT / 'tools/dev/authority_download_load_probe.lua').read_text(encoding='utf-8'))
        g = lua.globals()
        for _ in range(3):
            g.update()
        self.assertEqual(list(g.loads.values()), ['save_009'])
        self.assertTrue(any('AUTH_DOWNLOAD_LOAD load_requested|' in text for text in g.logs.values()))
        self.assertFalse(any('ERROR' in text for text in g.logs.values()))


if __name__ == '__main__':
    unittest.main()
