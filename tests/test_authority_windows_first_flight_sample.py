"""Client motion source after a late join while docked: does the first flight sample ever start? (offline, Windows)

Runs the real company_motion_source.lua (new_x4) with the real source_motion_sampler.lua (new_x4, including its
docked/docking/stored binding guard). The participant runs every Company source while the helm is held, docked or
not, so purchases work at the dock. X4 functions, the job descriptor reader and UDP are fakes; the reader never
answers, so 'starts' counts descriptor requests, the step before the first SAMPLE3 can be sent.
"""
from pathlib import Path
import unittest

try:
    import lupa.luajit21 as lupa
except ImportError:  # pragma: no cover - depends on the local Python
    lupa = None

ROOT = Path(__file__).resolve().parents[1]
FAILED = '[X4LAN] AUTH_COMPANY_MOTION_SOURCE_FAILED '

HARNESS = r'''
local sampler_source, company_source = ...
return function()
    local w = {docked = true, docking = false, stored = false, paused = false, now = 50, starts = 0,
        packets = {}, faults = {}}
    local SHIP = 0x1234
    local ffi = {cdef = function() end, os = 'Windows', string = function(value) return value end,
        C = {IsGamePaused = function() return w.paused end, IsPlayerValid = function() return true end,
             GetSaveFolderPath = function() return 'C:/profile/save' end}}
    local env = setmetatable({
        require = function(name) assert(name == 'ffi'); return ffi end,
        DebugError = function(text) w.faults[#w.faults + 1] = text end,
        RegisterEvent = function() return true end,
        GetCurRealTime = function() return w.now end,
        GetComponentData = function(id, a, b, c)
            assert(id == SHIP and a == 'isdocked' and b == 'isdocking' and c == 'isinternallystored')
            return w.docked, w.docking, w.stored
        end,
        ConvertStringToLuaID = function(key) return tonumber(key) end,
        ConvertIDTo64Bit = function(id) return id end,
        X4LAN_REPLICA_MOTION_BINDING = {normalize_profile_save_path = function(path) return path end},
        X4LAN_AUTHORITY_JOB_DESCRIPTOR_PROBE = {new_x4 = function()
            return {start = function() w.starts = w.starts + 1; return true end,
                    tick = function() return true end, close = function() return true end}
        end},
    }, {__index = _G})
    env.X4LAN_RESOLVE_STRING = {parse_hex = function(text) return tonumber(text:sub(3), 16) end,
        actor_u64 = function(value) return type(value) == 'number' and value or nil end}
    setfenv(assert(loadstring(sampler_source, '@source_motion_sampler.lua')), env)()
    local company = setfenv(assert(loadstring(company_source, '@company_motion_source.lua')), env)()
    company.arm({controlled_actor = function() return '0x1234' end})
    local udp = {monotonic = function() return w.now end,
        open = function() return {send = function(_, packet) w.packets[#w.packets + 1] = packet; return true end} end}
    local source = company.new_x4({port = 1, lease = ('a'):rep(32), generation = ('b'):rep(32),
        nonce = ('c'):rep(32), index = 7354}, 'C:/profile/save', {epoch = ('ef'):rep(16), issued_count = 8000},
        udp, 'profile')

    function w.start() source:set_running(true) end
    function w.run(seconds)   -- the participant's onUpdate ticks the source every frame
        for _ = 1, math.floor(seconds / 0.1 + 0.5) do w.now = w.now + 0.1; source:tick() end
    end
    return w
end
'''


@unittest.skipUnless(lupa is not None, 'needs lupa')
class FirstFlightSample(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        lua = ROOT / 'src/authority/lua'
        cls.factory = lupa.LuaRuntime().execute(HARNESS, (lua / 'source_motion_sampler.lua').read_text(encoding='utf-8'),
                                                (lua / 'company_motion_source.lua').read_text(encoding='utf-8'))

    def failures(self, world):
        return [text[len(FAILED):] for text in world.faults.values() if text.startswith(FAILED)]

    def packets(self, world):
        return list(world.packets.values())

    def test_free_flight_join_requests_samples_and_recovers_from_a_pause(self):
        world = self.factory()
        world.docked = False
        world.start()
        world.run(0.5)
        self.assertGreaterEqual(world.starts, 1)
        world.paused = True                              # a transient that is handled: GAP, then a fresh baseline
        world.run(0.5)
        self.assertEqual(self.packets(world), ['C|' + 'a' * 32 + '|' + 'b' * 32 + '|GAP'])
        before, world.paused = world.starts, False
        world.run(1)
        self.assertGreater(world.starts, before)
        self.assertEqual(self.failures(world), [])

    def test_late_join_while_docked_fails_registration_for_good(self):
        world = self.factory()
        world.start()
        world.run(140)                                   # ~140 s docked with the helm held
        self.assertEqual(self.failures(world), ['register_dock_values'])
        world.docked = False                             # the pilot undocks and flies
        world.run(30)
        self.assertEqual((world.starts, self.packets(world)), (0, []), 'sampling resumed after undock')

    def test_docking_after_registration_also_stops_sampling_for_good(self):
        world = self.factory()
        world.docked = False
        world.start()
        world.run(0.5)
        self.assertGreaterEqual(world.starts, 1)
        world.docked = True                              # docks again before a sample arrives
        world.run(3)
        self.assertEqual(len(self.failures(world)), 1)
        self.assertTrue(self.failures(world)[0].endswith('_dock_values'), self.failures(world))
        before, world.docked = world.starts, False
        world.run(30)
        self.assertEqual(world.starts, before, 'sampling resumed after the second undock')

    @unittest.expectedFailure   # proposed regression case: remove the decorator once docking is a recoverable gap
    def test_regression_first_request_after_a_docked_late_join(self):
        world = self.factory()
        world.start()
        world.run(140)
        world.docked = False
        world.run(1)
        self.assertEqual(self.failures(world), [])
        self.assertGreaterEqual(world.starts, 1)


if __name__ == '__main__':
    unittest.main()
