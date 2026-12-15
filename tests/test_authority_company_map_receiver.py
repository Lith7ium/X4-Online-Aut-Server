"""Private map delivery using the real local observer and fake X4 menu/MD calls."""
from pathlib import Path
import socket
import unittest
from unittest.mock import patch

from lupa.luajit21 import LuaRuntime

from authority.company_motion_observer import CompanyMotionObserver, MAX_OBSERVER_DATAGRAM
from authority.company_motion_source import CompanyMotionSource

LUA = Path(__file__).resolve().parents[1] / 'src/authority/lua'
EPOCH = 'a' * 32
NONCE = 'b' * 32
PREFIX = 'C|' + 'c' * 32 + '|' + 'd' * 32 + '|'
SECTOR = ('sector_A', '-', '-')
STATION = ('sector_A', 'ABC-123', 'station_macro')


class CompanyMapReceiverTests(unittest.TestCase):
    def setUp(self):
        timer = patch('authority.company_motion_observer.time.monotonic', return_value=10.0)
        self.clock = timer.start()
        self.addCleanup(timer.stop)
        self.sent = []
        self.observer = CompanyMotionObserver((EPOCH, 1), lambda body: self.sent.append(body) or True,
                                              private_map_marker=True, cockpit_playback_slots=1)
        self.observer.bind_views(lambda _: None)
        self.lua = LuaRuntime()
        self.lua.execute((LUA / 'company_map_receiver.lua').read_text())
        self.lua.execute((LUA / 'company_observer_stream.lua').read_text())
        self.state = self.lua.execute('''
            local epoch, nonce, prefix = ...
            local state = {now=10, ready=true, queue={}, calls={}, replies={}, registrations=0}
            function RegisterEvent(name, callback)
                assert(name == 'X4AuthorityCompanyMapReceiver.Result')
                state.callback = callback
                state.registrations = state.registrations + 1
            end
            function UnregisterEvent(name, callback)
                assert(callback == state.callback)
                state.detached = true
            end
            function AddUITriggeredEvent(screen, operation, args)
                assert(screen == 'X4AuthorityCompanyMapReceiver' and operation == 'Apply')
                state.calls[#state.calls + 1] = args
                if state.throw then error('fake dispatch failure') end
            end
            local net = {receive=function() return table.remove(state.queue, 1) end,
                send=function(_, packet)
                    if packet:find('|MAP_RESULT|', 1, true) then
                        state.replies[#state.replies + 1] = packet
                    elseif packet:find('|VIEW|', 1, true) then
                        state.views = (state.views or 0) + 1
                    end
                    return true
                end}
            local reader = {tick=function() end, close=function() end}
            local roster = {set_pilot_roster=function() return true end}
            local stream = X4LAN_COMPANY_OBSERVER_STREAM.new({cockpit=reader,map=reader}, epoch, net,
                prefix, function() return state.now end, nil, roster, nil, nil, nil, true)
            stream:enable_company_knowledge(1, nonce, function() return state.ready end)
            state.close = function() stream:close() end
            state.tick = function(running, contact) stream:tick(running, contact) end
            return state
        ''', EPOCH, NONCE, PREFIX)

    def transfer(self, *messages, prefix=PREFIX, running=True, contact=True):
        self.state.now = self.clock.return_value
        self.state.queue = self.lua.table_from([prefix + msg for msg in messages])
        self.state.tick(running, contact)

    def result(self, number, status, *, suffix='', request=None):
        args = self.state.calls[number]
        payload = '|'.join((request or args.request_id, EPOCH, status, '1', args.sector, args.code, args.macro))
        self.state.callback(None, payload + suffix)

    def counts(self):
        return self.observer.stats()['company_knowledge']

    def test_exact_native_result_lost_datagrams_heartbeat_and_no_positions(self):
        self.observer.set_pilot_roster(())
        self.observer.set_company_knowledge((SECTOR, STATION, SECTOR))
        self.observer.expire()
        roster, packet = self.sent
        self.assertEqual(packet, f'MAP_APPLY|{EPOCH}|1|1|sector_A|-|-')
        self.transfer(roster, packet, packet)
        self.assertEqual(len(self.state.calls), 1)
        self.assertEqual(dict(self.state.calls[1]), dict(request_id=NONCE+'-1', epoch=EPOCH, own=1,
                                                       sector='sector_A', code='-', macro='-'))
        self.result(1, 'APPLIED', request='old-session-1')
        self.assertEqual(len(self.state.replies), 0)
        self.result(1, 'APPLIED')
        self.clock.return_value += .4
        self.observer.expire()
        self.assertEqual(self.sent, [roster, packet])
        self.clock.return_value += .1
        self.observer.expire()
        self.assertEqual(self.sent[-1], packet)
        self.transfer(*self.sent[2:])
        self.assertEqual(len(self.state.calls), 1)
        self.assertEqual(self.state.replies[1], self.state.replies[2])
        self.observer.receive(self.state.replies[2].removeprefix(PREFIX).split('|'))
        self.assertEqual((self.counts()['queued'], self.counts()['applied']), (1, 1))
        self.observer.expire()
        self.assertEqual(self.sent[-1], packet)
        self.clock.return_value += .06
        self.observer.expire()
        station = self.sent[-1]
        self.assertEqual(station, f'MAP_APPLY|{EPOCH}|1|2|sector_A|ABC-123|station_macro')
        self.transfer(station, packet)
        self.result(2, 'KNOWN')
        self.observer.receive(self.state.replies[3].removeprefix(PREFIX).split('|'))
        self.observer.set_company_knowledge([SECTOR, STATION])
        self.assertEqual((self.counts()['queued'], self.counts()['known']), (0, 1))
        self.assertEqual(self.state.registrations, 1)
        self.state.close()
        self.assertTrue(self.state.detached)
        self.result(2, 'APPLIED')
        self.assertEqual(len(self.state.replies), 3)

    def test_malformed_and_unauthorized_do_not_reach_md(self):
        invalid = (('a'*129, '-', '-'), ('', '-', '-'), ('-', '-', '-'), ('a', 'ABC-123', '-'),
                   ('a', '-', 'macro'), ('a', 'AB3-123', 'macro'), ('a', 'ABC-12D', 'macro'),
                   ('a', 'ABC-123', 'macro.extra'), ('a', 'ABc-123', 'x'), ('a', 'ABC-123', 'm'*129))
        for rows in (None, (), [SECTOR]*9, [SECTOR, ('x', 1, '-')], [list(SECTOR)], [STATION + ('42',)],
                     *([SECTOR, row] for row in invalid)):
            self.observer.set_company_knowledge(rows)
        self.assertNotIn('company_knowledge', self.observer.stats())
        self.observer.set_company_knowledge([SECTOR])
        self.observer.expire()
        self.assertFalse(self.sent)
        self.observer.set_pilot_roster(())
        self.observer.expire()
        roster, packet = self.sent
        self.transfer(packet)
        self.transfer(roster)
        self.transfer(packet, prefix=PREFIX.replace('c', 'e'))
        self.transfer(packet.replace(EPOCH, 'e'*32), packet.replace('|1|1|', '|2|1|'), packet+'|0',
                      packet.replace('|1|1|', '|1|01|'))
        for row in invalid:
            self.transfer(f'MAP_APPLY|{EPOCH}|1|1|' + '|'.join(row))
        self.state.ready = False
        self.transfer(packet)
        self.state.ready = True
        self.transfer(packet, contact=False)
        self.clock.return_value += 4
        self.transfer(packet)
        self.transfer(roster, packet, running=False)
        self.assertEqual(self.state.registrations, 0)
        self.assertEqual(len(self.state.calls), 0)
        self.observer.reset_world()
        self.observer.set_company_knowledge([STATION])
        self.clock.return_value += 1
        self.observer.expire()
        self.assertFalse(self.observer.company_knowledge_enabled)
        self.assertEqual(self.sent.count(packet), 1)
        for kwargs in ({}, dict(private_map_marker=True), dict(cockpit_playback_slots=3),
                       dict(private_map_marker=True, cockpit_playback_slots=1, trial_index=2)):
            observer = CompanyMotionObserver((EPOCH, 1), self.fail, **kwargs)
            self.assertFalse(observer.company_knowledge_enabled)
            observer.set_company_knowledge([SECTOR])
            observer.expire()

    def test_refusal_mismatched_target_and_dispatch_failure_are_terminal(self):
        self.observer.set_pilot_roster(())
        self.observer.set_company_knowledge([(f'sector_{i}', '-', '-') for i in range(4)])
        self.transfer(self.sent[0])
        for number, (status, suffix) in enumerate((('REFUSED', ''), ('APPLIED', '|wrong'),
                                                    ('UNCONFIRMED', ''), ('error', '')), 1):
            self.clock.return_value += .1
            self.observer.expire()
            self.state.throw = status == 'error'
            self.transfer(self.sent[-1])
            if not self.state.throw:
                self.result(number, status, suffix=suffix)
            self.observer.receive(self.state.replies[number].removeprefix(PREFIX).split('|'))
        self.assertEqual(self.counts(), dict(queued=0, applied=0, known=0, refused=3, unconfirmed=1, timed_out=0))
        self.clock.return_value += 1
        self.observer.expire()
        self.transfer(*self.sent)
        self.assertGreater(self.state.views, 2)
        self.assertEqual(len(self.state.calls), 4)

    def test_bounded_queue_unanswered_retry_budget_and_stale_ack(self):
        self.observer.set_pilot_roster(())
        for offset in range(0, 4104, 8):
            self.observer.set_company_knowledge([(str(i), '-', '-') for i in range(offset, offset+8)])
        self.assertEqual(self.counts()['queued'], 4096)
        for _ in range(5):
            self.observer.expire()
            self.clock.return_value += .5
        first = f'MAP_APPLY|{EPOCH}|1|1|0|-|-'
        self.assertEqual(self.sent.count(first), 4)
        self.assertEqual(self.counts()['timed_out'], 1)
        self.observer.expire()
        self.observer.receive(f'MAP_RESULT|{EPOCH}|1|1|0|-|-|APPLIED'.split('|'))
        self.observer.receive(f'MAP_RESULT|{EPOCH}|1|2|wrong|-|-|APPLIED'.split('|'))
        self.assertEqual((self.counts()['applied'], self.counts()['refused']), (0, 1))
        self.observer.set_company_knowledge([('4096', '-', '-'), ('2', '-', '-')])
        self.assertEqual(self.counts()['queued'], 4094)
        self.observer.reset_world()
        self.assertEqual((self.counts()['queued'], self.counts()['timed_out']), (0, 1))

    def test_silent_md_is_bounded_and_roster_withdrawal_stops_delivery(self):
        self.observer.set_pilot_roster(())
        self.observer.set_company_knowledge([STATION, SECTOR])
        for _ in range(4):
            self.observer.expire()
            self.transfer(*self.sent[-2:])
            self.clock.return_value += .5
        self.assertEqual(len(self.state.calls), 3)
        self.assertEqual(len(self.state.replies), 1)
        self.observer.receive(self.state.replies[1].removeprefix(PREFIX).split('|'))
        self.assertEqual(self.counts()['unconfirmed'], 1)
        self.observer.set_pilot_roster(None)
        self.clock.return_value += 1
        self.observer.expire()
        self.assertTrue(self.sent[-1].endswith('|-'))
        self.transfer(self.sent[-1], f'MAP_APPLY|{EPOCH}|1|2|sector_A|-|-')
        self.assertEqual(len(self.state.calls), 3)
        self.observer.set_pilot_roster(())
        self.observer.expire()
        self.transfer(*self.sent[-2:])
        self.assertEqual(len(self.state.calls), 4)
        self.state.close()
        self.result(4, 'APPLIED')
        self.assertEqual(len(self.state.replies), 1)

    def test_udp_receipt_requires_verified_peer_and_generation(self):
        source = CompanyMotionSource(cockpit_radar_playback=True, private_map_marker=True)
        self.addCleanup(source.close)
        config = source.configure(EPOCH, 1)
        address = ('127.0.0.1', config['port'])
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as native, \
                socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as other:
            native.connect(address)
            native.settimeout(1)
            validate = lambda peer: peer == native.getsockname()
            observer = source.observe(validate)
            observer.bind_views(lambda _: None)
            native.send(source._prefix() + f'VIEW|cockpit|1|{EPOCH}|-|0|-|-'.encode())
            source.poll(validate)
            observer.set_pilot_roster(())
            observer.set_company_knowledge([('s'*128, 'ABC-123', 'm'*128)])
            source.poll(validate)
            self.assertIn(b'|ROSTER|', native.recv(MAX_OBSERVER_DATAGRAM))
            packet = native.recv(MAX_OBSERVER_DATAGRAM + 1)
            receipt = packet.replace(b'|MAP_APPLY|', b'|MAP_RESULT|') + b'|KNOWN'
            self.assertLessEqual(len(receipt), MAX_OBSERVER_DATAGRAM)
            other.sendto(receipt, address)
            native.send(receipt.replace(config['generation'].encode(), b'x'*32))
            source.poll(validate)
            self.assertEqual(observer.stats()['company_knowledge']['queued'], 1)
            native.send(receipt)
            source.poll(validate)
            self.assertEqual(observer.stats()['company_knowledge']['known'], 1)
