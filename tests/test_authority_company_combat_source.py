"""Test the dedicated cockpit combat source without launching X4."""
from contextlib import nullcontext
import json
from pathlib import Path
import select
import socket
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from authority.company_combat_client import CombatExchangeCancelled
from authority.company_combat_source import (COMPANY_GUN_MD, COMPANY_GUN_UI, CompanyCombatSender,
                                               capture_company_combat_log_offset)
from authority.company_combat_frames import BINDING_FIELDS, MAX_BATCH, MAX_COUNTER, encode_frame
from authority.company_cockpit_health import CompanyCockpitHealthBridge


EPOCH = 'a' * 32
READY = f'[=ERROR=] 5.00 [X4LAN] AUTH_COMPANY_GUN_STATUS armed|{EPOCH}|1073\n'
GRANT = {'epoch': EPOCH, 'index': 1073, 'ticket': 'b' * 64,
         'session_epoch': 'c' * 32, 'generation': 'd' * 32}


def contact(sequence, *, epoch=EPOCH, target=1074):
    return f'[=ERROR=] 5.01 [X4LAN] AUTH_COMPANY_GUN {epoch}|1073|{target}|{sequence}\n'


def npc_aim(sequence, *, epoch=EPOCH, shooter=1073, target=943):
    return f'[=ERROR=] 5.00 [X4LAN] AUTH_NPC_AIM {epoch}|{shooter}|{target}|{sequence}\n'


def burst(anchor, count, *, epoch=EPOCH, shooter=1073, target=1074):
    return f'[=ERROR=] 5.2 [X4LAN] AUTH_COMPANY_GUN_PVP_BURST {epoch}|{shooter}|{target}|{anchor}|{count}\n'


def listening_socket():
    sock = socket.socket()
    sock.bind(('127.0.0.1', 0))
    sock.listen(4)
    sock.settimeout(2)
    return sock


def receipt(request):
    return encode_frame({key: request[key] for key in BINDING_FIELDS} | {
        'kind': 'combat_receipts',
        'receipts': [dict(impact, order=impact['id'], status='confirmed', shield=0, hull=1000)
                     for impact in request['impacts']],
    })


class Client:
    def __init__(self, retry=False):
        self.retry = retry
        self.batches = []
        self.deadlines = []
        self.received = threading.Event()
        self.closed = False
        self.last_written_impact_id = 0

    def exchange(self, impacts, *, deadline, cancelled):
        self.batches.append(impacts)
        self.deadlines.append(deadline)
        self.last_written_impact_id = impacts[-1]['id']
        if len(self.batches) == 1 and self.retry:
            raise TimeoutError
        self.received.set()
        return [dict(impact, order=impact['id'], status='confirmed', shield=0, hull=1000)
                for impact in impacts]

    def close(self):
        self.closed = True


class CompanyCombatSourceTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.log = Path(temp.name) / 'engine.log'

    def sender(self, text, client=None, *, identity=None, port=1234, health_bridge=None, pvp_shield_burst=False,
               npc_shield_target=None, sync_npc_shooter=False):
        self.log.write_bytes(text.encode('ascii'))
        info = self.log.lstat()
        context = patch('authority.company_combat_source.CompanyCombatClient', return_value=client) if client else nullcontext()
        with context:
            sender = CompanyCombatSender(self.log, port, GRANT, epoch=EPOCH, index=1073,
                                         log_identity=identity or (info.st_dev, info.st_ino),
                                         health_bridge=health_bridge, pvp_shield_burst=pvp_shield_burst,
                                         npc_shield_target=npc_shield_target, sync_npc_shooter=sync_npc_shooter)
        self.addCleanup(sender.close)
        return sender

    def wait_for_confirmed(self, sender, count):
        deadline = time.monotonic() + 2
        while sender._counts['confirmed'] < count and time.monotonic() < deadline:
            time.sleep(.01)
        self.assertEqual(sender._counts['confirmed'], count)

    def test_same_log_fresh_admission_sends_only_current_contacts(self):
        first = Client()
        previous = self.sender(READY + contact(1, target=1074), first)
        self.wait_for_confirmed(previous, 1)
        previous.close()
        self.assertEqual(first.batches, [[dict(id=1, target_index=1074, amount=26)]])

        info = self.log.lstat()
        identity = (info.st_dev, info.st_ino)
        offset = capture_company_combat_log_offset(self.log, identity)
        self.assertEqual(offset, info.st_size)
        # Native arming and its first contact may occur before the new sender starts.
        with self.log.open('ab') as stream:
            stream.write((READY + contact(1, target=1075)).encode('ascii'))
        second = Client()
        grant = GRANT | {'ticket': 'e' * 64, 'generation': 'f' * 32}
        with patch('authority.company_combat_source.CompanyCombatClient', return_value=second):
            current = CompanyCombatSender(self.log, 1234, grant, epoch=EPOCH, index=1073,
                                          log_identity=identity, log_start_offset=offset)
        self.addCleanup(current.close)
        self.wait_for_confirmed(current, 1)
        self.assertIsNone(current.close()['failure'])
        self.assertEqual(second.batches, [[dict(id=1, target_index=1075, amount=26)]])

    def test_log_offset_requires_matching_identity_and_complete_line(self):
        self.log.write_bytes(b'partial')
        info = self.log.lstat()
        identity = (info.st_dev, info.st_ino)
        with self.assertRaisesRegex(ValueError, 'line boundary'):
            capture_company_combat_log_offset(self.log, identity)
        with self.assertRaisesRegex(ValueError, 'invalid Company combat source log'):
            capture_company_combat_log_offset(self.log, (info.st_dev, info.st_ino + 1))

    def test_log_offset_rechecked_after_truncation(self):
        self.log.write_bytes(READY.encode('ascii'))
        info = self.log.lstat()
        identity = (info.st_dev, info.st_ino)
        offset = capture_company_combat_log_offset(self.log, identity)
        self.log.write_bytes(b'')
        client = Client()
        with patch('authority.company_combat_source.CompanyCombatClient', return_value=client):
            sender = CompanyCombatSender(self.log, 1234, GRANT, epoch=EPOCH, index=1073,
                                         log_identity=identity, log_start_offset=offset)
        sender._thread.join(2)
        self.assertEqual(sender.close()['failure'], 'source_unavailable')
        self.assertEqual(client.batches, [])

    def test_incremental_log_and_exact_retry_on_dedicated_worker(self):
        client = Client(retry=True)
        row = contact(1)
        sender = self.sender(READY + 'weapon_fired and lastattacker are unrelated\n' + row[:-1], client)
        with self.log.open('ab') as stream:
            stream.write(b'\n')
        self.assertTrue(client.received.wait(3))
        result = sender.close()
        self.assertEqual(client.batches, [[{'id': 1, 'target_index': 1074, 'amount': 26}]] * 2)
        self.assertIs(client.batches[0], client.batches[1])
        self.assertEqual(client.deadlines[0], client.deadlines[1])
        self.assertEqual((result['observed'], result['confirmed'], result['retries'], result['failure']), (1, 1, 1, None))
        self.assertTrue(client.closed)
        self.assertNotIn('shield_bursts', result)

    def test_inferred_shield_debit_needs_opt_in_and_matching_latest_direct_bolt(self):
        def debit(target, counter, anchor):
            return f'[=ERROR=] 5.2 [X4LAN] AUTH_COMPANY_GUN_PVP {EPOCH}|1073|{target}|{counter}|{anchor}\n'

        pulse = contact(1).rstrip() + '|weapon_gen_s_laser_01_mk1_macro\n'
        for enabled, contacts in ((False, contact(1) + debit(1074, 2, 1)),
                                  (True, debit(1074, 1, 0)),
                                  (True, pulse + debit(1074, 2, 1)),
                                  (True, contact(1) + debit(1075, 2, 1)),
                                  (True, contact(1) + contact(2) + debit(1074, 3, 1))):
            with self.subTest(enabled=enabled, contacts=contacts):
                client = Client()
                sender = self.sender(READY + contacts, client, pvp_shield_burst=enabled)
                sender._thread.join(2)
                self.assertEqual(sender.close()['failure'], 'source_unavailable')
                self.assertFalse(any('pvp_anchor' in hit for batch in client.batches for hit in batch))

    def test_npc_aim_never_interrupts_negotiation_or_changes_hit_numbering_and_retries(self):
        client = Client(retry=True)
        client.npc_tail_negotiation = {'outcome': 'provider_reply', 'elapsed_s': .08}
        client.report_npc_aim = Mock(side_effect=[True, False, OSError(), True])
        interruptions = []

        def probe(target_index, *, cancelled):
            interruptions.append(cancelled())
            with self.log.open('ab') as stream:
                stream.write((contact(1, target=943) + npc_aim(9) + burst(1, 2, target=943)).encode('ascii'))
            interruptions.append(cancelled())
            return 32

        client.negotiate_npc_tail = probe
        ignored = (npc_aim(99, epoch='f' * 32) + npc_aim(99, shooter=1074) + npc_aim(99, target=944)
                   + npc_aim(MAX_COUNTER + 1) + npc_aim('invalid'))
        rows = npc_aim(99) + READY + ignored + npc_aim(2) + npc_aim(4) + npc_aim(4) + npc_aim(3) + npc_aim(7)
        sender = self.sender(rows, client, pvp_shield_burst=True, npc_shield_target=943, sync_npc_shooter=True)
        self.wait_for_confirmed(sender, 3)
        self.assertEqual(sender.npc_receipt_reader(GRANT, 943)(), 3)
        result = sender.close()
        self.assertEqual(interruptions, [False, True])
        self.assertEqual([call.args for call in client.report_npc_aim.call_args_list],
                         [(943, 2), (943, 4), (943, 7), (943, 9)])
        self.assertEqual((result['npc_aim_sent'], result['npc_aim_dropped'], result['npc_aim_ignored']), (2, 2, 8))
        self.assertEqual((result['observed'], result['retries'], result['failure']), (3, 1, None))
        self.assertEqual([[hit['id'] for hit in batch] for batch in client.batches], [[1], [1], [2, 3]])

    def test_npc_aim_ignored_without_shooter_sync_even_with_a_configured_target(self):
        client = Client()
        client.negotiate_npc_tail = Mock(return_value=32)
        client.npc_tail_negotiation = {'outcome': 'provider_reply', 'elapsed_s': .08}
        client.report_npc_aim = Mock()
        sender = self.sender(READY + npc_aim(1) + contact(1, target=943), client,
                             pvp_shield_burst=True, npc_shield_target=943)
        self.wait_for_confirmed(sender, 1)
        result = sender.close()
        client.report_npc_aim.assert_not_called()
        self.assertNotIn('npc_aim_sent', result)
        self.assertIsNone(result['failure'])

    def test_shooter_sync_rejects_an_unrelated_log_entry_before_sending(self):
        client = Client()
        client.negotiate_npc_tail = Mock(return_value=32)
        client.npc_tail_negotiation = {'outcome': 'provider_reply', 'elapsed_s': .08}
        sender = self.sender(READY + contact(1, target=944), client, pvp_shield_burst=True,
                             npc_shield_target=943, sync_npc_shooter=True)
        sender._thread.join(2)
        self.assertEqual(sender.close()['failure'], 'source_unavailable')
        self.assertEqual(client.batches, [])

    def test_shooter_sync_cannot_skip_a_missing_confirmation(self):
        for status in ('unknown', 'rejected'):
            with self.subTest(status=status):
                client = Client()
                client.negotiate_npc_tail = Mock(return_value=32)
                client.npc_tail_negotiation = {'outcome': 'provider_reply', 'elapsed_s': .08}
                exchange = client.exchange

                def incomplete(*args, **kwargs):
                    receipts = exchange(*args, **kwargs)
                    for item in receipts:
                        if item['id'] == 2:
                            item.update(status=status, shield=None, hull=None)
                    return receipts

                client.exchange = incomplete
                sender = self.sender(READY + contact(1, target=943) + burst(1, 2, target=943), client,
                                     pvp_shield_burst=True, npc_shield_target=943, sync_npc_shooter=True)
                self.wait_for_confirmed(sender, 2)
                self.assertIsNone(sender.npc_receipt_reader(GRANT, 943)())
                self.assertIsNone(sender.close()['failure'])

    def test_isolated_npc_sends_direct_hit_then_uses_negotiated_tail_limit(self):
        for count, limit, sizes in ((35, 63, [1, 35]), (63, 63, [1, 63]), (35, 32, [1, 32, 3])):
            with self.subTest(count=count, limit=limit):
                client = Client()
                client.negotiate_npc_tail = Mock(return_value=limit)
                client.npc_tail_negotiation = {'outcome': 'provider_reply', 'elapsed_s': .08}
                sender = self.sender(READY + contact(1, target=943) + burst(1, count, target=943),
                                     client, pvp_shield_burst=True, npc_shield_target=943, sync_npc_shooter=True)
                progress = sender.npc_receipt_reader(GRANT, 943)
                with self.assertRaises(ValueError):
                    sender.npc_receipt_reader(dict(GRANT, generation='e' * 32), 943)
                with self.assertRaises(ValueError):
                    sender.npc_receipt_reader(GRANT, 944)
                self.wait_for_confirmed(sender, count + 1)
                self.assertEqual(progress(), count + 1)
                result = sender.close()
                self.assertIsNone(progress())
                self.assertEqual([len(batch) for batch in client.batches], sizes)
                hits = [hit for batch in client.batches for hit in batch]
                self.assertEqual([hit['id'] for hit in hits], list(range(1, count + 2)))
                self.assertNotIn('pvp_anchor', hits[0])
                self.assertTrue(all(hit['pvp_anchor'] == 1 and hit['target_index'] == 943 for hit in hits[1:]))
                self.assertEqual(result['inferred_confirmed'], count)
                self.assertEqual(result['npc_tail_limit'], limit)
                self.assertEqual(client.negotiate_npc_tail.call_args.args, (943,))

    def test_new_shot_interrupts_capability_check_and_retains_all_complete_rows(self):
        client = Client()
        client.npc_tail_negotiation = {'outcome': 'cancelled', 'elapsed_s': .1}
        def probe(target_index, *, cancelled):
            self.assertEqual(target_index, 943)
            self.assertFalse(cancelled())  # The arming status alone permits negotiation.
            with self.log.open('ab') as stream:
                stream.write((contact(1, target=943) + burst(1, 35, target=943)).encode('ascii'))
            self.assertTrue(cancelled())
            raise CombatExchangeCancelled
        client.negotiate_npc_tail = probe
        sender = self.sender(READY, client, pvp_shield_burst=True, npc_shield_target=943)
        self.wait_for_confirmed(sender, 36)
        result = sender.close()
        self.assertTrue(result['armed'])
        self.assertEqual(result['npc_tail_limit'], 32)
        self.assertEqual(result['npc_tail_negotiation']['outcome'], 'cancelled')
        self.assertEqual([len(batch) for batch in client.batches], [1, 32, 3])
        self.assertEqual([hit['id'] for batch in client.batches for hit in batch], list(range(1, 37)))

    def test_compact_burst_expands_to_existing_receipts_and_bounded_batches(self):
        for count, sizes in ((1, [2]), (48, [32, 17]), (63, [32, 32])):
            with self.subTest(count=count):
                client = Client()
                sender = self.sender(READY + contact(1) + burst(1, count), client,
                                     pvp_shield_burst=True)
                self.wait_for_confirmed(sender, count + 1)
                result = sender.close()
                self.assertEqual([len(batch) for batch in client.batches], sizes)
                self.assertEqual([hit for batch in client.batches for hit in batch], [
                    dict(id=1, target_index=1074, amount=26),
                    *(dict(id=i, target_index=1074, amount=26, pvp_anchor=1)
                      for i in range(2, count + 2)),
                ])
                self.assertEqual((result['inferred_observed'], result['inferred_confirmed'],
                                  result['failure']), (count, count, None))
                history = result['shield_bursts']
                self.assertEqual((history['generation'], history['shooter_index'], history['omitted']),
                                 (GRANT['generation'], 1073, 0))
                summary, = history['recent']
                self.assertEqual((summary['anchor_id'], summary['last_observed_id'], summary['confirmed'],
                                  summary['first_server_order']), (1, count + 1, count + 1, 1))
                self.assertEqual(summary['last_receipt'], result['last_confirmed_receipt'])
                self.assertEqual(summary['direct_to_extras_seconds'], 0)
                self.assertGreaterEqual(summary['direct_to_last_receipt_seconds'], 0)

    def test_burst_remembers_earlier_direct_receipt_and_distinguishes_later_outcomes(self):
        with listening_socket() as listener:
            sender = self.sender(READY + contact(1), port=listener.getsockname()[1], pvp_shield_burst=True)
            connection, _ = listener.accept()
            with connection, connection.makefile('rb') as stream:
                connection.settimeout(2)
                direct = json.loads(stream.readline())
                reply = json.loads(receipt(direct))
                reply['receipts'][0]['order'] = 7
                connection.sendall(encode_frame(reply))
                self.wait_for_confirmed(sender, 1)
                with self.log.open('a', encoding='ascii') as log:
                    for sequence in (2, 3):
                        log.write(f'[=ERROR=] 5.2 [X4LAN] AUTH_COMPANY_GUN_PVP {EPOCH}|1073|1074|{sequence}|1\n')
                    log.write(contact(4, target=1075) + burst(4, 1, target=1075))
                request = json.loads(stream.readline())
                reply = json.loads(receipt(request))
                for item, status, order in zip(reply['receipts'], ('rejected', 'unknown', 'confirmed', 'confirmed'),
                                               (10, 11, 12, 14), strict=True):
                    item.update(order=order, status=status)
                    if status != 'confirmed':
                        item.update(shield=None, hull=None)
                connection.sendall(encode_frame(reply))
                self.wait_for_confirmed(sender, 3)
                result = sender.close()
        first, second = result['shield_bursts']['recent']
        self.assertEqual((first['anchor_id'], first['target_index'], first['last_observed_id'],
                          first['first_server_order'], first['confirmed'], first['rejected'], first['unknown']),
                         (1, 1074, 3, 7, 1, 1, 1))
        self.assertEqual(first['last_receipt'], reply['receipts'][1])
        self.assertNotIn('direct_to_extras_seconds', first)
        self.assertNotIn('direct_to_last_receipt_seconds', first)
        self.assertEqual((second['anchor_id'], second['target_index'], second['first_server_order'],
                          second['confirmed'], second['last_receipt']), (4, 1075, 12, 2, reply['receipts'][3]))
        second['last_receipt'].clear()
        self.assertEqual(sender.close()['shield_bursts']['recent'][1]['last_receipt'], reply['receipts'][3])

    def test_burst_history_evicts_old_entries_and_counts_a_retried_frame_once(self):
        client = Client(retry=True)
        rows = [contact(anchor) + burst(anchor, 1) for anchor in range(1, 66, 2)]
        sender = self.sender(READY + ''.join(rows), client, pvp_shield_burst=True)
        self.wait_for_confirmed(sender, 66)
        result = sender.close()
        history = result['shield_bursts']
        self.assertEqual((result['retries'], history['omitted']), (1, 1))
        self.assertEqual([row['anchor_id'] for row in history['recent']], list(range(3, 66, 2)))
        self.assertTrue(all(row['confirmed'] == 2 for row in history['recent']))
        self.assertTrue(all(row['direct_to_extras_seconds'] == 0 for row in history['recent']))
        self.assertTrue(all(row['direct_to_last_receipt_seconds'] >= 0 for row in history['recent']))

    def test_compact_burst_rejects_bad_binding_counts_and_mixed_same_anchor_rows(self):
        direct = contact(1)
        legacy = f'[=ERROR=] 5.2 [X4LAN] AUTH_COMPANY_GUN_PVP {EPOCH}|1073|1074|'
        pulse = direct.rstrip() + '|weapon_gen_s_laser_01_mk1_macro\n'
        invalid = (
            (False, direct + burst(1, 1)),
            (True, burst(1, 1)),
            (True, pulse + burst(1, 1)),
            (True, direct + burst(1, 0)),
            (True, direct + burst(1, 64)),
            (True, direct + burst(1, '01')),
            (True, direct + burst(1, 1, epoch='b' * 32)),
            (True, direct + burst(1, 1, shooter=1075)),
            (True, direct + burst(1, 1, target=1075)),
            (True, direct + contact(2) + burst(1, 1)),
            (True, direct + burst(1, 1) * 2),
            (True, direct + legacy + '2|1\n' + burst(1, 1)),
            (True, direct + burst(1, 1) + legacy + '3|1\n'),
        )
        for enabled, rows in invalid:
            with self.subTest(enabled=enabled, rows=rows):
                client = Client()
                sender = self.sender(READY + rows, client, pvp_shield_burst=enabled)
                sender._thread.join(2)
                self.assertEqual(sender.close()['failure'], 'source_unavailable')
                self.assertEqual(client.batches, [])

    def test_compact_burst_checks_last_impact_id_before_expanding(self):
        sender = self.sender(READY, Client(), pvp_shield_burst=True)
        sender.close()
        anchor = MAX_COUNTER - 1
        sender._counts.update(armed=True, observed=anchor - 1)
        sender._parse_impacts(contact(anchor).strip().encode('ascii'))
        with self.assertRaises(ValueError):
            sender._parse_impacts(burst(anchor, 2).strip().encode('ascii'))
        self.assertEqual(sender._counts['observed'], anchor)
        self.assertEqual(sender._parse_impacts(burst(anchor, 1).strip().encode('ascii')), [
            dict(id=MAX_COUNTER, target_index=1074, amount=26, pvp_anchor=anchor),
        ])

    def test_stale_replayed_and_malformed_rows_fail_closed(self):
        for log in (contact(1), READY + contact(1, epoch='b' * 32), READY + contact(1, target=1073),
                    READY + contact(1) * 2, READY + contact(3),
                    READY + contact(1).rstrip() + '|36\n',
                    READY + contact(1).rstrip() + '|weapon_gen_s_laser_01_mk2_macro\n'):
            with self.subTest(log=log[:50]):
                client = Client()
                sender = self.sender(log, client)
                sender._thread.join(2)
                self.assertEqual(sender.close()['failure'], 'source_unavailable')
                self.assertEqual(client.batches, [])

    def test_one_read_flushes_more_than_two_batches_and_preserves_partial_row(self):
        client = Client()
        partial = contact(70)
        sender = self.sender(READY + ''.join(contact(n) for n in range(1, 70)) + partial[:-1], client)
        self.wait_for_confirmed(sender, 69)
        self.assertEqual([len(batch) for batch in client.batches], [32, 32, 5])
        with self.log.open('ab') as stream:
            stream.write(b'\n')
        self.wait_for_confirmed(sender, 70)
        self.assertEqual(sender.close()['confirmed'], 70)
        self.assertEqual([impact['id'] for batch in client.batches for impact in batch], list(range(1, 71)))

    def ready_health_bridge(self, clock=lambda: 10, *, preview=False):
        bridge = CompanyCockpitHealthBridge((GRANT['generation'], EPOCH, 1073), clock=clock,
                                           shield_preview_trial=preview)
        bridge.on_clock(3, True)
        bridge.on_sample({'sequence': 1, 'capture_time': clock()})
        return bridge

    def receive_cockpit_write(self, bridge, kind='HEALTH'):
        deadline = time.monotonic() + 1
        messages = []
        while time.monotonic() < deadline:
            bridge.deliver(lambda message: messages.append(message) or True)
            if messages and messages[-1].startswith(kind + '|'):
                return messages[-1].split('|')
            time.sleep(.01)
        self.fail(f'combat worker did not stage a cockpit {kind} message')

    def test_pvp_worker_delivers_a_push_while_the_gun_log_is_idle(self):
        self.check_idle_push(expire_conditional=False)

    def test_idle_push_survives_late_conditional_reply_on_same_stream(self):
        self.check_idle_push(expire_conditional=True)

    def check_idle_push(self, *, expire_conditional):
        now = 10
        bridge = self.ready_health_bridge(clock=lambda: now)
        conditional_finished = threading.Event()
        accept = bridge.accept_reply

        def accept_reply(window, sequence, state, **kwargs):
            accepted = accept(window, sequence, state, **kwargs)
            if sequence == 2:
                conditional_finished.set()
            return accepted

        self.enterContext(patch.object(bridge, 'accept_reply', accept_reply))
        self.enterContext(patch('authority.company_combat_client._HEALTH_TIMEOUT', .35))
        with listening_socket() as listener:
            sender = self.sender(READY, port=listener.getsockname()[1],
                                 health_bridge=bridge, pvp_shield_burst=True)
            peer, _ = listener.accept()
            with peer, peer.makefile('rb') as stream:
                peer.settimeout(1)
                request = json.loads(stream.readline())
                self.assertIs(request['subscribe_damage'], True)
                response = {key: request[key] for key in (*BINDING_FIELDS, 'window', 'sequence')}
                baseline = dict(shield=100, maxshield=100, hull=1000, maxhull=1000)
                peer.sendall(encode_frame(dict(response, kind='combat_health', revision=0, health=baseline)))
                first = self.receive_cockpit_write(bridge)
                bridge.native_result(['HEALTH_RESULT', *first[2:7], 'confirmed', '100', '100', '1000', '1000'])
                push = dict(response, kind='combat_health_update', revision=1, elapsed_ms=0,
                            health=dict(baseline, shield=74))
                if expire_conditional:
                    now = 11
                    bridge.on_sample(dict(sequence=2, capture_time=now))
                    conditional = json.loads(stream.readline())
                    self.assertEqual(conditional['after_revision'], 0)
                    self.assertNotIn('subscribe_damage', conditional)
                    # The cockpit keeps sampling while its pending query expires.
                    for now in (12, 13):
                        bridge.on_sample(dict(sequence=now, capture_time=now))
                    self.assertTrue(conditional_finished.wait(1))
                    late = dict(response, kind='combat_health', sequence=conditional['sequence'],
                                revision=None, health=None)
                    peer.sendall(encode_frame(late))
                peer.sendall(encode_frame(push))
                pushed = self.receive_cockpit_write(bridge)
                self.assertEqual(pushed[-5:], ['74', '100', '1000', '1000', '1'])
                bridge.native_result(['HEALTH_RESULT', *pushed[2:7], 'confirmed', *pushed[9:13]])
                self.assertEqual(bridge.stats()['last_confirmed_readback']['source'], 'damage_update')
                result = sender.close()
                self.assertEqual(result['observed'], 0)
                self.assertEqual(result['damage_updates'], dict(
                    decoded=1, baseline_mismatch=0, outside_lifetime=0,
                    bridge_refused=0, staged=1, bridge_outcome_unreported=0))

    def test_pvp_hit_precedes_redundant_health_poll_while_cockpit_ack_is_pending(self):
        now = 10
        bridge = self.ready_health_bridge(clock=lambda: now)
        due_poll = threading.Event()
        take_request = bridge.take_request

        def observe_request():
            due = now == 11
            request = take_request()
            if due:
                due_poll.set()
            return request

        self.enterContext(patch.object(bridge, 'take_request', observe_request))
        with listening_socket() as listener:
            sender = self.sender(READY, port=listener.getsockname()[1],
                                 health_bridge=bridge, pvp_shield_burst=True)
            peer, _ = listener.accept()
            with peer, peer.makefile('rb') as stream:
                peer.settimeout(1)

                subscription = json.loads(stream.readline())
                self.assertIs(subscription['subscribe_damage'], True)
                response = {key: subscription[key] for key in (*BINDING_FIELDS, 'window', 'sequence')}
                baseline = dict(shield=100, maxshield=100, hull=1000, maxhull=1000)
                peer.sendall(encode_frame(dict(response, kind='combat_health', revision=0, health=baseline)))
                snapshot = self.receive_cockpit_write(bridge)
                self.assertTrue(bridge.awaiting_native_receipt())
                now = 11
                bridge.on_sample(dict(sequence=2, capture_time=now))
                self.assertTrue(due_poll.wait(1))

                with self.log.open('a', encoding='ascii') as log:
                    log.write(contact(1))
                shot = json.loads(stream.readline())
                self.assertEqual(shot['kind'], 'combat_impacts')
                self.assertEqual(shot['impacts'], [dict(id=1, target_index=1074, amount=26)])
                peer.sendall(receipt(shot))
                self.wait_for_confirmed(sender, 1)
                self.assertTrue(bridge.awaiting_native_receipt())

                bridge.native_result(['HEALTH_RESULT', *snapshot[2:7], 'confirmed', *snapshot[9:13]])
                conditional = json.loads(stream.readline())
                self.assertEqual((conditional['kind'], conditional['sequence'], conditional['after_revision']),
                                 ('combat_health_read', 2, 0))
                self.assertNotIn('subscribe_damage', conditional)
                peer.sendall(encode_frame(dict(response, kind='combat_health', sequence=conditional['sequence'],
                                               revision=None, health=None)))
                peer.sendall(encode_frame(dict(response, kind='combat_health_update', revision=2, elapsed_ms=0,
                                               health=dict(baseline, shield=74))))
                pushed = self.receive_cockpit_write(bridge)
                self.assertEqual(pushed[-5:], ['74', '100', '1000', '1000', '2'])
                bridge.native_result(['HEALTH_RESULT', *pushed[2:7], 'confirmed', *pushed[9:13]])
                self.assertEqual(bridge.stats()['last_confirmed_readback']['source'], 'damage_update')
                result = sender.close()
                self.assertEqual((result['confirmed'], result['retries'], result['failure']), (1, 0, None))
                self.assertEqual(result['damage_updates']['staged'], 1)

    def test_pvp_worker_keeps_subscription_when_a_contact_arrives_during_a_read(self):
        bridge = self.ready_health_bridge()
        with listening_socket() as listener:
            sender = self.sender(READY, port=listener.getsockname()[1],
                                 health_bridge=bridge, pvp_shield_burst=True)
            peer, _ = listener.accept()
            with peer, peer.makefile('rb') as stream:
                peer.settimeout(1)
                request = json.loads(stream.readline())
                self.assertIs(request['subscribe_damage'], True)
                response = {key: request[key] for key in (*BINDING_FIELDS, 'window', 'sequence')}
                baseline = dict(shield=100, maxshield=100, hull=1000, maxhull=1000)
                with self.log.open('a', encoding='ascii') as log:
                    log.write(contact(1))
                self.assertFalse(select.select([peer, listener], [], [], .2)[0])
                peer.sendall(encode_frame(dict(response, kind='combat_health', revision=0, health=baseline)))
                outgoing = json.loads(stream.readline())
                self.assertEqual(outgoing['kind'], 'combat_impacts')
                self.assertEqual(outgoing['impacts'], [dict(id=1, target_index=1074, amount=26)])
                peer.sendall(receipt(outgoing))
                self.wait_for_confirmed(sender, 1)
                self.assertEqual(sender._client._damage_baseline[:2], (3, 1))
                self.assertEqual(sender.close()['retries'], 0)

    @patch('authority.company_cockpit_health._NATIVE_REFRESH_INTERVAL', 2)
    def test_new_contact_can_follow_a_renewal_before_the_health_reply(self):
        now = 10
        bridge = self.ready_health_bridge(clock=lambda: now, preview=True)
        with listening_socket() as listener:
            sender = self.sender(READY, port=listener.getsockname()[1],
                                 health_bridge=bridge, pvp_shield_burst=True)
            peer, _ = listener.accept()
            with peer, peer.makefile('rb') as stream:
                peer.settimeout(1)
                initial = json.loads(stream.readline())
                binding = {key: initial[key] for key in (*BINDING_FIELDS, 'window')}
                baseline = dict(shield=100, maxshield=100, hull=1000, maxhull=1000)
                peer.sendall(encode_frame(binding | dict(kind='combat_health', sequence=initial['sequence'],
                                                         revision=0, health=baseline)))
                snapshot = self.receive_cockpit_write(bridge)
                bridge.native_result(['HEALTH_RESULT', *snapshot[2:7], 'confirmed', *snapshot[9:13]])
                now = 11
                bridge.on_sample(dict(sequence=2, capture_time=now))
                renewal = json.loads(stream.readline())
                self.assertIs(renewal['subscribe_damage'], True)

                with self.log.open('a', encoding='ascii') as log:
                    log.write(contact(1).rstrip('\n'))
                    log.flush()
                    self.assertFalse(select.select([peer, listener], [], [], .12)[0])
                    log.write('\n')
                shot = json.loads(stream.readline())
                self.assertEqual(shot['impacts'], [dict(id=1, target_index=1074, amount=26)])
                # The server preempted the renewal. A later hit on our own
                # ship must still arrive on the previous subscription.
                empty = binding | dict(kind='combat_health', sequence=renewal['sequence'], revision=None, health=None)
                preview = binding | dict(kind='combat_shield_preview', subscription_sequence=initial['sequence'],
                                         revision=2, amount=26, elapsed_ms=0)
                peer.sendall(encode_frame(empty) + encode_frame(preview))
                self.assertEqual(self.receive_cockpit_write(bridge, 'SHIELD_PREVIEW')[-2:], ['74', '100'])
                self.assertEqual(bridge.stats()['last_confirmed_readback']['cockpit']['shield'], 100)
                push = binding | dict(kind='combat_health_update', sequence=initial['sequence'],
                                      revision=2, elapsed_ms=0, health=dict(baseline, shield=80))
                peer.sendall(encode_frame(push) + receipt(shot))
                self.wait_for_confirmed(sender, 1)
                self.assertEqual(self.receive_cockpit_write(bridge)[-5:], ['80', '100', '1000', '1000', '2'])
                result = sender.close()
                self.assertEqual((result['confirmed'], result['retries'], result['failure']), (1, 0, None))

    def test_ready_compact_salvo_precedes_health_but_following_salvo_waits(self):
        self.check_compact_salvo_health_order('complete')

    def test_partial_compact_salvo_does_not_delay_or_interrupt_subscribed_read(self):
        self.check_compact_salvo_health_order('partial')

    def test_unrelated_salvo_does_not_take_priority_over_subscribed_read(self):
        self.check_compact_salvo_health_order('unrelated')

    def check_compact_salvo_health_order(self, row_at_receipt):
        now = 10
        bridge = self.ready_health_bridge(clock=lambda: now)
        with listening_socket() as listener:
            sender = self.sender(READY, port=listener.getsockname()[1],
                                 health_bridge=bridge, pvp_shield_burst=True)
            peer, _ = listener.accept()
            with peer, peer.makefile('rb') as stream:
                peer.settimeout(1)

                def read_frame():
                    return json.loads(stream.readline())

                def read_impacts():
                    frame = read_frame()
                    self.assertEqual(frame['kind'], 'combat_impacts')
                    peer.sendall(receipt(frame))
                    return frame['impacts']

                subscription = read_frame()
                self.assertIs(subscription['subscribe_damage'], True)
                binding = {key: subscription[key] for key in (*BINDING_FIELDS, 'window')}
                peer.sendall(encode_frame(binding | dict(
                    kind='combat_health', sequence=subscription['sequence'], revision=0,
                    health=dict(shield=100, maxshield=100, hull=1000, maxhull=1000))))
                with self.log.open('a', encoding='ascii') as log:
                    log.write(contact(1))
                direct = read_frame()
                self.assertEqual(direct['kind'], 'combat_impacts')
                self.assertEqual(direct['impacts'], [dict(id=1, target_index=1074, amount=26)])
                delivered = []
                bridge.deliver(lambda message: delivered.append(message) or True)
                snapshot, = [message.split('|') for message in delivered if message.startswith('HEALTH|')]
                bridge.native_result(['HEALTH_RESULT', *snapshot[2:7], 'confirmed', '100', '100', '1000', '1000'])

                count = 48
                extras = [dict(id=i, target_index=1074, amount=26, pvp_anchor=1)
                          for i in range(2, count + 2)]

                def check_extra_frames():
                    self.assertEqual(read_impacts(), extras[:MAX_BATCH])
                    self.assertEqual(read_impacts(), extras[MAX_BATCH:])

                next_anchor = count + 2 if row_at_receipt == 'complete' else 2
                later_salvo = [dict(id=next_anchor, target_index=1075, amount=26),
                               dict(id=next_anchor + 1, target_index=1075, amount=26, pvp_anchor=next_anchor)]
                now = 11
                bridge.on_sample(dict(sequence=2, capture_time=now))
                with self.log.open('a', encoding='ascii') as log:
                    if row_at_receipt == 'complete':
                        # The ready row can be beyond the next 16 KiB log block.
                        log.write('[=ERROR=] 5.10 unrelated native engine chatter\n' * 500)
                        log.write(burst(1, count))
                    if row_at_receipt == 'partial':
                        log.write(burst(1, count).rstrip('\n'))
                    else:
                        log.write(contact(next_anchor, target=1075) + burst(next_anchor, 1, target=1075))
                peer.sendall(receipt(direct))

                if row_at_receipt == 'complete':
                    check_extra_frames()
                health = read_frame()
                self.assertEqual((health['kind'], health['sequence'], health.get('after_revision')),
                                 ('combat_health_read', 2, 0))
                self.assertNotIn('subscribe_damage', health)
                if row_at_receipt == 'partial':
                    with self.log.open('a', encoding='ascii') as log:
                        log.write('\n')
                    self.assertFalse(select.select([peer, listener], [], [], .15)[0],
                                     'a completed compact row interrupted a subscribed read')
                peer.sendall(encode_frame(binding | dict(
                    kind='combat_health', sequence=health['sequence'], revision=None, health=None)))

                if row_at_receipt == 'partial':
                    check_extra_frames()
                    last_id = count + 1
                else:
                    outgoing = read_impacts()
                    if len(outgoing) == 1:
                        outgoing += read_impacts()
                    self.assertEqual(outgoing, later_salvo)
                    last_id = next_anchor + 1
                self.wait_for_confirmed(sender, last_id)
                result = sender.close()
                self.assertEqual((result['confirmed'], result['retries'], result['failure']), (last_id, 0, None))

    def test_completed_contact_preempts_outstanding_health_without_delivering_stale_reply(self):
        bridge = self.ready_health_bridge()
        with listening_socket() as listener:
            sender = self.sender(READY, port=listener.getsockname()[1], health_bridge=bridge)
            old, _ = listener.accept()
            with old, old.makefile('rb') as stream:
                old.settimeout(1)
                health = json.loads(stream.readline())
                self.assertNotIn('subscribe_damage', health)
                self.assertEqual((health['kind'], health['window'], health['sequence']), ('combat_health_read', 3, 1))
                stale = encode_frame({key: health[key] for key in (*BINDING_FIELDS, 'window', 'sequence')} | {
                    'kind': 'combat_health', 'revision': 0,
                    'health': {'shield': 100, 'maxshield': 100, 'hull': 1000, 'maxhull': 1000},
                })
                old.sendall(stale[:-1])
                with self.log.open('ab') as log:
                    log.write(b'[=ERROR=] 5.01 unrelated native log noise\n')
                    log.write(contact(1).encode('ascii')[:-1])
                self.assertFalse(select.select([old, listener], [], [], .2)[0],
                                 'chatter or a partial contact preempted health')
                self.assertEqual(sender._counts['observed'], 0)

                with self.log.open('ab') as log:
                    log.write(b'\n')
                listener.settimeout(.8)
                fresh, _ = listener.accept()
                with fresh, fresh.makefile('rb') as hits:
                    fresh.settimeout(1)
                    request = json.loads(hits.readline())
                    self.assertEqual(request['kind'], 'combat_impacts')
                    for key in (*BINDING_FIELDS, 'ticket'):
                        self.assertEqual(request[key], health[key])
                    self.assertEqual(request['impacts'], [{'id': 1, 'target_index': 1074, 'amount': 26}])
                    with self.assertRaises(ConnectionResetError):
                        old.recv(1)
                    fresh.sendall(receipt(request))
                    self.wait_for_confirmed(sender, 1)
                    result = sender.close()
        sent = []
        bridge.deliver(lambda message: sent.append(message) or True)
        self.assertFalse(any(message.startswith('HEALTH|') for message in sent))
        self.assertEqual((bridge.stats()['delivered'], bridge.stats()['confirmed']), (0, 0))
        self.assertEqual((result['confirmed'], result['retries'], result['failure']), (1, 0, None))
        self.assertEqual(result['last_confirmed_receipt']['order'], 1)

    def test_next_health_read_finishes_despite_another_contact_after_preemption(self):
        now = 10
        bridge = self.ready_health_bridge(clock=lambda: now)
        with listening_socket() as listener:
            sender = self.sender(READY, port=listener.getsockname()[1], health_bridge=bridge)
            old, _ = listener.accept()
            with old, old.makefile('rb') as stream:
                old.settimeout(1)
                first_read = json.loads(stream.readline())
                self.assertEqual((first_read['kind'], first_read['sequence']), ('combat_health_read', 1))
                with self.log.open('a', encoding='ascii') as log:
                    log.write('unrelated native chatter\n')
                self.assertFalse(select.select([old, listener], [], [], .15)[0],
                                 'unrelated chatter cancelled an outstanding health read')
                with self.log.open('a', encoding='ascii') as log:
                    log.write(contact(1))

                fresh, _ = listener.accept()
                with fresh, fresh.makefile('rb') as stream:
                    fresh.settimeout(1)
                    hit = json.loads(stream.readline())
                    self.assertEqual([row['id'] for row in hit['impacts']], [1])
                    with self.assertRaises(ConnectionResetError):
                        old.recv(1)
                    now = 11
                    bridge.on_sample({'sequence': 2, 'capture_time': now})
                    fresh.sendall(receipt(hit))
                    protected = json.loads(stream.readline())
                    self.assertEqual((protected['kind'], protected['sequence']), ('combat_health_read', 2))
                    with self.log.open('a', encoding='ascii') as log:
                        log.write(contact(2))
                    self.assertFalse(select.select([fresh, listener], [], [], .15)[0],
                                     'a second contact interrupted the protected health read')
                    fresh.sendall(encode_frame({key: protected[key] for key in
                                                (*BINDING_FIELDS, 'window', 'sequence')} | {
                        'kind': 'combat_health', 'revision': 1,
                        'health': {'shield': 75, 'maxshield': 100, 'hull': 1000, 'maxhull': 1000},
                    }))
                    queued_hit = json.loads(stream.readline())
                    self.assertEqual(queued_hit['impacts'], [{'id': 2, 'target_index': 1074, 'amount': 26}])
                    fresh.sendall(receipt(queued_hit))
                    self.wait_for_confirmed(sender, 2)
                    delivered = []
                    bridge.deliver(lambda message: delivered.append(message) or True)
                    self.assertEqual([message.split('|')[5:7] for message in delivered
                                      if message.startswith('HEALTH|')], [['3', '2']])
                    self.assertEqual(bridge.stats()['delivered'], 1)
                    self.assertFalse(select.select([fresh, listener], [], [], .15)[0],
                                     'the waiting hit was sent more than once')
                    result = sender.close()
        self.assertEqual((result['observed'], result['confirmed'], result['retries']), (2, 2, 0))
        self.assertEqual(result['last_confirmed_receipt']['order'], 2)

    def test_already_read_contact_batches_precede_idle_health(self):
        count = MAX_BATCH + 1
        bridge = self.ready_health_bridge()
        with listening_socket() as listener:
            sender = self.sender(READY + ''.join(contact(n) for n in range(1, count + 1)),
                                 port=listener.getsockname()[1], health_bridge=bridge)
            connection, _ = listener.accept()
            with connection, connection.makefile('rb') as stream:
                connection.settimeout(1)
                for ids in (list(range(1, MAX_BATCH + 1)), [count]):
                    request = json.loads(stream.readline())
                    self.assertEqual(request['kind'], 'combat_impacts')
                    self.assertEqual([impact['id'] for impact in request['impacts']], ids)
                    connection.sendall(receipt(request))
                health = json.loads(stream.readline())
                self.assertEqual((health['kind'], health['window'], health['sequence']), ('combat_health_read', 3, 1))
                self.assertEqual(sender.close()['confirmed'], count)

    def test_slow_fragmented_acknowledgement_keeps_the_healthy_connection(self):
        with listening_socket() as listener:
            count = MAX_BATCH + 1
            sender = self.sender(READY + ''.join(contact(n) for n in range(1, count + 1)),
                                 port=listener.getsockname()[1])
            connection, _ = listener.accept()
            with connection, connection.makefile('rb') as stream:
                connection.settimeout(2)
                first = json.loads(stream.readline())
                self.assertEqual([item['id'] for item in first['impacts']], list(range(1, MAX_BATCH + 1)))
                response = receipt(first)
                mid = len(response) // 2
                connection.sendall(response[:mid])
                time.sleep(4.05)  # Longer than all former one-second attempts combined.
                connection.sendall(response[mid:])
                next_request = json.loads(stream.readline())
                self.assertEqual([item['id'] for item in next_request['impacts']], [count])
                connection.sendall(receipt(next_request))
                self.wait_for_confirmed(sender, count)
                result = sender.close()
            self.assertEqual((result['confirmed'], result['retries'], result['failure']), (count, 0, None))
            self.assertEqual(result['last_confirmed_receipt'], dict(
                id=count, target_index=1074, amount=26, order=count, status='confirmed', shield=0, hull=1000))

    def test_disconnected_reply_retries_the_exact_request_on_a_new_socket(self):
        with listening_socket() as listener:
            sender = self.sender(READY + contact(1), port=listener.getsockname()[1])
            first, _ = listener.accept()
            with first, first.makefile('rb') as stream:
                first.settimeout(2)
                request = stream.readline()
                response = receipt(json.loads(request))
                first.sendall(response[:20])
            second, _ = listener.accept()
            with second, second.makefile('rb') as stream:
                second.settimeout(2)
                self.assertEqual(stream.readline(), request)
                second.sendall(response)
                self.wait_for_confirmed(sender, 1)
                result = sender.close()
            self.assertEqual((result['confirmed'], result['retries'], result['failure']), (1, 1, None))
            self.assertEqual((result['written_without_receipt'], result['observed_not_written']), (0, 0))

    def test_close_interrupts_an_outstanding_acknowledgement(self):
        with listening_socket() as listener:
            sender = self.sender(READY + contact(1), port=listener.getsockname()[1])
            connection, _ = listener.accept()
            with connection, connection.makefile('rb') as stream:
                connection.settimeout(2)
                self.assertEqual(json.loads(stream.readline())['impacts'][0]['id'], 1)
                started = time.monotonic()
                result = sender.close()
                self.assertLess(time.monotonic() - started, 1)
                self.assertEqual(connection.recv(1024), b'')
            self.assertEqual((result['confirmed'], result['retries'], result['failure']), (0, 0, None))
            self.assertEqual(result['observed_without_receipt'], 1)
            self.assertNotIn('last_confirmed_receipt', result)

    def test_exit_during_a_split_burst_distinguishes_unwritten_hits_from_missing_receipts(self):
        with listening_socket() as listener:
            sender = self.sender(READY + contact(1) + burst(1, 48), port=listener.getsockname()[1],
                                 pvp_shield_burst=True)
            connection, _ = listener.accept()
            with connection, connection.makefile('rb') as stream:
                connection.settimeout(2)
                impacts = json.loads(stream.readline())['impacts']
                self.assertEqual([impact['id'] for impact in impacts], list(range(1, MAX_BATCH + 1)))
                result = sender.close()
                self.assertEqual(stream.read(), b'')
        self.assertEqual(result['observed_without_receipt'], 49)
        self.assertEqual(result['written_without_receipt'], MAX_BATCH)
        self.assertEqual(result['observed_not_written'], 49 - MAX_BATCH)
        summary, = result['shield_bursts']['recent']
        self.assertEqual((summary['last_observed_id'], summary['confirmed'], summary['last_receipt']),
                         (49, 0, None))
        self.assertNotIn('direct_to_extras_seconds', summary)
        self.assertNotIn('direct_to_last_receipt_seconds', summary)

    def test_compact_burst_timing_waits_for_last_confirmed_receipt(self):
        for status in ('confirmed', 'rejected'):
            with self.subTest(status=status), listening_socket() as listener:
                sender = self.sender(READY + contact(1), port=listener.getsockname()[1],
                                     pvp_shield_burst=True)
                connection, _ = listener.accept()
                with connection, connection.makefile('rb') as stream:
                    connection.settimeout(2)
                    connection.sendall(receipt(json.loads(stream.readline())))
                    self.wait_for_confirmed(sender, 1)
                    with self.log.open('a', encoding='ascii') as log:
                        log.write(burst(1, 48))
                    connection.sendall(receipt(json.loads(stream.readline())))
                    request = json.loads(stream.readline())
                    reply = json.loads(receipt(request))
                    if status == 'rejected':
                        reply['receipts'][0].update(status=status, shield=None, hull=None)
                    connection.sendall(encode_frame(reply))
                    self.wait_for_confirmed(sender, 49 if status == 'confirmed' else 48)
                    summary, = sender.close()['shield_bursts']['recent']
                self.assertEqual(summary['last_receipt']['status'], 'confirmed')
                self.assertEqual(summary['rejected'], status == 'rejected')
                if status == 'confirmed':
                    self.assertGreater(summary['direct_to_extras_seconds'], 0)
                    self.assertGreater(summary['direct_to_last_receipt_seconds'],
                                       summary['direct_to_extras_seconds'])
                else:
                    self.assertNotIn('direct_to_extras_seconds', summary)
                    self.assertNotIn('direct_to_last_receipt_seconds', summary)

    def test_receipt_deadline_expires_without_idle_poll_reconnect(self):
        with listening_socket() as listener, patch('authority.company_combat_source._ACK_TIMEOUT', .25):
            sender = self.sender(READY + contact(1), port=listener.getsockname()[1])
            connection, _ = listener.accept()
            with connection, connection.makefile('rb') as stream:
                connection.settimeout(2)
                self.assertEqual(json.loads(stream.readline())['impacts'][0]['id'], 1)
                self.assertEqual(connection.recv(1024), b'')
            sender._thread.join(1)
            result = sender.close()
            self.assertEqual((result['confirmed'], result['retries'], result['failure']), (0, 0, 'receipt_timeout'))
            self.assertEqual(result['observed_without_receipt'], 1)

    def test_log_replacement_never_rebinds_current_admission(self):
        client = Client()
        sender = self.sender(READY + contact(1), client)
        self.assertTrue(client.received.wait(2))
        replacement = self.log.with_suffix('.new')
        replacement.write_text(READY + contact(2), encoding='ascii')
        try:
            replacement.replace(self.log)
        except PermissionError as error:
            if sys.platform != 'win32' or error.winerror not in (5, 32):
                raise
            # Windows can deny replacement while the collector holds the log open.
            # Confirm it is still tailing the admitted file and ignored the other one.
            replacement.write_text(READY + contact(2) + contact(3), encoding='ascii')
            with self.log.open('a', encoding='ascii') as original:
                original.write(contact(2))
            self.wait_for_confirmed(sender, 2)
            result = sender.close()
            self.assertIsNone(result['failure'])
            self.assertEqual(result['observed'], 2)
            return
        sender._thread.join(2)
        self.assertEqual(sender.close()['failure'], 'source_unavailable')
        self.assertEqual(len(client.batches), 1)

    def test_refuses_log_replaced_before_sender_started(self):
        other = self.log.with_suffix('.old')
        other.touch()
        info = other.lstat()
        client = Client()
        sender = self.sender(READY + contact(1), client, identity=(info.st_dev, info.st_ino))
        sender._thread.join(2)
        self.assertEqual(sender.close()['failure'], 'source_unavailable')
        self.assertEqual(client.batches, [])

    def test_md_has_only_the_direct_attacker_side_stock_callback(self):
        md = ElementTree.parse(ROOT / COMPANY_GUN_MD).getroot()
        contact = md.find(".//cue[@name='Contact']")
        events = [node for node in contact.iter() if node.tag.startswith('event_object')]
        self.assertEqual([(node.tag, node.get('method')) for node in events],
                         [('event_object_attacked_object', 'killmethod.hitbybullet')])
        self.assertEqual(contact.find(".//set_value[@name='$weaponmacro']").attrib['exact'], '@$weapon.macro.id')
        self.assertTrue(contact.find(".//raise_lua_event[@name=\"'X4AuthorityCompanyGunSource.Contact'\"]").attrib['param'].endswith(',$weapon,$weaponmacro]'))
        for field in ('lastattacker', 'event_weapon_fired'):
            self.assertNotIn(field, ElementTree.tostring(contact, encoding='unicode'))
        for field in ('[X4LAN]', 'set_object_hull', 'set_object_shield'):
            self.assertNotIn(field, (ROOT / COMPANY_GUN_MD).read_text())

    def test_lua_reports_only_live_unmodified_stock_primary_and_never_logs_handles(self):
        from lupa.luajit21 import LuaRuntime
        lua = LuaRuntime(unpack_returned_tuples=True)
        lua.execute("""
        local C = {
            IsGamePaused=function() return paused end,
            GetPlayerControlledShipID=function() return 100 end,
            GetPlayerOccupiedShipID=function() return 100 end,
            GetNumUpgradeSlots=function() return 2 end,
            GetUpgradeSlotCurrentComponent=function(_, _, slot) return 199 + slot end,
            GetInstalledWeaponMod=function() return modified end,
            GetWeaponLaunchedMacro=function(gun)
                return gun == 200 and 'bullet_gen_s_gatling_01_mk2_macro' or 'bullet_gen_s_laser_01_mk1_macro'
            end,
        }
        package.loaded.ffi = {
            C=C, cdef=function() end, new=function() return {} end, string=function(x) return x end
        }
        listeners, logs, calls = {}, {}, {}
        X4LAN_CONFIG = {authority_company_gun={epoch=string.rep('a',32), index=1073}}
        function RegisterEvent(event, callback) listeners[event] = callback end
        function AddUITriggeredEvent(_, control) calls[#calls+1]=control return true end
        function DebugError(log) logs[#logs+1]=log end
        ConvertIDTo64Bit = tonumber
        function GetMacroData() return 'weapons' end
        function GetLibraryEntry(_, macro)
            if macro == 'weapon_gen_s_laser_01_mk1_macro' then
                return {hullshielddpshot=pulse_damage or 36, isbeamweapon=beam, shieldonlydpshot=extra_channel}
            end
            return {hullshielddpshot=26}
        end
        seat={controlled_actor=function() return '0x64' end}
        """)
        lua.execute((ROOT / COMPANY_GUN_UI).read_text())
        result = lua.execute("""
        local ready=listeners['X4AuthorityCompanyGunSource.Ready']
        local contact=listeners['X4AuthorityCompanyGunSource.Contact']
        local epoch=X4LAN_CONFIG.authority_company_gun.epoch
        local bolt='|weapon_gen_s_gatling_01_mk2_macro'
        local pulse='|weapon_gen_s_laser_01_mk1_macro'
        local stem=epoch..'|1073|1074|0x64|'
        local exact=stem..'0xc8'..bolt
        local module=X4LAN_COMPANY_GUN_SOURCE
        module.tick(seat)
        contact(nil, exact)
        ready(nil, '1|'..epoch..'|1073')
        modified=true
        contact(nil, exact)
        modified=false
        contact(nil, stem..'0xca'..bolt)  -- not mounted
        contact(nil, stem..'0xc8'..pulse) -- wrong bullet for the reported gun
        contact(nil, stem..'0xc9'..bolt)
        contact(nil, stem..'0xc9') -- legacy rows require the verified Bolt projectile
        contact(nil, stem..'0xc8|')
        contact(nil, stem..'0xc9|weapon_gen_s_laser_01_mk2_macro')
        pulse_damage=35
        contact(nil, stem..'0xc9'..pulse)
        pulse_damage=nil
        beam=true
        contact(nil, stem..'0xc9'..pulse)
        beam=false
        extra_channel=1
        contact(nil, stem..'0xc9'..pulse)
        extra_channel=nil
        paused=true
        contact(nil, exact)
        paused=false
        contact(nil, exact)
        contact(nil, stem..'0xc9'..pulse)
        contact(nil, stem..'0xc8') -- old MD callback for the stock Bolt
        module.tick(nil)
        contact(nil, exact)
        module.tick({controlled_actor=function() return '0x65' end})
        return table.concat(logs,string.char(10)), table.concat(calls,',')
        """)
        logs, calls = result
        self.assertEqual(logs.splitlines(), [
            f'[X4LAN] AUTH_COMPANY_GUN_STATUS armed|{EPOCH}|1073',
            f'[X4LAN] AUTH_COMPANY_GUN {EPOCH}|1073|1074|1',
            f'[X4LAN] AUTH_COMPANY_GUN {EPOCH}|1073|1074|2|weapon_gen_s_laser_01_mk1_macro',
            f'[X4LAN] AUTH_COMPANY_GUN {EPOCH}|1073|1074|3',
            '[X4LAN] AUTH_COMPANY_GUN_STATUS unavailable',
        ])
        self.assertEqual(calls, 'Arm,Disarm')

        lua.execute("""
        X4LAN_CONFIG.authority_company_gun.epoch = string.rep('1', 32)
        listeners, logs, calls = {}, {}, {}
        """)
        lua.execute((ROOT / COMPANY_GUN_UI).read_text())
        logs = lua.execute("""
        local epoch=X4LAN_CONFIG.authority_company_gun.epoch
        local contact=listeners['X4AuthorityCompanyGunSource.Contact']
        local stem=epoch..'|1073|1074|0x64|0xc8'
        X4LAN_COMPANY_GUN_SOURCE.tick(seat)
        listeners['X4AuthorityCompanyGunSource.Ready'](nil, 'legacy:1|'..epoch..'|1073')
        contact(nil, stem)
        contact(nil, 'legacy:1|'..stem)
        return table.concat(logs,string.char(10))
        """)
        numeric_epoch = '1' * 32
        self.assertEqual(logs.splitlines(), [
            f'[X4LAN] AUTH_COMPANY_GUN_STATUS armed|{numeric_epoch}|1073',
            f'[X4LAN] AUTH_COMPANY_GUN {numeric_epoch}|1073|1074|1',
            f'[X4LAN] AUTH_COMPANY_GUN {numeric_epoch}|1073|1074|2',
        ])

        lua.execute("X4LAN_CONFIG=nil; listeners, logs, calls = {}, {}, {}")
        lua.execute((ROOT / COMPANY_GUN_UI).read_text())
        logs, calls = lua.execute("""
        local ready=listeners['X4AuthorityCompanyGunSource.Ready']
        local contact=listeners['X4AuthorityCompanyGunSource.Contact']
        local epoch=string.rep('a',32)
        local old, new=string.rep('b',32), string.rep('c',32)
        local module=X4LAN_COMPANY_GUN_SOURCE
        local first=epoch..'|1073|1074|0x64|0xc8'
        local second=epoch..'|1073|1075|0x64|0xc8'
        module.tick(seat)
        module.bind_session({epoch=epoch,index=1073,shield_burst=true}, old)
        module.tick(seat)
        ready(nil, old..':1|'..epoch..'|1073')
        contact(nil, old..':1|'..first)
        module.stop()
        contact(nil, old..':1|'..first)
        module.clear_session()
        module.bind_session({epoch=epoch,index=1073,shield_burst=true}, new)
        module.tick(seat)
        ready(nil, old..':2|'..epoch..'|1073')
        contact(nil, new..':2|'..second)
        ready(nil, new..':2|'..epoch..'|1073')
        contact(nil, old..':2|'..first)
        contact(nil, new..':1|'..first)
        contact(nil, second)
        contact(nil, new..':2|'..second)
        module.clear_session()
        return table.concat(logs,string.char(10)), table.concat(calls,',')
        """)
        self.assertEqual(logs.splitlines(), [
            f'[X4LAN] AUTH_COMPANY_GUN_STATUS armed|{EPOCH}|1073',
            f'[X4LAN] AUTH_COMPANY_GUN {EPOCH}|1073|1074|1',
            f'[X4LAN] AUTH_COMPANY_GUN_STATUS armed|{EPOCH}|1073',
            f'[X4LAN] AUTH_COMPANY_GUN {EPOCH}|1073|1075|1',
        ])
        self.assertEqual(calls, 'Arm,Disarm,Arm,Disarm')
