"""Mailbox freshness and the real process-owned Company motion UDP route."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
import re
import select
import socket
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from authority.company_cockpit_health import CompanyCockpitHealthBridge
from authority.company_motion_source import CompanyMotionSource
from authority.menu_motion import poll_menu_flight

EPOCH, GENERATION = 'b' * 32, 'c' * 32
INDEX = 1074
STATE = dict(shield=0, maxshield=2366, hull=3578, maxhull=3600, revision=0)
ROOT = Path(__file__).resolve().parents[1]


class CompanyCockpitHealthBridgeTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.binding = GENERATION, EPOCH, INDEX

    def bridge(self, binding, *, trace=False):
        return CompanyCockpitHealthBridge(binding, clock=lambda: self.now, trace=trace)

    def test_bound_requests_reject_old_replies_and_use_original_expiration(self):
        bridge = self.bridge(self.binding)
        bridge.on_sample(dict(sequence=1, capture_time=100))
        self.assertIsNone(bridge.take_request())
        bridge.on_clock(3, True)
        bridge.on_sample(dict(sequence=1, capture_time=99.9))
        self.assertIsNone(bridge.take_request())
        bridge.on_sample(dict(sequence=2, capture_time=100))
        with ThreadPoolExecutor(max_workers=1) as worker:
            self.assertEqual(worker.submit(bridge.take_request).result(1), (3, 1, None))
            self.assertIsNone(worker.submit(bridge.take_request).result(1))
            self.assertFalse(worker.submit(bridge.accept_reply, 2, 1, STATE).result(1))
            self.now = 100.9
            self.assertTrue(worker.submit(bridge.accept_reply, 3, 1, STATE).result(1))

        messages = []
        bridge.deliver(lambda message: not messages.append(message))
        fields = messages[1].split('|')
        self.assertEqual(fields[:8], ['HEALTH', '1', GENERATION, EPOCH, str(INDEX), '3', '1', '2'])
        self.assertEqual(list(map(float, fields[8:])), [102, 0, 2366, 3578, 3600, 0])
        self.assertIsNone(bridge.take_request())
        self.now = 102
        bridge.on_sample(dict(sequence=3, capture_time=102))
        self.assertFalse(bridge.accept_reply(3, 1, STATE))
        self.assertEqual(bridge.take_request(), (3, 2, None))
        bridge.on_clock(4, False)
        self.assertFalse(bridge.accept_reply(3, 2, STATE))
        self.assertIsNone(bridge.take_request())
        bridge.on_clock(5, True)
        bridge.on_sample(dict(sequence=4, capture_time=102))
        self.assertEqual(bridge.take_request(), (5, 3, None))

    def _active_bridge(self):
        bridge = self.bridge(self.binding)
        bridge.on_clock(3, True)
        bridge.on_sample(dict(sequence=1, capture_time=self.now))
        self.assertEqual(bridge.take_request(), (3, 1, None))
        self.assertTrue(bridge.accept_reply(3, 1, STATE))
        return bridge

    def _deliver(self, bridge):
        rows = []
        bridge.deliver(lambda message: not rows.append(message))
        return [row.split('|') for row in rows if row.startswith('HEALTH|')]

    def _native_receipt(self, bridge, write, status='confirmed'):
        values = write[9:13] if status == 'confirmed' else []
        bridge.native_result(['HEALTH_RESULT', *write[2:7], status, *values])

    def _confirmed_shield(self, shield=100, *, trial=True):
        bridge = CompanyCockpitHealthBridge(self.binding, clock=lambda: self.now, shield_preview_trial=trial)
        bridge.on_clock(3, True)
        bridge.on_sample(dict(sequence=7, capture_time=self.now))
        window, sequence, _ = bridge.take_request()
        self.assertTrue(bridge.accept_reply(window, sequence, dict(STATE, shield=shield)))
        self._native_receipt(bridge, self._deliver(bridge)[0])
        return bridge

    def _display_messages(self, bridge):
        messages = []
        bridge.deliver(lambda message: not messages.append(message))
        return messages

    def test_preview_changes_only_display_and_accepts_real_correction_in_both_directions(self):
        for final_shield in (70, 85):
            with self.subTest(final_shield=final_shield):
                bridge = self._confirmed_shield()
                self.assertTrue(bridge.accept_shield_preview(3, 1, 8, 26, 1.5))
                self.assertFalse(bridge.accept_shield_preview(3, 1, 8, 26, 1.5))
                self.assertFalse(bridge.accept_shield_preview(3, 1, 9, 26, 1.5))
                self.assertEqual(self._display_messages(bridge), [
                    f'SHIELD_PREVIEW|1|{GENERATION}|{EPOCH}|{INDEX}|3|7|8|101.5|74|2366'])
                self.assertFalse(bridge.awaiting_native_receipt())
                self.assertEqual(self._display_messages(bridge), [])
                self.assertEqual(bridge.stats()['last_confirmed_readback']['cockpit']['shield'], 100)
                self.assertTrue(bridge.accept_update(3, 1, dict(STATE, shield=final_shield, revision=8), 1.5))
                write, = self._deliver(bridge)
                self._native_receipt(bridge, write)
                self.assertEqual(bridge.stats()['last_confirmed_readback']['cockpit']['shield'], final_shield)
                self.assertEqual(self._display_messages(bridge), [
                    f'SHIELD_PREVIEW_CLEAR|1|{GENERATION}|{EPOCH}|{INDEX}|3|8'])

    def test_followups_wait_for_the_exact_direct_readback_and_debit_only_the_group(self):
        for phase in ('ready', 'sent', 'confirmed'):
            with self.subTest(phase=phase):
                self.now = 100
                bridge = self._confirmed_shield(1100)
                self.assertIs(bridge.shield_burst_preview_trial, True)
                self.assertTrue(bridge.accept_shield_preview(3, 1, 8, 26, 1.5))
                self.assertTrue(self._display_messages(bridge)[0].endswith('|1074|2366'))
                # The actual direct hit ended at 1076. Orders 9 and 10 belong to another target.
                self.assertTrue(bridge.accept_update(3, 1, dict(STATE, shield=1076, revision=8), 1.5))
                if phase != 'ready':
                    write, = self._deliver(bridge)
                if phase == 'confirmed':
                    self._native_receipt(bridge, write)
                self.assertTrue(bridge.accept_shield_burst_preview(3, 1, 42, 8, 32, 1.25))
                self.assertFalse(bridge.accept_shield_burst_preview(3, 1, 43, 8, 32, 1.25))
                if phase == 'ready':
                    message, = self._display_messages(bridge)
                    write = message.split('|')
                    self.assertEqual(write[0], 'HEALTH')
                if phase != 'confirmed':
                    self.assertEqual(self._display_messages(bridge), [])
                    self.now += .5
                    self._native_receipt(bridge, write)
                self.assertEqual(self._display_messages(bridge), [
                    f'SHIELD_PREVIEW_CLEAR|1|{GENERATION}|{EPOCH}|{INDEX}|3|8',
                    f'SHIELD_PREVIEW|1|{GENERATION}|{EPOCH}|{INDEX}|3|7|42|101.25|244|2366|8|32'])
                self.assertEqual(bridge.stats()['last_confirmed_readback']['server']['shield'], 1076)
                self.assertFalse(bridge.awaiting_native_receipt())
                self.assertEqual(self._display_messages(bridge), [])
                self.assertTrue(bridge.accept_update(3, 1, dict(STATE, shield=240, revision=42), 1))
                clear, correction = self._display_messages(bridge)
                self.assertEqual(clear, f'SHIELD_PREVIEW_CLEAR|1|{GENERATION}|{EPOCH}|{INDEX}|3|42')
                self._native_receipt(bridge, correction.split('|'))
                self.assertTrue(bridge.accept_shield_burst_preview(3, 1, 43, 42, 1, 1))
                self.assertTrue(self._display_messages(bridge)[0].endswith('|214|2366|42|1'))
                self.assertEqual(bridge.stats()['last_confirmed_readback']['server']['shield'], 240)

    def test_followups_require_a_fresh_matching_base_bounded_orders_and_remaining_shield(self):
        bridge = self._confirmed_shield(trial=False)
        self.assertIs(bridge.shield_burst_preview_trial, False)
        self.assertTrue(bridge.accept_update(3, 1, dict(STATE, shield=74, revision=1), 1))
        self.assertFalse(bridge.accept_shield_burst_preview(3, 1, 2, 1, 1, 1))
        bridge = self._confirmed_shield()
        self.assertFalse(bridge.accept_shield_burst_preview(3, 1, 1, 0, 1, 1))
        self.assertTrue(bridge.accept_update(3, 1, dict(STATE, shield=52, revision=1), 1))
        for args in ((4, 1, 2, 1, 1, 1), (3, 2, 2, 1, 1, 1), (3, 1, 3, 2, 1, 1),
                     (3, 1, 3, 1, 2, 1), (3, 1, 4, 1, 3, 1), (3, 1, 2, 1, True, 1),
                     (3, 1, 2, True, 1, 1), (3, 1, 2.0, 1, 1, 1), (3, 1, 2, 1, 0, 1),
                     (3, 1, 1, 1, 1, 1), (3, 1, 2**53, 1, 1, 1), (3, 1, 2, 1, 1, 0),
                     (3, 1, 2, 1, 1, float('nan')), (3, 1, 2, 1, 1, 3)):
            with self.subTest(args=args):
                self.assertFalse(bridge.accept_shield_burst_preview(*args))
        self.assertTrue(bridge.accept_update(3, 1, dict(STATE, shield=1000, revision=2), 1))
        self._native_receipt(bridge, self._deliver(bridge)[0])
        self.assertFalse(bridge.accept_shield_burst_preview(3, 1, 35, 2, 33, 1))
        for sequence in range(8, 13):
            self.now += 1
            bridge.on_sample(dict(sequence=sequence, capture_time=self.now))
        self.assertFalse(bridge.accept_shield_burst_preview(3, 1, 3, 2, 1, 1))
        self.assertEqual(self._display_messages(bridge), [])

    def test_preview_renews_on_an_existing_poll_and_never_extends_the_old_base(self):
        for enabled in (False, True):
            with self.subTest(preview=enabled):
                self.now = 100
                bridge = self._confirmed_shield(trial=enabled)
                for elapsed in (1, 2, 3, 4):
                    self.now = 100 + elapsed
                    bridge.on_sample(dict(sequence=7 + elapsed, capture_time=self.now))
                    window, sequence, after = bridge.take_request()
                    self.assertEqual((window, sequence), (3, 1 + elapsed))
                    self.assertIsNone(bridge.take_request())
                    if enabled and elapsed == 4:
                        self.assertIsNone(after)
                        break
                    self.assertEqual(after, 0)
                    self.assertFalse(bridge.accept_reply(window, sequence, None))
                if enabled:
                    self.now = 104.99
                    bridge.on_sample(dict(sequence=12, capture_time=self.now))
                    self.assertTrue(bridge.accept_shield_preview(3, 1, 1, 26, .5))
                    self.now = 105.9
                    bridge.on_sample(dict(sequence=13, capture_time=self.now))
                    self.assertTrue(bridge.accept_reply(3, 5, dict(STATE, shield=100)))
                    self._native_receipt(bridge, self._deliver(bridge)[0])
                    self.assertFalse(bridge.accept_shield_preview(3, 1, 2, 26, 1))
                    self.assertTrue(bridge.accept_shield_preview(3, 5, 2, 26, 1))

    def test_empty_renewal_allows_fresh_push_to_anchor_est_salvo(self):
        # EST's full poll #49 returned no health. Its original subscription
        # #45 then carried direct hit 1 and a group ending at order 29.
        bridge = self._confirmed_shield(2366)

        def sample(elapsed, sequence):
            self.now = 100 + elapsed
            bridge.on_sample(dict(sequence=sequence, capture_time=self.now))

        for elapsed in range(1, 5):
            sample(elapsed, 7 + elapsed)
        self.assertEqual(bridge.take_request(), (3, 2, None))
        sample(4.891, 12)
        self.assertFalse(bridge.accept_reply(3, 2, None))
        sample(4.95, 13)
        self.assertTrue(bridge.accept_shield_preview(3, 1, 1, 26, 1.9))
        self.assertTrue(self._display_messages(bridge)[0].startswith('SHIELD_PREVIEW|'))
        sample(5.561, 14)
        self.assertTrue(bridge.accept_update(3, 1, dict(STATE, shield=2340, revision=1), 1.5))
        write, = self._deliver(bridge)
        sample(5.608, 15)
        self._native_receipt(bridge, write)
        sample(6.560, 16)
        self.assertTrue(bridge.accept_shield_burst_preview(3, 1, 29, 1, 27, 1.945))
        self.assertTrue(self._display_messages(bridge)[-1].endswith('|1638|2366|1|27'))
        self.assertEqual(bridge.stats()['last_confirmed_readback']['server']['shield'], 2340)
        self.assertEqual(bridge.take_request(), (3, 4, None))

    def test_empty_renewal_never_reuses_old_damage_or_recovers_a_failed_read(self):
        for result in ('empty', 'interrupted', 'invalid', 'expired'):
            with self.subTest(result=result):
                self.now = 100
                bridge = self._confirmed_shield()
                for elapsed in (1, 2, 3, 4):
                    self.now = 100 + elapsed
                    bridge.on_sample(dict(sequence=7 + elapsed, capture_time=self.now))
                self.assertTrue(bridge.accept_update(3, 1, dict(STATE, shield=90, revision=1), 1))
                self._native_receipt(bridge, self._deliver(bridge)[0])
                self.assertEqual(bridge.take_request(), (3, 3, None))
                if result == 'expired':
                    for sequence in (12, 13):
                        self.now += 1
                        bridge.on_sample(dict(sequence=sequence, capture_time=self.now))
                reply = {} if result == 'invalid' else None
                self.assertFalse(bridge.accept_reply(3, 3, reply, interrupted=result == 'interrupted'))
                self.assertFalse(bridge.accept_shield_burst_preview(3, 1, 2, 1, 1, 1))
                accepted = bridge.accept_update(3, 1, dict(STATE, shield=64, revision=2), 1)
                self.assertEqual(accepted, result in ('empty', 'invalid'))
                if accepted:
                    self._native_receipt(bridge, self._deliver(bridge)[0])
                self.assertEqual(bridge.accept_shield_burst_preview(3, 1, 3, 2, 1, 1), result == 'empty')

    def test_recent_damage_push_can_anchor_a_group_while_a_full_refresh_is_due(self):
        # Relative subscription ages and direct-to-tail intervals for both
        # pilots in one Fedora exchange. Keep the cockpit active throughout.
        cases = ((7.280, .758, 2, 25, 50, 1690), (7.819, .845, 1, 23, 25, 1742))
        for elapsed, delay, revision, count, order, result in cases:
            with self.subTest(revision=revision):
                self.now = 100
                bridge = self._confirmed_shield(2366)
                for sequence in range(8, 24):
                    self.now = min(self.now + .5, 100 + elapsed - delay)
                    bridge.on_sample(dict(sequence=sequence, capture_time=self.now))
                self.assertFalse(bridge.accept_shield_preview(3, 1, revision, 26, 1))
                self.assertTrue(bridge.accept_update(3, 1, dict(STATE, shield=2340, revision=revision), 1.8))
                write, = self._deliver(bridge)
                self._native_receipt(bridge, write)
                self.now += delay
                bridge.on_sample(dict(sequence=24, capture_time=self.now))
                self.assertTrue(bridge.accept_shield_burst_preview(3, 1, order, revision, count, 1.9))
                preview, = self._display_messages(bridge)
                self.assertTrue(preview.endswith(f'|{result}|2366|{revision}|{count}'))
                self.assertEqual(bridge.stats()['last_confirmed_readback']['server']['shield'], 2340)
                self.assertIsNone(bridge.take_request()[2], 'the ordinary full read is still due')

    def test_group_lifetime_cannot_renew_an_old_damage_base(self):
        bridge = self._confirmed_shield()
        self.assertTrue(bridge.accept_update(3, 1, dict(STATE, shield=74, revision=1), .25))
        write, = self._deliver(bridge)
        self._native_receipt(bridge, write)
        for sequence in range(8, 14):
            self.now += .5
            bridge.on_sample(dict(sequence=sequence, capture_time=self.now))
        self.assertTrue(bridge.accept_shield_burst_preview(3, 1, 3, 1, 2, 1.9))
        preview, = self._display_messages(bridge)
        self.assertEqual(float(preview.split('|')[8]), 103.25)
        self.now += .25
        self.assertTrue(self._display_messages(bridge)[0].startswith('SHIELD_PREVIEW_CLEAR|'))

    def test_buffered_followups_are_discarded_on_expiry_scope_loss_or_overtaking_health(self):
        for change in ('deadline', 'push_expired', 'disconnect', 'gap', 'pause', 'rejected', 'unknown',
                       'newer_base', 'final'):
            with self.subTest(change=change):
                self.now = 100
                bridge = self._confirmed_shield()
                lifetime = .25 if change == 'push_expired' else 1.5
                self.assertTrue(bridge.accept_update(3, 1, dict(STATE, shield=74, revision=1), lifetime))
                write, = self._deliver(bridge)
                self.assertTrue(bridge.accept_shield_burst_preview(3, 1, 4, 1, 2, .5))
                if change == 'deadline':
                    self.now += .5
                elif change == 'push_expired':
                    self.now += .25
                elif change == 'disconnect':
                    bridge.on_combat_disconnect()
                elif change == 'gap':
                    bridge.on_gap()
                elif change == 'pause':
                    bridge.on_clock(3, False)
                elif change in ('newer_base', 'final'):
                    revision = 2 if change == 'newer_base' else 4
                    self.assertTrue(bridge.accept_update(3, 1, dict(STATE, shield=45, revision=revision), 1))
                self._native_receipt(bridge, write, change if change in ('rejected', 'unknown') else 'confirmed')
                rows = self._display_messages(bridge)
                self.assertFalse(any(row.startswith('SHIELD_PREVIEW|') for row in rows))
                self.assertEqual(bridge.stats()['shield_previews_sent'], 0)
                self.assertFalse(bridge.accept_shield_burst_preview(3, 1, 4, 1, 2, 1))

    def test_renewed_target_requires_confirmed_read_after_the_other_ship_was_hit(self):
        bridge = self._confirmed_shield(shield=2366)
        for sequence in range(8, 12):
            self.now += 1
            bridge.on_sample(dict(sequence=sequence, capture_time=self.now))
        self.now += .04
        first_hit = dict(STATE, shield=2340, revision=1)
        self.assertTrue(bridge.accept_update(3, 1, first_hit, 1.8))
        self._native_receipt(bridge, self._deliver(bridge)[0])
        self.assertEqual(bridge.take_request(), (3, 3, None))
        self.assertTrue(bridge.accept_reply(3, 3, dict(first_hit, revision=2)))
        write, = self._deliver(bridge)
        self.assertFalse(bridge.accept_shield_burst_preview(3, 3, 28, 2, 26, 1.8))
        self._native_receipt(bridge, write)
        self.assertFalse(bridge.accept_shield_burst_preview(3, 1, 28, 2, 26, 1.8))
        self.assertFalse(bridge.accept_shield_burst_preview(3, 3, 28, 1, 26, 1.8))
        self.assertTrue(bridge.accept_shield_burst_preview(3, 3, 28, 2, 26, 1.8))
        self.assertTrue(self._display_messages(bridge)[-1].endswith('|1664|2366|2|26'))
        self.assertEqual(bridge.stats()['last_confirmed_readback']['server']['shield'], 2340)

    def test_group_rejects_an_unconfirmed_poll_and_an_old_subscription_after_reconnect(self):
        bridge = self._confirmed_shield()
        self.now += 1
        bridge.on_sample(dict(sequence=8, capture_time=self.now))
        self.assertEqual(bridge.take_request(), (3, 2, 0))
        self.assertTrue(bridge.accept_reply(3, 2, dict(STATE, shield=74, revision=1)))
        self.assertFalse(bridge.accept_shield_burst_preview(3, 1, 2, 1, 1, 1))
        self._native_receipt(bridge, self._deliver(bridge)[0])
        self.assertTrue(bridge.accept_shield_burst_preview(3, 1, 2, 1, 1, 1))
        bridge.on_combat_disconnect()
        self.assertEqual(self._display_messages(bridge), [])
        self.now += 1
        bridge.on_sample(dict(sequence=9, capture_time=self.now))
        self.assertEqual(bridge.take_request(), (3, 3, None))
        self.assertTrue(bridge.accept_reply(3, 3, dict(STATE, shield=60, revision=2)))
        self._native_receipt(bridge, self._deliver(bridge)[0])
        self.assertFalse(bridge.accept_shield_burst_preview(3, 1, 3, 2, 1, 1))
        self.assertTrue(bridge.accept_shield_burst_preview(3, 3, 3, 2, 1, 1))
        self.assertTrue(self._display_messages(bridge)[0].endswith('|34|2366|2|1'))

    def test_conditional_null_keeps_confirmed_baseline_and_regular_refresh(self):
        bridge = self._confirmed_shield()
        self.now += .5
        bridge.on_sample(dict(sequence=8, capture_time=self.now))
        self.now += .51
        bridge.on_sample(dict(sequence=9, capture_time=self.now))
        self.assertEqual(bridge.take_request(), (3, 2, 0))
        self.assertFalse(bridge.accept_reply(3, 2, None))
        self.assertEqual(self._display_messages(bridge), [])
        self.assertIsNone(bridge.take_request())
        self.assertTrue(bridge.accept_update(3, 1, dict(STATE, shield=74, revision=1), 1.5))
        self._native_receipt(bridge, self._deliver(bridge)[0])
        self.assertEqual(bridge.stats()['last_confirmed_readback']['revision'], 1)
        for sequence in range(10, 18):
            self.now += .5
            bridge.on_sample(dict(sequence=sequence, capture_time=self.now))
        self.assertEqual(bridge.take_request(), (3, 4, None))

    def test_preview_requires_opt_in_matching_fresh_baseline_and_shield_to_spare(self):
        for shield, trial in ((100, False), (26, True), (0, True)):
            bridge = self._confirmed_shield(shield, trial=trial)
            self.assertFalse(bridge.accept_shield_preview(3, 1, 1, 26, 2))
        bridge = self._confirmed_shield()
        for args in ((4, 1, 1, 26, 2), (3, 2, 1, 26, 2), (3, 1, True, 26, 2),
                     (3, 1, 1, 25, 2), (3, 1, 1, 26, 0), (3, 1, 1, 26, float('nan'))):
            with self.subTest(args=args):
                self.assertFalse(bridge.accept_shield_preview(*args))
        for _ in range(5):
            self.now += 1
            bridge.on_sample(dict(sequence=int(self.now), capture_time=self.now))
        self.assertFalse(bridge.accept_shield_preview(3, 1, 1, 26, 2))
        self.assertEqual(self._display_messages(bridge), [])

    def test_expiry_disconnect_pause_and_confirmed_update_overtaking_a_preview(self):
        for change in ('expire', 'disconnect', 'pause', 'confirm_first'):
            with self.subTest(change=change):
                self.now = 100
                bridge = self._confirmed_shield()
                self.assertTrue(bridge.accept_shield_preview(3, 1, 1, 26, .5))
                if change == 'confirm_first':
                    self.assertTrue(bridge.accept_update(3, 1, dict(STATE, shield=95, revision=2), 1))
                    messages = self._display_messages(bridge)
                    self.assertEqual(len(messages), 1)
                    self.assertTrue(messages[0].startswith('HEALTH|'))
                else:
                    self.assertEqual(len(self._display_messages(bridge)), 1)
                    if change == 'expire':
                        self.now += .5
                    elif change == 'disconnect':
                        bridge.on_combat_disconnect()
                    else:
                        bridge.on_clock(3, False)
                    if change == 'pause':
                        self.assertEqual(self._display_messages(bridge), ['HEALTH_CLEAR|2'])
                    else:
                        self.assertEqual(self._display_messages(bridge), [
                            f'SHIELD_PREVIEW_CLEAR|1|{GENERATION}|{EPOCH}|{INDEX}|3|1'])
                self.assertFalse(bridge.accept_shield_preview(3, 1, 1, 26, 2))

    def test_slow_full_read_waits_for_cockpit_before_next_poll(self):
        bridge = self.bridge(self.binding)
        bridge.on_clock(3, True)
        bridge.on_sample(dict(sequence=1, capture_time=self.now))
        self.assertEqual(bridge.take_request(), (3, 1, None))
        self.now += .8
        bridge.on_sample(dict(sequence=2, capture_time=self.now))
        self.now += .36
        self.assertTrue(bridge.accept_reply(3, 1, STATE))
        self.assertIsNone(bridge.take_request())

        write, = self._deliver(bridge)
        self.assertIsNone(bridge.take_request())
        self.now += .08
        self._native_receipt(bridge, write)
        self.assertEqual(bridge.take_request(), (3, 2, STATE['revision']))

    def test_trace_distinguishes_late_receipt_from_fresh_read_and_stops_at_quota(self):
        bridge = CompanyCockpitHealthBridge(self.binding, clock=lambda: self.now, trace=True)
        output = StringIO()
        with redirect_stderr(output):
            bridge.on_clock(3, True)
            bridge.on_sample(dict(sequence=1, capture_time=100))
            self.assertEqual(bridge.take_request(), (3, 1, None))
            self.assertTrue(bridge.accept_reply(3, 1, STATE))
            expired, = self._deliver(bridge)
            self.now = 101
            bridge.on_sample(dict(sequence=2, capture_time=101))
            self.now = 102
            self._native_receipt(bridge, expired)
            self.assertEqual(bridge.stats()['confirmed'], 0)
            bridge.on_sample(dict(sequence=3, capture_time=102))
            self.assertEqual(bridge.take_request(), (3, 2, None))
            self.assertTrue(bridge.accept_reply(3, 2, STATE))
            fresh, = self._deliver(bridge)
            self._native_receipt(bridge, fresh)
            self.assertEqual(bridge.stats()['confirmed'], 1)
            for _ in range(150):
                self._native_receipt(bridge, expired)
        rows = output.getvalue().splitlines()
        self.assertEqual(len(rows), 128)
        self.assertEqual([row.split()[1] for row in rows[:8]], [
            'phase=write_sent', 'phase=udp_received', 'phase=sent_expired', 'phase=no_live_write',
            'phase=write_sent', 'phase=udp_received', 'phase=confirmed', 'phase=udp_received',
        ])
        self.assertNotIn(GENERATION, output.getvalue())
        self.assertNotIn(EPOCH, output.getvalue())
        self.assertNotIn(str(INDEX), output.getvalue())

    def _overlapping_renewal(self, *, confirm_hit=True):
        self.now = 100
        bridge = self._confirmed_shield(shield=2366)
        # A regular renewal crosses the first direct hit on the same connection.
        for second in range(1, 5):
            self.now = 100 + second
            bridge.on_sample(dict(sequence=7 + second, capture_time=self.now))
        self.assertEqual(bridge.take_request(), (3, 2, None))
        first_hit = dict(STATE, revision=1, shield=2340)
        self.assertTrue(bridge.accept_update(3, 1, first_hit, 1.8))
        write, = self._deliver(bridge)
        if confirm_hit:
            self._native_receipt(bridge, write)
        self.now += .25
        return bridge, first_hit

    def test_full_renewal_matches_an_already_confirmed_push_before_the_burst(self):
        bridge, first_hit = self._overlapping_renewal()
        confirmed = bridge.stats()['last_confirmed_readback']
        self.assertFalse(bridge.accept_reply(3, 2, first_hit))
        self.assertEqual(self._deliver(bridge), [])
        self.assertEqual(bridge.stats()['last_confirmed_readback'], confirmed)
        burst = dict(STATE, revision=32, shield=1560)
        self.assertFalse(bridge.accept_update(3, 1, burst, 1.6))
        self.assertFalse(bridge.accept_update(3, 2, first_hit, 1.6))
        self.assertTrue(bridge.accept_update(3, 2, burst, 1.6))
        write, = self._deliver(bridge)
        self._native_receipt(bridge, write)
        final = bridge.stats()['last_confirmed_readback']
        self.assertEqual((final['source'], final['revision'], final['cockpit']['shield']),
                         ('damage_update', 32, 1560))
        self.now = 105
        bridge.on_sample(dict(sequence=12, capture_time=self.now))
        self.assertEqual(bridge.take_request(), (3, 5, None))

    def test_renewal_cannot_rebind_different_health_or_an_unconfirmed_push(self):
        for field in ('shield', 'maxshield', 'hull', 'maxhull', 'unconfirmed', 'disconnect'):
            with self.subTest(field=field):
                bridge, reply = self._overlapping_renewal(confirm_hit=field != 'unconfirmed')
                if field == 'disconnect':
                    bridge.on_combat_disconnect()
                elif field != 'unconfirmed':
                    reply[field] += 1
                self.assertFalse(bridge.accept_reply(3, 2, reply))
                self.assertFalse(bridge.accept_update(3, 2, dict(STATE, revision=32, shield=1560), 1.6))

    def test_pushes_require_a_confirmed_full_read_and_coalesce_across_pending_poll(self):
        bridge = self._active_bridge()
        update = dict(STATE, hull=3500, revision=2)
        self.assertFalse(bridge.accept_update(3, 1, update, 2))
        baseline, = self._deliver(bridge)
        self.assertFalse(bridge.accept_update(3, 1, update, 2))
        self._native_receipt(bridge, baseline)
        self.now += 1
        bridge.on_sample(dict(sequence=2, capture_time=self.now))
        self.assertEqual(bridge.take_request(), (3, 2, 0))

        self.assertFalse(bridge.accept_update(4, 1, update, 2))
        self.assertFalse(bridge.accept_update(3, 2, update, 2))
        self.assertTrue(bridge.accept_update(3, 1, dict(update, revision=1), 2))
        self.now = 101.1
        self.assertTrue(bridge.accept_update(3, 1, update, .4))
        self.assertFalse(bridge.accept_update(3, 1, update, 2))
        self.assertFalse(bridge.accept_reply(3, 2, dict(update, hull=3510)))
        write, = self._deliver(bridge)
        self.assertEqual(write[6:8], ['4', '2'])
        self.assertEqual(float(write[8]), 101.5)
        self.assertEqual(write[-1], '2')
        self.assertEqual(bridge.stats()['last_confirmed_readback']['source'], 'health_read')
        self.now = 101.2
        self._native_receipt(bridge, write)
        stats = bridge.stats()
        confirmed = stats['last_confirmed_readback']
        self.assertEqual(confirmed['cockpit']['hull'], 3500)
        self.assertEqual((confirmed['source'], confirmed['received_monotonic_s'], confirmed['confirmed_monotonic_s']),
                         ('damage_update', 101.1, 101.2))
        self.assertEqual(stats['last_confirmed_decrease']['after'], confirmed)

    def test_push_waits_for_a_sent_write_and_later_poll_keeps_native_order(self):
        bridge = self._active_bridge()
        self._native_receipt(bridge, self._deliver(bridge)[0])
        self.now = 101
        bridge.on_sample(dict(sequence=2, capture_time=self.now))
        self.assertEqual(bridge.take_request(), (3, 2, 0))
        self.assertTrue(bridge.accept_reply(3, 2, dict(STATE, shield=20, revision=1)))
        poll_write, = self._deliver(bridge)
        self.assertTrue(bridge.accept_update(3, 1, dict(STATE, hull=3510, revision=2), 2))
        self.assertTrue(bridge.accept_update(3, 1, dict(STATE, hull=3500, revision=3), 2))
        self.assertEqual(self._deliver(bridge), [])
        self._native_receipt(bridge, poll_write)
        self.now = 102
        bridge.on_sample(dict(sequence=3, capture_time=self.now))
        self.assertEqual(bridge.take_request(), (3, 5, 1))
        self.assertTrue(bridge.accept_update(3, 1, dict(STATE, hull=3400, revision=4), 2))
        push_write, = self._deliver(bridge)
        self.assertEqual(push_write[6], '6')
        self.now = 102.1
        self.assertTrue(bridge.accept_reply(3, 5, dict(STATE, hull=3300, revision=5)))
        self.assertEqual(self._deliver(bridge), [])
        self._native_receipt(bridge, push_write)
        later_poll, = self._deliver(bridge)
        self.assertEqual((later_poll[6], later_poll[-1]), ('7', '5'))
        bridge.on_combat_disconnect()
        self.now = 102.2
        self._native_receipt(bridge, later_poll)
        confirmed = bridge.stats()['last_confirmed_readback']
        self.assertEqual((confirmed['source'], confirmed['received_monotonic_s'], confirmed['confirmed_monotonic_s']),
                         ('health_read', 102.1, 102.2))

    def test_disconnect_and_interrupted_read_require_a_new_baseline(self):
        bridge = self._active_bridge()
        original_write, = self._deliver(bridge)
        bridge.on_combat_disconnect()
        self._native_receipt(bridge, original_write)
        self.now = 101
        bridge.on_sample(dict(sequence=2, capture_time=self.now))
        self.assertEqual(bridge.take_request(), (3, 2, None))
        update = dict(STATE, hull=3400, revision=1)
        self.assertFalse(bridge.accept_update(3, 1, update, 2))
        self.assertTrue(bridge.accept_reply(3, 2, STATE))
        self._native_receipt(bridge, self._deliver(bridge)[0])
        self.assertTrue(bridge.accept_update(3, 2, update, 2))
        self.now = 102
        bridge.on_sample(dict(sequence=3, capture_time=self.now))
        self.assertEqual(bridge.take_request(), (3, 4, 0))
        self.assertFalse(bridge.accept_reply(3, 4, None, interrupted=True))
        self.assertFalse(bridge.accept_update(3, 2, update, 2))
        self.assertEqual(self._deliver(bridge), [])
        self.now = 103
        bridge.on_sample(dict(sequence=4, capture_time=self.now))
        self.assertEqual(bridge.take_request(), (3, 5, None))
        self.assertTrue(bridge.accept_reply(3, 5, STATE))
        self._native_receipt(bridge, self._deliver(bridge)[0])
        bridge.on_gap()
        bridge.on_sample(dict(sequence=5, capture_time=self.now))
        self.assertFalse(bridge.accept_update(3, 5, update, 2))
        self.assertEqual(bridge.take_request(), (3, 6, None))

    def test_push_lifetime_and_periodic_recharge(self):
        bridge = self._active_bridge()
        self._native_receipt(bridge, self._deliver(bridge)[0])
        update = dict(STATE, hull=3500, revision=1)
        for lifetime in (0, -1, 2.01, float('nan'), float('inf'), True):
            with self.subTest(lifetime=lifetime):
                self.assertFalse(bridge.accept_update(3, 1, update, lifetime))
        self.assertTrue(bridge.accept_update(3, 1, update, .125))
        self.now += .125
        self.assertEqual(self._deliver(bridge), [])
        self.now = 101
        bridge.on_sample(dict(sequence=2, capture_time=self.now))
        self.assertEqual(bridge.take_request(), (3, 3, None))
        self.assertTrue(bridge.accept_reply(3, 3, update))
        self._native_receipt(bridge, self._deliver(bridge)[0])

        for sequence in range(3, 8):
            self.now += 1
            bridge.on_sample(dict(sequence=sequence, capture_time=self.now))
            self.assertTrue(bridge.accept_update(3, 3, dict(update, revision=sequence), 2))
            self._native_receipt(bridge, self._deliver(bridge)[0])
        self.assertEqual(bridge.take_request(), (3, 9, None))
        self.assertTrue(bridge.accept_reply(3, 9, dict(update, shield=10, revision=7)))
        self._native_receipt(bridge, self._deliver(bridge)[0])
        self.assertEqual(bridge.stats()['last_confirmed_readback']['cockpit']['shield'], 10)
        self.assertFalse(bridge.accept_update(3, 3, dict(update, revision=8), 2))
        self.assertTrue(bridge.accept_update(3, 9, dict(update, revision=8), 2))

    def test_unknown_push_fences_and_discards_the_queued_update(self):
        bridge = self._active_bridge()
        self._native_receipt(bridge, self._deliver(bridge)[0])
        self.assertTrue(bridge.accept_update(3, 1, dict(STATE, revision=1), 2))
        write, = self._deliver(bridge)
        self.assertTrue(bridge.accept_update(3, 1, dict(STATE, revision=2), 2))
        self._native_receipt(bridge, write, 'unknown')
        self.assertEqual(self._deliver(bridge), [])
        self.assertIsNone(bridge.take_request())
        self.assertFalse(bridge.accept_update(3, 1, dict(STATE, revision=3), 2))
        self.assertEqual(bridge.stats()['unknown'], 1)

    def test_private_trace_flag_is_staged_only_for_health_sessions(self):
        for enabled, opt_in in ((False, '1'), (True, '0'), (True, '1')):
            with self.subTest(enabled=enabled, opt_in=opt_in):
                with patch.dict('os.environ', X4_AUTHORITY_TRACE_COCKPIT_HEALTH=opt_in):
                    source = CompanyMotionSource()
                self.addCleanup(source.close)
                if enabled:
                    source.enable_cockpit_health()
                config = source.configure(EPOCH, INDEX)
                self.assertEqual(config.get('trace_cockpit_health'), True if enabled and opt_in == '1' else None)

    def test_exact_socket_and_native_receipt_gate_the_cockpit_bridge(self):
        source = CompanyMotionSource()
        self.addCleanup(source.close)
        source.enable_cockpit_health()
        config = source.configure(EPOCH, INDEX)
        self.assertTrue(config['cockpit_health'])
        cue = source.cockpit_health_md((ROOT / 'src/authority/md/company_cockpit_health.xml').read_bytes())
        self.assertIn(config['nonce'].encode(), cue)
        self.assertNotIn(config['lease'].encode(), cue)
        self.assertNotIn(b'__COCKPIT_HEALTH_LEASE__', cue)
        with patch('authority.company_motion_source.CompanyCockpitHealthBridge', side_effect=self.bridge):
            bridge = source.bind_cockpit_health(dict(epoch=EPOCH, generation=GENERATION, index=INDEX))
        bridge.on_clock(3, True)
        overlay = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        foreign = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        for peer in (overlay, foreign):
            self.addCleanup(peer.close)
            peer.bind(('127.0.0.1', 0))
            peer.settimeout(.1)
        prefix = f'C|{config["lease"]}|{config["generation"]}|'.encode()
        destination = source.socket.getsockname()
        allowed = overlay.getsockname()

        def send(message, peer=overlay):
            peer.sendto(prefix + message.encode(), destination)

        def receive():
            row, address = overlay.recvfrom(576)
            self.assertEqual(address, destination)
            self.assertTrue(row.startswith(prefix))
            return row[len(prefix):].decode()

        def poll():
            return source.poll(lambda address: address == allowed)

        sample = f'SAMPLE3|{EPOCH}|{INDEX}|1|sector_a|1|100|0|0|0|-|-|-|'
        send(sample, foreign)
        self.assertIsNone(poll())
        self.assertIsNone(bridge.take_request())
        send(sample)
        self.assertEqual(poll()['sequence'], 1)
        self.assertEqual(receive(), 'HEALTH_CLEAR|1')
        self.assertEqual(bridge.take_request(), (3, 1, None))
        self.assertTrue(bridge.accept_reply(3, 1, STATE))
        poll()
        self.assertIs(source.native_health_wake_reader, source.socket)
        self.assertRegex(receive(), re.escape(f'HEALTH|1|{GENERATION}|{EPOCH}|{INDEX}|3|1|1|102|') + r'0\|2366\|3578\|3600\|0$')
        result = f'HEALTH_RESULT|{GENERATION}|{EPOCH}|{INDEX}|3|1|confirmed|0|2366|3578|3600'
        send(result, foreign)
        poll()
        self.assertEqual(bridge.stats()['confirmed'], 0)
        send(result.replace('|3578|', '|3000|'))
        poll()
        self.assertNotIn('last_confirmed_readback', bridge.stats())
        send(result)
        poll()
        self.assertEqual(bridge.stats()['confirmed'], 1)
        self.assertIsNone(source.native_health_wake_reader)
        readback = bridge.stats()['last_confirmed_readback']
        self.assertEqual(readback['cockpit'], readback['server'])
        self.assertEqual((readback['revision'], readback['cockpit']['hull']), (0, 3578))
        self.now = 101
        self.assertEqual(bridge.take_request(), (3, 2, 0))
        self.assertTrue(bridge.accept_reply(3, 2, STATE))  # A new TLS stream can serve a fresh equal-revision read.
        send('GAP')
        poll()
        self.assertEqual(receive(), 'HEALTH_CLEAR|2')
        self.assertIsNone(bridge.take_request())
        self.assertFalse(bridge.accept_reply(3, 1, STATE))

    def test_menu_wakes_for_a_queued_native_receipt_without_extending_expiration(self):
        for arrived_late in (False, True):
            with self.subTest(arrived_late=arrived_late), socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as native:
                self.now = 100
                bridge = self._active_bridge()
                write, = self._deliver(bridge)
                native.bind(('127.0.0.1', 0))
                native.setblocking(False)
                self.now = 100.99
                bridge.on_sample(dict(sequence=2, capture_time=self.now))
                self.now = 101.94
                bridge.on_sample(dict(sequence=3, capture_time=self.now))
                self.now = 102 if arrived_late else 101.95
                native.sendto(' '.join(['HEALTH_RESULT', *write[2:7], 'confirmed', *write[9:13]]).encode(),
                              native.getsockname())

                def control_wait(timeout, *, wake_reader=None):
                    self.assertEqual(timeout, .1)
                    self.assertIs(wake_reader, None if arrived_late else native)
                    # Idle control spends its normal wait. Actual UDP readiness skips it.
                    if wake_reader is None or not select.select([wake_reader], [], [], 0)[0]:
                        self.now += timeout

                def poll_native():
                    body, _ = native.recvfrom(1024)
                    bridge.native_result(body.decode().split())

                motion = SimpleNamespace(
                    native_health_wake_reader=native if bridge.awaiting_native_receipt() else None,
                    poll=poll_native,
                )
                poll_menu_flight(SimpleNamespace(poll=control_wait), motion, wake_on_motion=False)
                self.assertEqual(bridge.stats()['confirmed'], int(not arrived_late))
                self.assertFalse(bridge.awaiting_native_receipt())

    def _preview_socket_fixture(self, wake):
        source = CompanyMotionSource()
        self.addCleanup(source.close)
        source.enable_cockpit_health(shield_preview_trial=True)
        config = source.configure(EPOCH, INDEX)
        bridge = source.bind_cockpit_health(dict(epoch=EPOCH, generation=GENERATION, index=INDEX),
                                           wake_on_shield_preview=wake)
        overlay = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(overlay.close)
        overlay.bind(('127.0.0.1', 0))
        overlay.settimeout(.2)
        prefix = f'C|{config["lease"]}|{config["generation"]}|'.encode()

        def overlay_send(body):
            overlay.sendto(prefix + body.encode(), source.socket.getsockname())

        def overlay_receive():
            packet, address = overlay.recvfrom(1024)
            self.assertEqual(address, source.socket.getsockname())
            self.assertTrue(packet.startswith(prefix))
            return packet[len(prefix):].decode()

        def owner_poll():
            source.poll(lambda address: address == overlay.getsockname())

        bridge.on_clock(3, True)
        now = bridge._clock()
        overlay_send(f'SAMPLE3|{EPOCH}|{INDEX}|1|sector_a|1|{now:.9f}|0|0|0|-|-|-|')
        owner_poll()
        self.assertEqual(overlay_receive(), 'HEALTH_CLEAR|1')
        self.assertEqual(bridge.take_request(), (3, 1, None))
        self.assertTrue(bridge.accept_reply(3, 1, dict(STATE, shield=100)))
        owner_poll()
        self.assertTrue(overlay_receive().startswith('HEALTH|'))
        overlay_send(f'HEALTH_RESULT|{GENERATION}|{EPOCH}|{INDEX}|3|1|confirmed|100|2366|3578|3600')
        owner_poll()
        self.assertEqual(bridge.stats()['confirmed'], 1)
        return source, bridge, owner_poll, overlay_receive

    def test_real_socket_wakes_idle_menu_for_accepted_preview(self):
        for wake, before_select in ((False, False), (True, False), (True, True)):
            with self.subTest(wake=wake, before_select=before_select):
                source, bridge, owner_poll, overlay_receive = self._preview_socket_fixture(wake)
                control, idle_control = socket.socketpair()
                self.addCleanup(control.close)
                self.addCleanup(idle_control.close)
                enter = threading.Event()
                ready = []

                def stage():
                    if not before_select:
                        self.assertTrue(enter.wait(1))
                        time.sleep(.015)
                    stamp = time.monotonic()
                    self.assertTrue(bridge.accept_shield_preview(3, 1, 8, 26, 1.5))
                    self.assertFalse(bridge.accept_shield_preview(3, 1, 8, 26, 1.5))
                    return stamp

                def control_wait(timeout, *, wake_reader=None):
                    self.assertIs(wake_reader, source.preview_wake_reader)
                    sockets = [control] + ([wake_reader] if wake_reader is not None else [])
                    enter.set()
                    ready.extend(select.select(sockets, [], [], timeout)[0])

                motion = SimpleNamespace(native_health_wake_reader=None, preview_wake_reader=source.preview_wake_reader,
                                         poll=owner_poll)
                with ThreadPoolExecutor(max_workers=1) as worker:
                    staging = worker.submit(stage)
                    if before_select:
                        staging.result(timeout=1)
                    poll_menu_flight(SimpleNamespace(poll=control_wait), motion, wake_on_motion=False)
                    written_at = time.monotonic()
                    staged_at = staging.result(timeout=1)
                self.assertEqual(ready, [source.preview_wake_reader] if wake else [])
                self.assertRegex(overlay_receive(), r'^SHIELD_PREVIEW\|1\|.*\|3\|1\|8\|.+\|74\|2366$')
                self.assertGreaterEqual(written_at, staged_at)
                self.assertEqual(bridge.stats()['shield_previews_sent'], 1)
                if wake:
                    reader = source.preview_wake_reader
                    self.assertFalse(select.select([reader], [], [], 0)[0])
                    source.close()
                    self.assertEqual(reader.fileno(), -1)
                    self.assertIsNone(source.preview_wake_reader)
                    self.assertFalse(bridge.accept_shield_preview(3, 1, 9, 26, 1.5))

    def test_group_preview_wakes_the_owner_and_uses_the_bound_udp_route(self):
        source, bridge, owner_poll, receive = self._preview_socket_fixture(True)
        self.assertTrue(bridge.accept_update(3, 1, dict(STATE, shield=74, revision=1), 1.5))
        owner_poll()
        self._native_receipt(bridge, receive().split('|'))
        self.assertTrue(bridge.accept_shield_burst_preview(3, 1, 3, 1, 2, 1))
        reader = source.preview_wake_reader
        self.assertTrue(select.select([reader], [], [], 0)[0])
        owner_poll()
        self.assertFalse(select.select([reader], [], [], 0)[0])
        fields = receive().split('|')
        self.assertEqual(fields[:8], ['SHIELD_PREVIEW', '1', GENERATION, EPOCH, str(INDEX), '3', '1', '3'])
        self.assertEqual(fields[9:], ['22', '2366', '1', '2'])

    def test_preview_wake_does_not_deliver_after_scope_loss(self):
        source, bridge, owner_poll, receive = self._preview_socket_fixture(True)
        reader = source.preview_wake_reader
        self.assertTrue(bridge.accept_shield_preview(3, 1, 8, 26, 1.5))
        self.assertTrue(select.select([reader], [], [], 0)[0])
        bridge.on_clock(4, False)
        owner_poll()
        self.assertEqual(receive(), 'HEALTH_CLEAR|2')
        self.assertFalse(select.select([reader], [], [], 0)[0])
        self.assertEqual(bridge.stats()['shield_previews_sent'], 0)

    def test_preview_wake_creation_failure_falls_back_to_normal_poll(self):
        with patch('authority.company_cockpit_health.socket.socketpair', side_effect=OSError):
            source, bridge, owner_poll, receive = self._preview_socket_fixture(True)
        self.assertIsNone(source.preview_wake_reader)
        self.assertTrue(bridge.accept_shield_preview(3, 1, 8, 26, 1.5))
        owner_poll()
        self.assertTrue(receive().startswith('SHIELD_PREVIEW|'))

    def test_unknown_local_write_fences_any_later_requests(self):
        bridge = self.bridge(self.binding)
        bridge.on_clock(3, True)
        bridge.on_sample(dict(sequence=1, capture_time=100))
        self.assertEqual(bridge.take_request(), (3, 1, None))
        self.assertTrue(bridge.accept_reply(3, 1, STATE))
        bridge.deliver(lambda message: True)
        self.now = 102
        bridge.native_result(['HEALTH_RESULT', GENERATION, EPOCH, str(INDEX), '3', '1', 'unknown'])
        bridge.on_clock(5, True)
        bridge.on_sample(dict(sequence=2, capture_time=100))
        self.assertIsNone(bridge.take_request())
        self.assertEqual(bridge.stats()['unknown'], 1)

    def test_decrease_history_requires_matching_capacity_and_an_uninterrupted_seat(self):
        bridge = self.bridge(self.binding)
        bridge.on_clock(3, True)

        def confirm(shield, maxshield, hull=3600):
            self.now += 1
            bridge.on_sample(dict(sequence=int(self.now), capture_time=self.now))
            window, sequence, _ = bridge.take_request()
            state = dict(STATE, shield=shield, maxshield=maxshield, hull=hull)
            self.assertTrue(bridge.accept_reply(window, sequence, state))
            bridge.deliver(lambda message: True)
            bridge.native_result(['HEALTH_RESULT', GENERATION, EPOCH, str(INDEX), str(window), str(sequence),
                                  'confirmed', str(shield), str(maxshield), str(hull), '3600'])

        confirm(100, 200)
        confirm(80, 150)
        bridge.on_gap()
        confirm(60, 150)
        bridge.on_clock(5, True)
        confirm(40, 150)
        confirm(40 - 1e-7, 150)
        self.assertNotIn('last_confirmed_decrease', bridge.stats())
        confirm(40, 150, hull=3510)
        decrease = bridge.stats()['last_confirmed_decrease']
        self.assertEqual([(entry['window'], entry['cockpit']['hull'])
                          for entry in (decrease['before'], decrease['after'])], [(5, 3600), (5, 3510)])

    def test_rejected_regenerated_shield_is_read_again_until_confirmed_in_x4(self):
        bridge = self.bridge(self.binding)
        bridge.on_clock(3, True)

        def request(sequence, expected_revision):
            self.now = 99.0 + sequence
            bridge.on_sample(dict(sequence=sequence, capture_time=self.now))
            self.assertEqual(bridge.take_request(), (3, sequence, expected_revision))

        def stage(sequence, shield):
            self.assertTrue(bridge.accept_reply(3, sequence, dict(STATE, shield=shield, revision=8)))
            bridge.deliver(lambda message: True)

        def confirm(sequence, shield):
            bridge.native_result(['HEALTH_RESULT', GENERATION, EPOCH, str(INDEX), '3', str(sequence),
                                  'confirmed', str(shield), '2366', '3578', '3600'])

        request(1, None)
        stage(1, 74)
        confirm(1, 74)
        request(2, 8)
        stage(2, 81)  # A new connection can return changed health at the same damage order.
        bridge.native_result(['HEALTH_RESULT', GENERATION, EPOCH, str(INDEX), '3', '2', 'rejected'])
        request(3, None)
        self.assertFalse(bridge.accept_reply(3, 3, dict(STATE, shield=99, revision=7)))
        request(4, None)
        stage(4, 87)
        confirm(4, 87)
        request(5, 8)
        self.assertFalse(bridge.accept_reply(3, 5, None))  # The server confirmed no new damage.
        request(6, 8)
        self.assertEqual(bridge.stats()['last_confirmed_readback']['cockpit']['shield'], 87)
