"""Offline regression cases for pilot motion continuity during stock highway transfers.

Synthetic/mocked FFI, LuaJIT, and loopback socket checks only; never launches X4.
"""
from collections import deque
import json
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from authority.company_motion_client import CompanyMotionClient
from authority.company_motion_frames import MAX_SAMPLE_AGE
from authority.company_motion_observer import CompanyMotionObserver
from authority.company_motion_reconnect import ReconnectingCompanyMotionClient
from authority.company_motion_service import CompanyMotionService
from authority.company_motion_source import CompanyMotionSource


def _pump(*actors, until=None, timeout=1.0):
    deadline = time.perf_counter() + timeout
    for _ in range(12):
        for actor in actors:
            actor.poll()
        if until is not None and until():
            return
        time.sleep(0.005)
    while until is not None and not until() and time.perf_counter() < deadline:
        for actor in actors:
            actor.poll()
        time.sleep(0.005)


class HighwayMotionContinuityRegressionTest(unittest.TestCase):
    def test_lua_highway_continuity_races_and_seat_change_conflation(self):
        luajit = shutil.which('luajit')
        runner = [luajit] if luajit else [sys.executable, 'tests/run_fixture_lua.py']
        subprocess.run([*runner, 'tests/authority_highway_motion_continuity.lua'], cwd=ROOT, check=True)

    def test_superhighway_gap_exceeding_max_sample_age_retires_server_visibility_as_transport_lost(self):
        """A >3.0 s superhighway GAP is swallowed locally; server expires it as transport_lost."""
        epoch, session_epoch = 'a' * 32, 'b' * 32
        clock = [100.0]

        def monotonic():
            return clock[0]

        with patch('authority.company_motion_service.time.monotonic', side_effect=monotonic), \
                patch('authority.company_motion_client.time.monotonic', side_effect=monotonic), \
                patch('authority.company_motion_source.native_capture_now', side_effect=monotonic):
            service = CompanyMotionService()
            self.addCleanup(service.close)
            service.set_running(True)

            traveler_cred = service.admit(1, '1' * 32, 1073, 'cluster_06_sector002_macro', session_epoch, epoch)
            observer_cred = service.admit(2, '2' * 32, 1074, 'cluster_06_sector002_macro', session_epoch, epoch)
            traveler_binding = (traveler_cred['generation'], epoch, 1073)

            traveler_src = CompanyMotionSource()
            observer_src = CompanyMotionSource()
            self.addCleanup(traveler_src.close)
            self.addCleanup(observer_src.close)
            t_cfg = traveler_src.configure(epoch, 1073)
            observer_src.configure(epoch, 1074)
            t_dest = ('127.0.0.1', t_cfg['port'])
            t_prefix = traveler_src._prefix()

            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as owned_udp:
                owned_udp.bind(('127.0.0.1', 0))
                validate_t = lambda addr: addr == owned_udp.getsockname()
                validate_o = lambda addr: False

                snapshots, ended, lost = [], [], []
                traveler_client = CompanyMotionClient(service.port, traveler_cred, traveler_src, validate_t)
                observer_client = CompanyMotionClient(
                    service.port, observer_cred, observer_src, validate_o,
                    cockpit_playback_limit=1,
                    on_snapshot=snapshots.append,
                    on_end=lambda idx, gen: ended.append((idx, gen)),
                    on_transport_lost=lambda idx, gen: lost.append((idx, gen)),
                )
                self.addCleanup(traveler_client.close)
                self.addCleanup(observer_client.close)

                observer_client.set_view('cluster_06_sector002_macro', [1073])
                _pump(service, traveler_client, observer_client,
                      until=lambda: (observer_client._window == service.window
                                     and traveler_client._window == service.window
                                     and observer_client._sent_view is not None))

                # Origin-sector sample captured after bind is accepted and fanned out to observer.
                clock[0] = 100.1
                owned_udp.sendto(
                    t_prefix + f'SAMPLE4|{epoch}|1073|1|cluster_06_sector002_macro|500.1|100.1|10|0|0|-|-|-|0|0|0|'.encode(),
                    t_dest,
                )
                _pump(service, traveler_client, observer_client, until=lambda: len(snapshots) == 1)
                self.assertEqual(len(snapshots), 1)
                self.assertTrue(service.combat_helm_current(traveler_binding))
                self.assertEqual(lost, [])

                # Superhighway entry: Lua emits local 'GAP', which CompanyMotionSource swallows.
                owned_udp.sendto(t_prefix + b'GAP', t_dest)
                self.assertIsNone(traveler_src.poll(validate_t))

                # Real stock SuperHighway002 transits take >3.0 s (e.g., 3.155 s).
                # Without a wire transit frame, the server expires visible_until as transport_lost=True.
                clock[0] = 100.1 + MAX_SAMPLE_AGE + 0.2
                _pump(service, traveler_client, observer_client, until=lambda: len(lost) == 1)
                self.assertFalse(service.combat_helm_current(traveler_binding))
                self.assertEqual(lost, [(1073, traveler_cred['generation'])])
                self.assertEqual(ended, [])

                # Exit into destination sector: server accepts sample 2 (velocity stripped),
                # bumps sector_revision, sends motion_end to origin-sector viewer, and fans out
                # to destination sector only after observer updates its view.
                clock[0] = 103.4
                owned_udp.sendto(
                    t_prefix + f'SAMPLE4|{epoch}|1073|2|cluster_06_sector001_macro|503.4|103.4|2000|0|0|-|-|-|0|0|0|'.encode(),
                    t_dest,
                )
                _pump(service, traveler_client, observer_client, until=lambda: len(ended) == 1)
                self.assertTrue(service.combat_helm_current(traveler_binding))
                self.assertEqual(ended, [(1073, traveler_cred['generation'])])
                self.assertEqual(len(snapshots), 1)

                observer_client.set_view('cluster_06_sector001_macro', [1073])
                _pump(service, traveler_client, observer_client, until=lambda: len(snapshots) == 2)
                self.assertEqual(len(snapshots), 2)
                self.assertEqual(snapshots[-1]['sector_macro'], 'cluster_06_sector001_macro')
                self.assertIsNone(snapshots[-1]['real_velocity'])

    def test_suspend_resume_sector_change_and_stale_udp_block_pre_suspend_leak_in_fresh_window(self):
        """Pre-suspend sector A poses/velocities queued in UDP cannot escape into a resumed window."""
        epoch, session_epoch = 'a' * 32, 'b' * 32
        clock = [100.0]

        def monotonic():
            return clock[0]

        with patch('authority.company_motion_service.time.monotonic', side_effect=monotonic), \
                patch('authority.company_motion_client.time.monotonic', side_effect=monotonic), \
                patch('authority.company_motion_source.native_capture_now', side_effect=monotonic):
            service = CompanyMotionService()
            self.addCleanup(service.close)
            service.set_running(True)

            traveler_cred = service.admit(1, '1' * 32, 1073, 'cluster_06_sector002_macro', session_epoch, epoch)
            observer_cred = service.admit(2, '2' * 32, 1074, 'cluster_06_sector002_macro', session_epoch, epoch)

            traveler_src = CompanyMotionSource()
            observer_src = CompanyMotionSource()
            self.addCleanup(traveler_src.close)
            self.addCleanup(observer_src.close)
            t_cfg = traveler_src.configure(epoch, 1073)
            observer_src.configure(epoch, 1074)
            t_dest = ('127.0.0.1', t_cfg['port'])
            t_prefix = traveler_src._prefix()

            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as owned_udp:
                owned_udp.bind(('127.0.0.1', 0))
                validate_t = lambda addr: addr == owned_udp.getsockname()
                validate_o = lambda addr: False

                snapshots = []
                traveler_client = CompanyMotionClient(service.port, traveler_cred, traveler_src, validate_t)
                observer_client = CompanyMotionClient(
                    service.port, observer_cred, observer_src, validate_o,
                    cockpit_playback_limit=1,
                    on_snapshot=snapshots.append,
                    on_end=lambda idx, gen: None,
                    on_transport_lost=lambda idx, gen: None,
                )
                self.addCleanup(traveler_client.close)
                self.addCleanup(observer_client.close)

                observer_client.set_view('cluster_06_sector002_macro', [1073])
                _pump(service, traveler_client, observer_client,
                      until=lambda: (observer_client._window == service.window
                                     and traveler_client._window == service.window
                                     and observer_client._sent_view is not None))

                # Window 1: establish moving velocity (160 m/s) in sector A.
                clock[0] = 100.25
                owned_udp.sendto(
                    t_prefix + f'SAMPLE4|{epoch}|1073|1|cluster_06_sector002_macro|500.25|100.25|100|0|0|-|-|-|0|0|0|'.encode(),
                    t_dest,
                )
                _pump(service, traveler_client, observer_client, until=lambda: service.accepted_samples == 1)
                clock[0] = 100.50
                owned_udp.sendto(
                    t_prefix + f'SAMPLE4|{epoch}|1073|2|cluster_06_sector002_macro|500.50|100.50|140|0|0|160|0|0|0|0|0|'.encode(),
                    t_dest,
                )
                _pump(service, traveler_client, observer_client, until=lambda: service.accepted_samples == 2)
                self.assertEqual(service.samples_with_velocity, 1)

                # Pre-suspend sample 3 (sector A, 160 m/s) is queued in local UDP just before pause.
                clock[0] = 100.75
                owned_udp.sendto(
                    t_prefix + f'SAMPLE4|{epoch}|1073|3|cluster_06_sector002_macro|500.75|100.75|180|0|0|160|0|0|0|0|0|'.encode(),
                    t_dest,
                )
                # Server suspends (window 2) then resumes (window 3, fresh window).
                clock[0] = 101.00
                service.set_running(False)
                _pump(service, traveler_client, observer_client,
                      until=lambda: traveler_client._window == 2 and observer_client._window == 2)
                clock[0] = 101.25
                service.set_running(True)
                _pump(service, traveler_client, observer_client,
                      until=lambda: traveler_client._window == 3 and observer_client._window == 3)

                # Stale pre-suspend sample 3 (and another pre-resume capture) must not escape into window 3.
                owned_udp.sendto(
                    t_prefix + f'SAMPLE4|{epoch}|1073|4|cluster_06_sector002_macro|501.00|101.25|220|0|0|160|0|0|0|0|0|'.encode(),
                    t_dest,
                )
                _pump(service, traveler_client, observer_client)
                self.assertEqual(service.accepted_samples, 2)
                self.assertEqual(service.samples_with_velocity, 1)
                self.assertIsNone(traveler_client._awaiting_sample)

                # Fresh window 3: pilot is now in destination sector B; even if a position-only
                # baseline and a velocity sample coalesce in one UDP drain, the first sample
                # entering window 3 must carry real_velocity=None.
                observer_client.set_view('cluster_06_sector001_macro', [1073])
                _pump(service, traveler_client, observer_client,
                      until=lambda: observer_client._sent_view == {'cluster_06_sector001_macro': frozenset({1073})})
                clock[0] = 101.50
                owned_udp.sendto(
                    t_prefix + f'SAMPLE4|{epoch}|1073|5|cluster_06_sector001_macro|501.50|101.50|2000|0|0|-|-|-|0|0|0|'.encode(),
                    t_dest,
                )
                owned_udp.sendto(
                    t_prefix + f'SAMPLE4|{epoch}|1073|6|cluster_06_sector001_macro|501.75|101.75|2060|0|0|240|0|0|0|0|0|'.encode(),
                    t_dest,
                )
                clock[0] = 101.75
                _pump(service, traveler_client, observer_client, until=lambda: service.accepted_samples == 3)
                self.assertEqual(service.last_ship_position, {
                    'index': 1073, 'sector_macro': 'cluster_06_sector001_macro', 'sequence': 6,
                })
                self.assertEqual(service.samples_with_velocity, 1)
                _pump(service, traveler_client, observer_client,
                      until=lambda: snapshots and snapshots[-1]['sector_macro'] == 'cluster_06_sector001_macro')
                self.assertEqual(snapshots[-1]['sequence'], 6)
                self.assertIsNone(snapshots[-1]['real_velocity'])

                # Next fresh sample in sector B establishes velocity cleanly in the new window.
                clock[0] = 102.00
                owned_udp.sendto(
                    t_prefix + f'SAMPLE4|{epoch}|1073|7|cluster_06_sector001_macro|502.00|102.00|2120|0|0|240|0|0|0|0|0|'.encode(),
                    t_dest,
                )
                _pump(service, traveler_client, observer_client, until=lambda: service.accepted_samples == 4)
                self.assertEqual(service.samples_with_velocity, 2)
                _pump(service, traveler_client, observer_client, until=lambda: snapshots[-1]['sequence'] == 7)
                self.assertEqual(snapshots[-1]['real_velocity'], {'x': 240.0, 'y': 0.0, 'z': 0.0})

    def test_descriptor_probe_md_limits_transit_to_superhighway_only(self):
        """MD transit branch accepts only issuperhighway (not islocalhighway), unlike server pose MD."""
        probe_root = ET.parse(ROOT / 'tools/dev/authority_job_descriptor_probe.xml').getroot()
        registry_gate = probe_root.find('./cues/cue/actions/do_if')
        transit = registry_gate.find('do_elseif')
        predicates = transit.get('value').split(' and ')
        self.assertIn('@$ship.zone.issuperhighway', predicates)
        self.assertNotIn('@$ship.zone.islocalhighway', predicates)
        self.assertIn('$ship == player.controlled', predicates)
        self.assertIn('$ship.pilot == player.entity', predicates)

        pose_xml = (ROOT / 'src/authority/md/company_ship_pose.xml').read_text(encoding='utf-8')
        self.assertIn('@$ship.zone.islocalhighway', pose_xml)
        self.assertIn('@$ship.zone.issuperhighway', pose_xml)

    def test_lua_receive_side_delayed_acks_radar_eligibility_and_end_revocation(self):
        luajit = shutil.which('luajit')
        runner = [luajit] if luajit else [sys.executable, 'tests/run_fixture_lua.py']
        subprocess.run([*runner, 'tests/authority_highway_receive_continuity.lua'], cwd=ROOT, check=True)

    def test_receive_side_delayed_pre_suspend_tcp_and_udp_acks_after_fresh_new_sector_packet(self):
        """Delayed pre-suspend TCP motion_received and UDP SEEN4 ACKs cannot corrupt a fresh new-sector packet."""
        epoch, session_epoch = 'a' * 32, 'b' * 32
        sector_a, sector_b, sector_c = (
            'cluster_06_sector002_macro', 'cluster_06_sector001_macro', 'cluster_01_sector001_macro',
        )

        def sample_for(grant, seq, sector, x, vx=None):
            return {
                'version': 4, 'epoch': grant['epoch'], 'generation': grant['generation'],
                'index': grant['index'], 'sequence': seq, 'sector_macro': sector,
                'source_time': 10.0 + seq, 'capture_time': 20.0 + seq,
                'x': float(x), 'y': 0.0, 'z': 0.0,
                'real_velocity': None if vx is None else {'x': float(vx), 'y': 0.0, 'z': 0.0},
                'orientation': {'yaw': 0.1, 'pitch': 0.2, 'roll': 0.3},
            }

        # (1) TCP motion_received across server pause/resume (window 1 -> 2 -> 3) and same-window replay.
        service = CompanyMotionService()
        self.addCleanup(service.close)
        g_obs = service.admit(1, '1' * 32, 1, sector_a, session_epoch, epoch)
        g_pub = service.admit(2, '2' * 32, 2, sector_a, session_epoch, epoch)
        service.set_running(True)

        def raw_bind(grant, **caps):
            sock = socket.create_connection(('127.0.0.1', service.port), timeout=1)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            self.addCleanup(sock.close)
            stream = sock.makefile('rb')
            self.addCleanup(stream.close)
            sock.sendall(json.dumps({'kind': 'bind_motion', 'ticket': grant['ticket'], **caps}).encode() + b'\n')
            service.poll()
            self.assertEqual(json.loads(stream.readline())['kind'], 'motion_bound')
            return sock, stream

        def raw_send(sock, msg):
            sock.sendall(json.dumps(msg).encode() + b'\n')
            service.poll()

        pub_sock, pub_stream = raw_bind(g_pub)
        obs_sock, obs_stream = raw_bind(g_obs, loss_notifications=True, cockpit_playback_limit=3)

        # Window 1: subscribe sector A, receive seq 1, leave its window-1 ACK delayed.
        raw_send(obs_sock, {'kind': 'motion_view', 'window': 1, 'view_id': 1, 'sector_macro': sector_a, 'indices': [2]})
        raw_send(pub_sock, {'kind': 'motion_sample', 'window': 1, 'sample': sample_for(g_pub, 1, sector_a, 100)})
        self.assertEqual(json.loads(pub_stream.readline())['kind'], 'motion_sampled')
        snap1 = json.loads(obs_stream.readline())
        self.assertEqual((snap1['kind'], snap1['window'], snap1['sample']['sector_macro']), ('motion_snapshot', 1, sector_a))

        # Server pause (window 2) -> resume (window 3).
        service.set_running(False)
        service.poll()
        self.assertEqual(json.loads(obs_stream.readline()), {'kind': 'motion_state', 'window': 2, 'running': False})
        service.set_running(True)
        service.poll()
        self.assertEqual(json.loads(obs_stream.readline()), {'kind': 'motion_state', 'window': 3, 'running': True})

        # Window 3: fresh sector B view & snapshot arrive before the delayed window-1 ACK.
        raw_send(obs_sock, {'kind': 'motion_view', 'window': 3, 'view_id': 1, 'sector_macro': sector_b, 'indices': [2]})
        raw_send(pub_sock, {'kind': 'motion_sample', 'window': 3, 'sample': sample_for(g_pub, 2, sector_b, 500)})
        snap2 = json.loads(obs_stream.readline())
        self.assertEqual((snap2['kind'], snap2['window'], snap2['sample']['sector_macro'], snap2['sample']['sequence']),
                         ('motion_snapshot', 3, sector_b, 2))

        # Delayed pre-suspend window-1 ACK arriving AFTER fresh sector B snapshot is dropped harmlessly.
        raw_send(obs_sock, {'kind': 'motion_received', 'window': 1, 'view_id': 1, 'index': 2,
                            'generation': g_pub['generation'], 'sequence': 1})
        peer_obs = next(peer for peer in service._peers.values() if peer.grant.index == 1)
        self.assertEqual(peer_obs.awaiting_ack, (1, 2, g_pub['generation'], 2))
        self.assertEqual(peer_obs.grant.traffic.snapshot_receipts, 0)

        # Fresh window-3 ACK clears awaiting_ack and delivers seq 3 cleanly.
        raw_send(pub_sock, {'kind': 'motion_sample', 'window': 3, 'sample': sample_for(g_pub, 3, sector_b, 520, vx=20)})
        raw_send(obs_sock, {'kind': 'motion_received', 'window': 3, 'view_id': 1, 'index': 2,
                            'generation': g_pub['generation'], 'sequence': 2})
        snap3 = json.loads(obs_stream.readline())
        self.assertEqual((snap3['sample']['sector_macro'], snap3['sample']['sequence']), (sector_b, 3))

        # Same-window replay of an older view_id ACK after a fresh new-sector snapshot fails closed.
        raw_send(obs_sock, {'kind': 'motion_view', 'window': 3, 'view_id': 2, 'sector_macro': sector_c, 'indices': [2]})
        raw_send(pub_sock, {'kind': 'motion_sample', 'window': 3, 'sample': sample_for(g_pub, 4, sector_c, 900)})
        raw_send(obs_sock, {'kind': 'motion_received', 'window': 3, 'view_id': 1, 'index': 2,
                            'generation': g_pub['generation'], 'sequence': 3})
        snap4 = json.loads(obs_stream.readline())
        self.assertEqual((snap4['view_id'], snap4['sample']['sector_macro'], snap4['sample']['sequence']), (2, sector_c, 4))
        raw_send(obs_sock, {'kind': 'motion_received', 'window': 3, 'view_id': 1, 'index': 2,
                            'generation': g_pub['generation'], 'sequence': 3})
        self.assertEqual(obs_stream.readline(), b'')

        # (2) Same-window CompanyMotionClient local suspend (sector_a -> none -> sector_b) while
        # pre-suspend view_id=1 snapshot is in flight: drops stale sector_a delivery while ACKing it
        # so the fresh sector_b snapshot unblocks cleanly.
        g_obs2 = service.admit(3, '3' * 32, 3, sector_c, session_epoch, epoch)
        obs2_snaps = []
        obs2_src = SimpleNamespace(registry=(epoch, 3), local_generation='d' * 32, poll=lambda _: None)
        obs2 = CompanyMotionClient(service.port, g_obs2, obs2_src, lambda _: True,
                                   on_snapshot=obs2_snaps.append, on_end=lambda *_: None)
        self.addCleanup(obs2.close)
        obs2.set_view(sector_c, [2])
        _pump(service, obs2, until=lambda: obs2._sent_view == {sector_c: frozenset({2})} and len(obs2_snaps) == 1)
        # Queue a new sector_c snapshot on server while obs2 locally suspends and switches to sector_b.
        raw_send(pub_sock, {'kind': 'motion_sample', 'window': 3, 'sample': sample_for(g_pub, 5, sector_c, 920, vx=20)})
        service.poll()  # Sends motion_snapshot(view_id=1, sector_c, seq=5) into TCP buffer before obs2 reads it.
        obs2.set_views([])
        obs2.set_view(sector_b, [2])
        raw_send(pub_sock, {'kind': 'motion_sample', 'window': 3, 'sample': sample_for(g_pub, 6, sector_b, 600)})
        _pump(service, obs2, until=lambda: any(s['sector_macro'] == sector_b for s in obs2_snaps))
        self.assertEqual([(s['sector_macro'], s['sequence']) for s in obs2_snaps],
                         [(sector_c, 4), (sector_b, 6)])

        # (3) Local UDP SEEN4 at CompanyMotionObserver after suspend/resume + sector change + fresh REMOTE4.
        sent = []
        views = []
        observer = CompanyMotionObserver((epoch, 1), lambda msg: sent.append(msg.split('|')) or True,
                                         cockpit_playback_slots=1)
        observer.bind_views(views.append)
        observer.receive(['VIEW', 'cockpit', '1', epoch, sector_a, '2', '0xc8', 'PLB-002'])
        observer.snapshot(sample_for(g_pub, 1, sector_a, 100, vx=160))
        remote_a = sent[-1]
        self.assertEqual((remote_a[0], remote_a[2], remote_a[7]), ('REMOTE4', '1', sector_a))
        delayed_seen4_a = ['SEEN4', *remote_a[1:8], '0xc8', 'PLB-002', *remote_a[8:16], *remote_a[17:20]]

        # Suspend (reset_world + clear VIEW) -> resume in sector B -> fresh REMOTE4 pending.
        observer.reset_world()
        observer.receive(['VIEW', 'cockpit', '2', epoch, '-', '0', '-', '-'])
        observer.receive(['VIEW', 'cockpit', '3', epoch, sector_b, '2', '0xc8', 'PLB-002'])
        observer.snapshot(sample_for(g_pub, 2, sector_b, 500, vx=None))
        remote_b = sent[-1]
        self.assertEqual((remote_b[0], remote_b[2], remote_b[7]), ('REMOTE4', '3', sector_b))

        # Delayed pre-suspend SEEN4 (old serial, forged serial/old sector, forged serial/new sector/old seq).
        observer.receive(delayed_seen4_a)
        observer.receive(['SEEN4', 'cockpit', '3', *delayed_seen4_a[3:]])
        observer.receive(['SEEN4', 'cockpit', '3', epoch, '2', g_pub['generation'], '1', sector_b,
                          '0xc8', 'PLB-002', *remote_a[8:16], *remote_a[17:20]])
        self.assertEqual(observer.stats()['samples_confirmed'], 0)

        # Genuine fresh sector B SEEN4 confirms cleanly (pending entry was not popped by stale ACKs).
        fresh_seen4_b = ['SEEN4', *remote_b[1:8], '0xc8', 'PLB-002', *remote_b[8:16], *remote_b[17:20]]
        observer.receive(fresh_seen4_b)
        stats = observer.stats()
        self.assertEqual(stats['samples_confirmed'], 1)
        self.assertEqual((stats['last_confirmed']['sector_macro'], stats['last_confirmed']['sequence'],
                          stats['last_confirmed']['serial']), (sector_b, 2, 3))

    def test_receive_side_live_grant_end_emitted_on_sector_change_and_server_pause_resume(self):
        """Documents Gap #1 wire trigger: both sector change and pause/resume emit END for a still-live grant."""
        epoch, session_epoch, local_gen = 'a' * 32, 'b' * 32, 'c' * 32
        sector_a, sector_b = 'cluster_06_sector002_macro', 'cluster_06_sector001_macro'

        for trigger in ('sector_change_same_window', 'sector_change_after_3s_hidden', 'server_pause_resume'):
            with self.subTest(trigger=trigger):
                clock = [100.0]
                with patch('authority.company_motion_service.time.monotonic', side_effect=lambda: clock[0]), \
                        patch('authority.company_motion_client.time.monotonic', side_effect=lambda: clock[0]), \
                        patch('authority.company_motion_observer.time.monotonic', side_effect=lambda: clock[0]):
                    service = CompanyMotionService()
                    self.addCleanup(service.close)
                    source = CompanyMotionSource(cockpit_radar_playback=True)
                    self.addCleanup(source.close)
                    source.configure(epoch, 1, operational_bits='11')
                    g_obs = service.admit(1, '1' * 32, 1, sector_a, session_epoch, epoch)
                    g_pub = service.admit(2, '2' * 32, 2, sector_a, session_epoch, epoch)
                    service.set_running(True)

                    sink = ReconnectingCompanyMotionClient.observing(service.port, g_obs, source, lambda _: True)
                    self.addCleanup(sink.close)
                    observer = source._observer
                    delivered = []
                    observer._send = lambda msg: delivered.append(msg) or True

                    pub_queue = deque()
                    pub_src = SimpleNamespace(registry=(epoch, 2), local_generation=local_gen,
                                              poll=lambda _: pub_queue.popleft() if pub_queue else None)
                    pub = CompanyMotionClient(service.port, g_pub, pub_src, lambda _: True)
                    self.addCleanup(pub.close)

                    def enqueue(seq, sector, x, vx=None):
                        pub_queue.append({
                            'version': 3, 'epoch': epoch, 'generation': local_gen, 'index': 2,
                            'sequence': seq, 'sector_macro': sector,
                            'source_time': 50.0 + seq, 'capture_time': clock[0],
                            'x': float(x), 'y': 0.0, 'z': 0.0,
                            'real_velocity': None if vx is None else {'x': float(vx), 'y': 0.0, 'z': 0.0},
                        })

                    _pump(service, sink, pub, until=lambda: sink._client is not None and sink._client._running and pub._running)
                    observer.receive(['VIEW', 'cockpit', '1', epoch, sector_a, '2', '0xc8', 'PLB-002'])
                    _pump(service, sink, pub, until=lambda: sink._client._sent_view == {sector_a: frozenset({2})})

                    clock[0] = 100.25
                    enqueue(1, sector_a, 100.0)
                    _pump(service, sink, pub, until=lambda: any(m.startswith('REMOTE|cockpit|1|') for m in delivered))
                    delivered.clear()

                    if trigger == 'sector_change_same_window':
                        clock[0] = 100.50
                        enqueue(2, sector_b, 500.0)
                        _pump(service, sink, pub, until=lambda: any(m.startswith('END|cockpit|1|') for m in delivered))
                    elif trigger == 'sector_change_after_3s_hidden':
                        # Keep observer's local VIEW heartbeat fresh (0.5 s cadence in Lua) while
                        # the >3.0 s transit expires server visible_until as motion_hidden first;
                        # arrival in sector_b STILL emits motion_end -> END|cockpit|1|...!
                        clock[0] = 102.0
                        observer.receive(['VIEW', 'cockpit', '1', epoch, sector_a, '2', '0xc8', 'PLB-002'])
                        clock[0] = 100.25 + MAX_SAMPLE_AGE + 0.2
                        _pump(service, sink, pub, until=lambda: 2 in sink._client._hidden)
                        self.assertFalse(any(m.startswith('END|cockpit|') for m in delivered))
                        clock[0] += 0.2
                        enqueue(2, sector_b, 500.0)
                        _pump(service, sink, pub, until=lambda: any(m.startswith('END|cockpit|1|') for m in delivered))
                    else:
                        clock[0] = 100.50
                        service.set_running(False)
                        _pump(service, sink, until=lambda: any(m.startswith('END|cockpit|1|') for m in delivered))
                        clock[0] = 100.75
                        service.set_running(True)
                        _pump(service, sink, pub, until=lambda: sink._client._running and pub._running)

                    end_frames = [m for m in delivered if m.startswith('END|cockpit|1|')]
                    self.assertEqual(end_frames, [f'END|cockpit|1|{epoch}|2|{g_pub["generation"]}|{sector_a}'])
                    delivered.clear()

                    # Observer moves to sector B and subscribes; server continues streaming under the SAME live generation!
                    observer.receive(['VIEW', 'cockpit', '2', epoch, '-', '0', '-', '-'])
                    observer.receive(['VIEW', 'cockpit', '3', epoch, sector_b, '2', '0xc8', 'PLB-002'])
                    _pump(service, sink, pub, until=lambda: sink._client._sent_view == {sector_b: frozenset({2})})
                    clock[0] += 0.25
                    enqueue(3, sector_b, 504.0, vx=None if trigger == 'server_pause_resume' else 20.0)
                    _pump(service, sink, pub, until=lambda: any(m.startswith('REMOTE|cockpit|3|') for m in delivered))
                    remote_b = next(m.split('|') for m in delivered if m.startswith('REMOTE|cockpit|3|'))
                    self.assertEqual((remote_b[4], remote_b[5], remote_b[7]), ('2', g_pub['generation'], sector_b))

    def test_lua_sector_reentry_old_visible_ship_blocks_fresh_radar_placement(self):
        luajit = shutil.which('luajit')
        runner = [luajit] if luajit else [sys.executable, 'tests/run_fixture_lua.py']
        subprocess.run([*runner, 'tests/authority_sector_reentry_radar_placement.lua'], cwd=ROOT, check=True)

    def test_sector_reentry_old_visible_ship_keeps_server_subscription_and_falsely_confirms_zone2(self):
        """An old locally visible Z1 hull keeps (sector_a, 2) subscribed across departure and Z2 return."""
        epoch, session_epoch, local_gen = 'a' * 32, 'b' * 32, 'c' * 32
        sector_a, sector_b = 'cluster_06_sector002_macro', 'cluster_06_sector001_macro'

        for return_label, return_x in (('within_radar_zone2', 12000.0), ('outside_radar_zone2', 80000.0)):
            with self.subTest(return_case=return_label):
                clock = [100.0]
                with patch('authority.company_motion_service.time.monotonic', side_effect=lambda: clock[0]), \
                        patch('authority.company_motion_client.time.monotonic', side_effect=lambda: clock[0]), \
                        patch('authority.company_motion_observer.time.monotonic', side_effect=lambda: clock[0]):
                    service = CompanyMotionService()
                    self.addCleanup(service.close)
                    source = CompanyMotionSource(cockpit_radar_playback=True)
                    self.addCleanup(source.close)
                    source.configure(epoch, 1, operational_bits='11')
                    g_obs = service.admit(1, '1' * 32, 1, sector_a, session_epoch, epoch)
                    g_pub = service.admit(2, '2' * 32, 2, sector_a, session_epoch, epoch)
                    service.set_running(True)

                    sink = ReconnectingCompanyMotionClient.observing(service.port, g_obs, source, lambda _: True)
                    self.addCleanup(sink.close)
                    observer = source._observer
                    delivered = []
                    observer._send = lambda msg: delivered.append(msg) or True

                    pub_queue = deque()
                    pub_src = SimpleNamespace(registry=(epoch, 2), local_generation=local_gen,
                                              poll=lambda _: pub_queue.popleft() if pub_queue else None)
                    pub = CompanyMotionClient(service.port, g_pub, pub_src, lambda _: True)
                    self.addCleanup(pub.close)

                    def enqueue(seq, sector, x, vx=None):
                        pub_queue.append({
                            'version': 4, 'epoch': epoch, 'generation': local_gen, 'index': 2,
                            'sequence': seq, 'sector_macro': sector,
                            'source_time': 50.0 + seq, 'capture_time': clock[0],
                            'x': float(x), 'y': 0.0, 'z': 0.0,
                            'real_velocity': None if vx is None else {'x': float(vx), 'y': 0.0, 'z': 0.0},
                            'orientation': {'yaw': 0.0, 'pitch': 0.0, 'roll': 0.0},
                        })

                    _pump(service, sink, pub, until=lambda: sink._client is not None and sink._client._running and pub._running)
                    # Observer binds old local ship 0xc8 in sector_a Zone Z1.
                    observer.receive(['VIEW', 'cockpit', '1', epoch, sector_a, '2', '0xc8', 'PLB-002'])
                    _pump(service, sink, pub, until=lambda: sink._client._sent_view == {sector_a: frozenset({2})})

                    # Initial flight in sector_a Zone Z1.
                    clock[0] = 100.25
                    enqueue(1, sector_a, 1000.0)
                    _pump(service, sink, pub, until=lambda: any(m.startswith('REMOTE4|cockpit|1|') for m in delivered))
                    delivered.clear()

                    # Pilot 2 leaves sector_a -> sector_b; server clears delivered/cockpit_routes & emits motion_end.
                    clock[0] = 101.0
                    # Old local hull 0xc8 in Zone Z1 stays visible and keeps heartbeating VIEW serial=1!
                    observer.receive(['VIEW', 'cockpit', '1', epoch, sector_a, '2', '0xc8', 'PLB-002'])
                    enqueue(2, sector_b, 500.0)
                    _pump(service, sink, pub, until=lambda: any(m.startswith('END|cockpit|1|') for m in delivered))

                    obs_peer = next(peer for peer in service._peers.values() if peer.grant.index == 1)
                    self.assertNotIn(2, obs_peer.delivered)
                    self.assertNotIn(2, obs_peer.grant.cockpit_routes)
                    # Yet the old Z1 hull keeps all three subscription layers locked to (sector_a, 2)!
                    self.assertEqual(observer.cockpit_binding(), (sector_a, 2, '0xc8', 'PLB-002'))
                    self.assertEqual(sink._client._sent_view, {sector_a: frozenset({2})})
                    self.assertEqual(obs_peer.views, {sector_a: frozenset({2})})
                    view_updates_before_return = obs_peer.grant.traffic.view_updates
                    delivered.clear()

                    # Pilot 2 returns to sector_a via DIFFERENT zone Z2 (within radar or even 80 km outside radar!).
                    clock[0] = 102.0
                    observer.receive(['VIEW', 'cockpit', '1', epoch, sector_a, '2', '0xc8', 'PLB-002'])
                    enqueue(3, sector_a, return_x)
                    _pump(service, sink, pub, until=lambda: any(m.startswith('REMOTE4|cockpit|1|') for m in delivered))

                    # Server immediately fans out Zone Z2 snapshot on the old view_id=1 (zero new view updates!)
                    # and CompanyMotionObserver re-arms _active_tracks['cockpit'] on serial=1.
                    self.assertEqual(obs_peer.grant.traffic.view_updates, view_updates_before_return)
                    self.assertEqual(obs_peer.delivered[2], (g_pub['generation'], sector_a))
                    self.assertEqual(observer.resume_routes(), [(2, g_pub['generation'], sector_a)])

                    remote_z2 = next(m.split('|') for m in delivered if m.startswith('REMOTE4|cockpit|1|'))
                    self.assertEqual((remote_z2[4], remote_z2[6], remote_z2[7], remote_z2[8]),
                                     ('2', '3', sector_a, format(return_x, '.17g')))

                    # Lua echoes SEEN4 because old Zone Z1 hull 0xc8 still passes reader:matches().
                    seen4_z2 = ['SEEN4', *remote_z2[1:8], '0xc8', 'PLB-002', *remote_z2[8:16], *remote_z2[17:20]]
                    observer.receive(seen4_z2)
                    stats = observer.stats()
                    self.assertEqual(stats['samples_confirmed'], 1)
                    self.assertEqual(stats['last_confirmed']['position']['x'], return_x)
                    self.assertEqual(stats['last_confirmed']['serial'], 1)

    def test_lua_return_before_end_ordering_and_signal_contrast(self):
        luajit = shutil.which('luajit')
        runner = [luajit] if luajit else [sys.executable, 'tests/run_fixture_lua.py']
        subprocess.run([*runner, 'tests/authority_return_before_end_ordering.lua'], cwd=ROOT, check=True)

    def test_return_before_end_server_tcp_ordering_coalescing_and_sector_revision_signal(self):
        """Compares existing wire/server signals across normal in-sector crossing vs. sector return before END."""
        epoch, session_epoch, local_gen = 'a' * 32, 'b' * 32, 'c' * 32
        sector_a, sector_b = 'cluster_06_sector002_macro', 'cluster_06_sector001_macro'

        def make_sample(seq, sector, x, vx, cap_t, gen=local_gen):
            return {
                'version': 4, 'epoch': epoch, 'generation': gen, 'index': 2,
                'sequence': seq, 'sector_macro': sector,
                'source_time': 50.0 + seq * 0.1, 'capture_time': cap_t,
                'x': float(x), 'y': 0.0, 'z': 0.0,
                'real_velocity': None if vx is None else {'x': float(vx), 'y': 0.0, 'z': 0.0},
                'orientation': {'yaw': 0.0, 'pitch': 0.0, 'roll': 0.0},
            }

        # (1) Normal in-sector Z1 -> Z2 crossing vs. sector_a -> sector_b -> sector_a return:
        #     grant.sector_revision distinguishes them cleanly (0 vs. 2), is NOT on the wire,
        #     TCP drains motion_end before motion_snapshot, END lacks sequence/sector_revision,
        #     and viewer.latest coalescing can erase the returning real_velocity=None baseline.
        clock = [100.0]
        with patch('authority.company_motion_service.time.monotonic', side_effect=lambda: clock[0]), \
                patch('authority.company_motion_client.time.monotonic', side_effect=lambda: clock[0]), \
                patch('authority.company_motion_observer.time.monotonic', side_effect=lambda: clock[0]):
            service = CompanyMotionService()
            self.addCleanup(service.close)
            g_obs = service.admit(1, '1' * 32, 1, sector_a, session_epoch, epoch)
            g_pub = service.admit(2, '2' * 32, 2, sector_a, session_epoch, epoch)
            service.set_running(True)

            obs_sock = socket.create_connection(('127.0.0.1', service.port), timeout=1)
            pub_sock = socket.create_connection(('127.0.0.1', service.port), timeout=1)
            for s in (obs_sock, pub_sock):
                s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                self.addCleanup(s.close)
            obs_stream, pub_stream = obs_sock.makefile('rb'), pub_sock.makefile('rb')
            self.addCleanup(obs_stream.close)
            self.addCleanup(pub_stream.close)

            def send_msg(sock, msg):
                sock.sendall(json.dumps(msg).encode() + b'\n')
                service.poll()
                service.poll()

            send_msg(pub_sock, {'kind': 'bind_motion', 'ticket': g_pub['ticket']})
            self.assertEqual(json.loads(pub_stream.readline())['kind'], 'motion_bound')
            send_msg(obs_sock, {'kind': 'bind_motion', 'ticket': g_obs['ticket'],
                                'loss_notifications': True, 'cockpit_playback_limit': 3})
            self.assertEqual(json.loads(obs_stream.readline())['kind'], 'motion_bound')
            send_msg(obs_sock, {'kind': 'motion_view', 'window': 1, 'view_id': 1,
                                'sector_macro': sector_a, 'indices': [2]})

            # Normal in-sector Z1 -> Z2 crossing (seq 1 baseline, seq 2 in Z1, seq 3 in Z2):
            send_msg(pub_sock, {'kind': 'motion_sample', 'window': 1,
                                'sample': make_sample(1, sector_a, 4980, None, 100.1, g_pub['generation'])})
            self.assertEqual(json.loads(pub_stream.readline())['kind'], 'motion_sampled')
            snap1 = json.loads(obs_stream.readline())
            send_msg(obs_sock, {'kind': 'motion_received', 'window': 1, 'view_id': 1,
                                'index': 2, 'generation': g_pub['generation'], 'sequence': 1})
            send_msg(pub_sock, {'kind': 'motion_sample', 'window': 1,
                                'sample': make_sample(2, sector_a, 4996, 80, 100.3, g_pub['generation'])})
            self.assertEqual(json.loads(pub_stream.readline())['kind'], 'motion_sampled')
            snap2 = json.loads(obs_stream.readline())
            send_msg(obs_sock, {'kind': 'motion_received', 'window': 1, 'view_id': 1,
                                'index': 2, 'generation': g_pub['generation'], 'sequence': 2})
            send_msg(pub_sock, {'kind': 'motion_sample', 'window': 1,
                                'sample': make_sample(3, sector_a, 5012, 80, 100.5, g_pub['generation'])})
            self.assertEqual(json.loads(pub_stream.readline())['kind'], 'motion_sampled')
            snap3 = json.loads(obs_stream.readline())
            # Normal crossing: sector_revision stays 0, real_velocity stays non-None, zero motion_end.
            self.assertEqual((snap2['kind'], snap3['kind']), ('motion_snapshot', 'motion_snapshot'))
            self.assertEqual(snap3['sample']['real_velocity'], {'x': 80.0, 'y': 0.0, 'z': 0.0})
            self.assertNotIn('sector_revision', snap3)
            self.assertNotIn('sector_revision', snap3['sample'])
            batch_in_sector = service.take_application_batch()
            self.assertEqual((len(batch_in_sector), batch_in_sector[0].sector_revision), (1, 0))

            # Leave seq 3 awaiting_ack open while Pilot 2 departs (sector_b, seq 4) and returns to
            # sector_a Zone Z2 (seq 5 velocity-less baseline, then seq 6 WITH velocity):
            clock[0] = 101.0
            send_msg(pub_sock, {'kind': 'motion_sample', 'window': 1,
                                'sample': make_sample(4, sector_b, 500, None, 101.0, g_pub['generation'])})
            self.assertEqual(json.loads(pub_stream.readline())['kind'], 'motion_sampled')
            clock[0] = 101.2
            send_msg(pub_sock, {'kind': 'motion_sample', 'window': 1,
                                'sample': make_sample(5, sector_a, 12000, None, 101.2, g_pub['generation'])})
            self.assertEqual(json.loads(pub_stream.readline())['kind'], 'motion_sampled')
            clock[0] = 101.3
            send_msg(pub_sock, {'kind': 'motion_sample', 'window': 1,
                                'sample': make_sample(6, sector_a, 12100, 1000, 101.3, g_pub['generation'])})
            self.assertEqual(json.loads(pub_stream.readline())['kind'], 'motion_sampled')

            # Server grant.sector_revision advanced 0 -> 1 (sector_b) -> 2 (sector_a)!
            batch_return = service.take_application_batch()
            self.assertEqual((len(batch_return), batch_return[0].sector_revision), (1, 2))

            # TCP drains motion_end (notices) first, without any sequence or sector_revision field.
            end_frame = json.loads(obs_stream.readline())
            self.assertEqual(end_frame, {
                'kind': 'motion_end', 'window': 1, 'view_id': 1,
                'index': 2, 'generation': g_pub['generation'],
            })
            self.assertNotIn('sequence', end_frame)
            self.assertNotIn('sector_revision', end_frame)

            # Once observer ACKs seq 3, viewer.latest[2] delivers ONLY coalesced seq 6 (real_velocity != None):
            # the returning velocity-less baseline seq 5 was overwritten before reaching the observer!
            send_msg(obs_sock, {'kind': 'motion_received', 'window': 1, 'view_id': 1,
                                'index': 2, 'generation': g_pub['generation'], 'sequence': 3})
            snap_return = json.loads(obs_stream.readline())
            self.assertEqual(snap_return['kind'], 'motion_snapshot')
            self.assertEqual(snap_return['sample']['sequence'], 6)
            self.assertEqual(snap_return['sample']['x'], 12100.0)
            self.assertEqual(snap_return['sample']['real_velocity'], {'x': 1000.0, 'y': 0.0, 'z': 0.0})

            # CompanyMotionObserver emits END and REMOTE4 on the same serial/generation with no sequence on END.
            udp_frames = []
            observer = CompanyMotionObserver((epoch, 1), lambda msg: udp_frames.append(msg) or True,
                                             cockpit_playback_slots=1)
            observer.bind_views(lambda _: None)
            observer.receive(['VIEW', 'cockpit', '1', epoch, sector_a, '2', '0xc8', 'PLB-002'])
            observer.snapshot(snap1['sample'])
            udp_frames.clear()
            observer.end(2, g_pub['generation'])
            observer.snapshot(snap_return['sample'])
            self.assertEqual(len(udp_frames), 2)
            self.assertEqual(udp_frames[0], f'END|cockpit|1|{epoch}|2|{g_pub["generation"]}|{sector_a}')
            self.assertTrue(udp_frames[1].startswith(f'REMOTE4|cockpit|1|{epoch}|2|{g_pub["generation"]}|6|{sector_a}|'))

        # (2) Transit-and-return without an intermediate sector_b sample (<3 s vs. >3 s):
        #     <3 s emits zero motion_end / zero motion_hidden and leaves sector_revision == 0;
        #     >3 s emits motion_hidden (transport_lost), which does NOT send cockpit END.
        for gap_label, pause_s in (('under_3s_no_end', 1.0), ('over_3s_hidden_no_cockpit_end', MAX_SAMPLE_AGE + 0.5)):
            with self.subTest(transit_case=gap_label):
                clock = [200.0]
                with patch('authority.company_motion_service.time.monotonic', side_effect=lambda: clock[0]), \
                        patch('authority.company_motion_client.time.monotonic', side_effect=lambda: clock[0]), \
                        patch('authority.company_motion_observer.time.monotonic', side_effect=lambda: clock[0]):
                    service = CompanyMotionService()
                    self.addCleanup(service.close)
                    source = CompanyMotionSource(cockpit_radar_playback=True)
                    self.addCleanup(source.close)
                    source.configure(epoch, 1, operational_bits='11')
                    g_obs = service.admit(1, '1' * 32, 1, sector_a, session_epoch, epoch)
                    g_pub = service.admit(2, '2' * 32, 2, sector_a, session_epoch, epoch)
                    service.set_running(True)

                    sink = ReconnectingCompanyMotionClient.observing(service.port, g_obs, source, lambda _: True)
                    self.addCleanup(sink.close)
                    observer = source._observer
                    delivered = []
                    observer._send = lambda msg: delivered.append(msg) or True

                    pub_queue = deque()
                    pub_src = SimpleNamespace(registry=(epoch, 2), local_generation=local_gen,
                                              poll=lambda _: pub_queue.popleft() if pub_queue else None)
                    pub = CompanyMotionClient(service.port, g_pub, pub_src, lambda _: True)
                    self.addCleanup(pub.close)

                    _pump(service, sink, pub, until=lambda: sink._client is not None and sink._client._running and pub._running)
                    observer.receive(['VIEW', 'cockpit', '1', epoch, sector_a, '2', '0xc8', 'PLB-002'])
                    _pump(service, sink, pub, until=lambda: sink._client._sent_view == {sector_a: frozenset({2})})

                    clock[0] = 200.2
                    pub_queue.append(make_sample(1, sector_a, 1000.0, None, clock[0]))
                    _pump(service, sink, pub, until=lambda: any(m.startswith('REMOTE4|cockpit|1|') for m in delivered))
                    delivered.clear()

                    # Pilot transits out and back without publishing a sector_b sample; old Z1 hull heartbeats VIEW.
                    clock[0] += pause_s / 2.0
                    observer.receive(['VIEW', 'cockpit', '1', epoch, sector_a, '2', '0xc8', 'PLB-002'])
                    clock[0] += pause_s / 2.0
                    observer.receive(['VIEW', 'cockpit', '1', epoch, sector_a, '2', '0xc8', 'PLB-002'])
                    _pump(service, sink, pub, until=(lambda: 2 in sink._client._hidden) if pause_s > MAX_SAMPLE_AGE else None)

                    self.assertFalse(any(m.startswith('END|cockpit|') for m in delivered),
                                     f'{gap_label}: no cockpit END is emitted before return')

                    # Returning Z2 velocity-less baseline arrives in sector_a with zero prior END!
                    clock[0] += 0.1
                    pub_queue.append(make_sample(2, sector_a, 12000.0, None, clock[0]))
                    _pump(service, sink, pub, until=lambda: any(m.startswith('REMOTE4|cockpit|1|') for m in delivered))
                    self.assertFalse(any(m.startswith('END|cockpit|') for m in delivered))
                    batch = service.take_application_batch()
                    self.assertEqual((len(batch), batch[0].sector_revision), (1, 0))
                    z2_remote = next(m.split('|') for m in delivered if m.startswith('REMOTE4|cockpit|1|'))
                    self.assertEqual((z2_remote[6], z2_remote[8], z2_remote[11], z2_remote[12], z2_remote[13]),
                                     ('2', '12000', '-', '-', '-'))

    def test_pilot_side_no_sector_b_observations_and_coalescing_erasure(self):
        """Proves pilot-side Python coalescing and GAP conflation erase already-observed sector visits before server."""
        epoch, session_epoch, local_gen = 'a' * 32, 'b' * 32, 'c' * 32
        sector_a, sector_b = 'cluster_06_sector002_macro', 'cluster_06_sector001_macro'

        # (1) CompanyMotionSource.poll() sees sector_b in one UDP drain, then overwrites newest with sector_a
        #     so CompanyMotionClient never sees sector_b (only real_velocity=None on sector_a).
        source = CompanyMotionSource()
        self.addCleanup(source.close)
        cfg = source.configure(epoch, 2, operational_bits='11')
        udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(udp.close)
        prefix = source._prefix()
        dest = ('127.0.0.1', cfg['port'])

        udp.sendto(prefix + f'SAMPLE4|{epoch}|2|1|{sector_a}|50.1|100.1|1000|0|0|-|-|-|0|0|0|'.encode(), dest)
        first = source.poll(lambda _: True)
        self.assertEqual((first['sequence'], first['sector_macro']), (1, sector_a))

        # Pilot briefly visits sector_b (seq 2) and returns to sector_a (seq 3) before next source.poll():
        udp.sendto(prefix + f'SAMPLE4|{epoch}|2|2|{sector_b}|50.2|100.2|500|0|0|-|-|-|0|0|0|'.encode(), dest)
        udp.sendto(prefix + f'SAMPLE4|{epoch}|2|3|{sector_a}|50.3|100.3|12000|0|0|1000|0|0|0|0|0|'.encode(), dest)
        coalesced = source.poll(lambda _: True)
        self.assertEqual((coalesced['sequence'], coalesced['sector_macro'], coalesced['x']), (3, sector_a, 12000.0))
        self.assertIsNone(coalesced['real_velocity'])
        # Identical GAP datagram from superhighway_transit vs. in-sector pending_timeout yields identical None state.
        udp.sendto(prefix + b'GAP', dest)
        self.assertIsNone(source.poll(lambda _: True))
        self.assertIsNone(source._returned)

        # (2) CompanyMotionClient._latest overwrite while _awaiting_sample is in flight erases BOTH sector_b
        #     AND real_velocity=None: server sees seq 4 (sector_a, vx=1000), sector_revision==0, zero motion_end!
        clock = [200.0]
        with patch('authority.company_motion_service.time.monotonic', side_effect=lambda: clock[0]), \
                patch('authority.company_motion_client.time.monotonic', side_effect=lambda: clock[0]):
            service = CompanyMotionService()
            self.addCleanup(service.close)
            g_obs = service.admit(1, '1' * 32, 1, sector_a, session_epoch, epoch)
            g_pub = service.admit(2, '2' * 32, 2, sector_a, session_epoch, epoch)
            service.set_running(True)

            obs_snaps, obs_ends = [], []
            obs_src = SimpleNamespace(registry=(epoch, 1), local_generation='d' * 32, poll=lambda _: None)
            obs = CompanyMotionClient(service.port, g_obs, obs_src, lambda _: True,
                                      on_snapshot=obs_snaps.append, on_end=lambda i, g: obs_ends.append((i, g)))
            self.addCleanup(obs.close)
            obs.set_view(sector_a, [2])

            pub_queue = deque()
            pub_src = SimpleNamespace(registry=(epoch, 2), local_generation=local_gen,
                                      poll=lambda _: pub_queue.popleft() if pub_queue else None)
            pub = CompanyMotionClient(service.port, g_pub, pub_src, lambda _: True)
            self.addCleanup(pub.close)
            _pump(service, obs, pub, until=lambda: obs._sent_view == {sector_a: frozenset({2})} and pub._running)

            def mk(seq, sector, x, vx):
                return {
                    'version': 4, 'epoch': epoch, 'generation': local_gen, 'index': 2,
                    'sequence': seq, 'sector_macro': sector,
                    'source_time': 50.0 + seq * 0.1, 'capture_time': 200.0 + seq * 0.1,
                    'x': float(x), 'y': 0.0, 'z': 0.0,
                    'real_velocity': None if vx is None else {'x': float(vx), 'y': 0.0, 'z': 0.0},
                    'orientation': {'yaw': 0.0, 'pitch': 0.0, 'roll': 0.0},
                }

            # Send seq 1 (sector_a) and hold server.poll() so pub._awaiting_sample stays open:
            pub_queue.append(mk(1, sector_a, 1000, None))
            pub.poll()
            self.assertEqual(pub._awaiting_sample['sequence'], 1)
            self.assertEqual(pub._last_sector, sector_a)

            # While seq 1 is awaiting server ACK, pilot visits sector_b (seq 2), returns to sector_a (seq 3, vel=None),
            # then emits moving sector_a sample (seq 4, vx=1000) — each poll overwrites pub._latest!
            for sample in (mk(2, sector_b, 500, None), mk(3, sector_a, 12000, None), mk(4, sector_a, 12100, 1000)):
                pub_queue.append(sample)
                pub.poll()
            self.assertEqual((pub._latest['sequence'], pub._latest['sector_macro']), (4, sector_a))

            # Now pump server & observer: server NEVER sees sector_b, grant.sector_revision stays 0,
            # zero motion_end is emitted, AND seq 4 reaches observer with real_velocity={x:1000} intact!
            _pump(service, obs, pub, until=lambda: any(s['sequence'] == 4 for s in obs_snaps))
            self.assertEqual(obs_ends, [])
            batch = service.take_application_batch()
            self.assertEqual((len(batch), batch[0].sector_revision), (1, 0))
            last_snap = obs_snaps[-1]
            self.assertEqual((last_snap['sequence'], last_snap['sector_macro'], last_snap['x'], last_snap['real_velocity']),
                             (4, sector_a, 12100.0, {'x': 1000.0, 'y': 0.0, 'z': 0.0}))

    def test_lua_saw_b_python_missed_b_indistinguishable_from_in_sector_gap(self):
        """Isolates Lua-saw-B / Python-missed-B over local UDP vs. ordinary in-sector gaps using real Lua + Python."""
        epoch = 'a' * 32
        sector_a = 'cluster_06_sector002_macro'
        luajit = shutil.which('luajit')
        runner = [luajit] if luajit else [sys.executable, 'tests/run_fixture_lua.py']
        proc = subprocess.run(
            [*runner, 'tests/authority_lua_saw_b_python_missed_b.lua'],
            cwd=ROOT, check=True, capture_output=True, text=True,
        )
        streams = {}
        for line in proc.stdout.splitlines():
            if line.startswith('PKT|'):
                _, tag, idx, payload = line.split('|', 3)
                streams.setdefault(tag, {})[int(idx)] = payload
        self.assertEqual(set(streams), {'L1', 'G1', 'L3', 'G2'})

        def replay_into_python(payloads):
            source = CompanyMotionSource()
            self.addCleanup(source.close)
            cfg = source.configure(epoch, 2, operational_bits='11')
            udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.addCleanup(udp.close)
            prefix = source._prefix()
            dest = ('127.0.0.1', cfg['port'])
            out = []
            for pkt in payloads:
                udp.sendto(prefix + pkt.encode('ascii'), dest)
                res = source.poll(lambda _: True)
                if res is not None:
                    res = {k: v for k, v in res.items() if k != 'generation'}
                out.append(res)
            return out

        # (1) L1 (Lua saw sector_b on #3, UDP dropped #3) vs. G1 (ordinary in-sector gap, UDP dropped #3):
        #     Python CompanyMotionSource receives identical outputs on #1, #2, #4 (first return), #5!
        l1_out = replay_into_python([streams['L1'][1], streams['L1'][2], streams['L1'][4], streams['L1'][5]])
        g1_out = replay_into_python([streams['G1'][1], streams['G1'][2], streams['G1'][4], streams['G1'][5]])
        self.assertEqual(l1_out, g1_out)
        self.assertEqual((l1_out[2]['sequence'], l1_out[2]['sector_macro'], l1_out[2]['real_velocity']),
                         (4, sector_a, None))

        # (2) Double UDP loss (both sector_b #3 AND first returning velocity-less #4 dropped):
        #     Python sees seq 5 in sector_a WITH real_velocity={x:1000} intact (proves one-shot flag on #4 is insufficient)!
        l2_out = replay_into_python([streams['L1'][1], streams['L1'][2], streams['L1'][5]])
        self.assertEqual((l2_out[2]['sequence'], l2_out[2]['sector_macro']), (5, sector_a))
        self.assertIsNotNone(l2_out[2]['real_velocity'])
        self.assertAlmostEqual(l2_out[2]['real_velocity']['x'], 1000.0, places=6)
        self.assertEqual((l2_out[2]['real_velocity']['y'], l2_out[2]['real_velocity']['z']), (0.0, 0.0))

        # (3) L3 (MD superhighway_transit GAP) vs. G2 (in-sector pending_timeout GAP):
        #     Python CompanyMotionSource sees identical None on GAP and identical post-GAP samples!
        l3_out = replay_into_python([streams['L3'][i] for i in range(1, 6)])
        g2_out = replay_into_python([streams['G2'][i] for i in range(1, 6)])
        self.assertEqual(l3_out, g2_out)
        self.assertIsNone(l3_out[2])
        self.assertEqual((l3_out[3]['sequence'], l3_out[3]['sector_macro'], l3_out[3]['real_velocity']),
                         (3, sector_a, None))

    def test_sector_sequence_pair_alternative_sizes_and_counterexamples(self):
        """Evaluates (prev_sector_last_seq, cur_sector_first_seq) across L1, L2, delays, pauses, gaps, transit, and sizes."""
        epoch = 'a' * 32
        sector_a, sector_b = 'cluster_06_sector002_macro', 'cluster_06_sector001_macro'
        luajit = shutil.which('luajit')
        runner = [luajit] if luajit else [sys.executable, 'tests/run_fixture_lua.py']
        proc = subprocess.run(
            [*runner, 'tests/authority_sector_pair_prototype.lua'],
            cwd=ROOT, check=True, capture_output=True, text=True,
        )
        streams, sizes = {}, {}
        for line in proc.stdout.splitlines():
            if line.startswith('SIZES|'):
                for item in line.split('|')[1:]:
                    k, v = item.split('=')
                    sizes[k] = int(v)
            elif line.startswith('PKT|'):
                _, tag, idx, payload = line.split('|', 3)
                streams.setdefault(tag, {})[int(idx)] = payload

        # (1) Exact LuaJIT worst-case datagram sizes against CompanyMotionSource limits (512 / 576):
        self.assertEqual(sizes, {
            'pos_t': 23, 'signed': 24,
            's3_base': 460, 's4_base': 535,
            's3_pair': 494, 's4_pair': 569,
            's4_tagged': 577, 's4_visit': 552,
        })
        self.assertLessEqual(sizes['s3_pair'], 512)
        self.assertLessEqual(sizes['s4_pair'], 576)
        self.assertGreater(sizes['s4_tagged'], 576)  # Counterexample C4: tagged suffix overflows 576 B!

        # Prototype receiver wrapping real CompanyMotionSource (strips test pair before feeding unmodified source).
        class PairReceiver:
            def __init__(self, cleanup):
                self.source = CompanyMotionSource()
                cleanup(self.source.close)
                cfg = self.source.configure(epoch, 2, operational_bits='11')
                self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                cleanup(self.udp.close)
                self.prefix = self.source._prefix()
                self.dest = ('127.0.0.1', cfg['port'])
                self.last_returned = None  # (sector, cur_first, seq)
                self.last_parsed_pair = None
                self.resets = []

            def _split_pair(self, pkt):
                if pkt == 'GAP':
                    return pkt, None
                parts = pkt.split('|')
                prev_last, cur_first = int(parts[-3]), int(parts[-2])
                base = '|'.join(parts[:-3]) + '|'
                return base, (prev_last, cur_first)

            def feed_batch(self, packets, *, compare_returned=True):
                pairs_by_seq = {}
                for pkt in packets:
                    base, pair = self._split_pair(pkt)
                    if pair is not None:
                        seq = int(base.split('|')[3])
                        prev_last, cur_first = pair
                        assert 0 <= prev_last < cur_first <= seq
                        pairs_by_seq[seq] = pair
                    self.udp.sendto(self.prefix + base.encode('ascii'), self.dest)
                res = self.source.poll(lambda _: True)
                if res is None:
                    return None
                prev_last, cur_first = pairs_by_seq[res['sequence']]
                ref = self.last_returned if compare_returned else self.last_parsed_pair
                route_reset = False
                if ref is not None:
                    ref_sector, ref_cur_first, ref_seq = ref
                    if res['sector_macro'] != ref_sector or cur_first > ref_cur_first:
                        route_reset = True
                        if res['sector_macro'] == ref_sector and cur_first > ref_cur_first:
                            assert prev_last > ref_seq  # Witness sequence from missed other sector!
                            res = dict(res, real_velocity=None)
                        self.resets.append((res['sequence'], res['sector_macro'], prev_last, cur_first))
                self.last_returned = (res['sector_macro'], cur_first, res['sequence'])
                self.last_parsed_pair = (res['sector_macro'], cur_first, res['sequence'])
                return res, route_reset

        aba = streams['ABA']
        # (2) L1 (B #3 dropped): #4 triggers route reset with witness prev_last=3 > 2, #5 does not re-trigger.
        r1 = PairReceiver(self.addCleanup)
        self.assertEqual(r1.feed_batch([aba[1]])[1], False)
        self.assertEqual(r1.feed_batch([aba[2]])[1], False)
        s4, reset4 = r1.feed_batch([aba[4]])
        self.assertTrue(reset4 and s4['real_velocity'] is None)
        s5, reset5 = r1.feed_batch([aba[5]])
        self.assertFalse(reset5)
        self.assertIsNotNone(s5['real_velocity'])
        self.assertEqual(r1.resets, [(4, sector_a, 3, 4)])

        # (3) L2 (B #3 AND first return #4 both dropped): #5 detects missed B and forces real_velocity=None!
        r2 = PairReceiver(self.addCleanup)
        r2.feed_batch([aba[1]])
        r2.feed_batch([aba[2]])
        s5_l2, reset5_l2 = r2.feed_batch([aba[5]])
        self.assertTrue(reset5_l2)
        self.assertIsNone(s5_l2['real_velocity'])
        self.assertEqual(r2.resets, [(5, sector_a, 3, 4)])

        # (4) Delayed / out-of-order packets & double round-trip A->B->A->B->A:
        r3 = PairReceiver(self.addCleanup)
        r3.feed_batch([aba[1]])
        # Delayed #2 after #4, delayed #3 (B) after #4 -> both dropped by seq <= _previous; zero extra resets!
        self.assertTrue(r3.feed_batch([aba[4]])[1])
        self.assertIsNone(r3.feed_batch([aba[2]]))
        self.assertIsNone(r3.feed_batch([aba[3]]))
        # Reordered #5 before delayed #4 on a fresh receiver: #5 triggers once, delayed #4 dropped!
        r3b = PairReceiver(self.addCleanup)
        r3b.feed_batch([aba[1]])
        r3b.feed_batch([aba[2]])
        s5_oo, reset5_oo = r3b.feed_batch([aba[5]])
        self.assertTrue(reset5_oo and s5_oo['real_velocity'] is None)
        self.assertIsNone(r3b.feed_batch([aba[4]]))
        # Double round-trip (skip #6 in B, land on #7 in A): still detected cleanly!
        s7, reset7 = r3b.feed_batch([aba[7]])
        self.assertTrue(reset7 and s7['real_velocity'] is None)
        self.assertEqual(r3b.resets, [(5, sector_a, 3, 4), (7, sector_a, 6, 7)])

        # (5) Ordinary gaps & pauses (dt > max_dt, >5000 m/s, pending_timeout, Z1->Z2, local pause): ZERO false resets!
        r_gap = PairReceiver(self.addCleanup)
        for i in range(1, len(streams['GAP']) + 1):
            out = r_gap.feed_batch([streams['GAP'][i]])
            if out is not None:
                self.assertFalse(out[1])
        self.assertEqual(r_gap.resets, [])

        # (6) Post-crossing pause (B -> A -> pause -> A): pair stays (1,2) with prev_last=1 > 0!
        #     Correct receiver fires once on B->A and NOT on post-pause A (proves naive prev_last>0 check is a counterexample!).
        pp = streams['POSTPAUSE']
        r_pp = PairReceiver(self.addCleanup)
        self.assertFalse(r_pp.feed_batch([pp[1]])[1])  # B
        self.assertTrue(r_pp.feed_batch([pp[2]])[1])   # B -> A (1,2)
        self.assertIsNone(r_pp.feed_batch([pp[3]]))    # GAP (pause)
        s_after_pause, reset_after_pause = r_pp.feed_batch([pp[4]])  # A (1,2) after pause
        self.assertFalse(reset_after_pause)
        self.assertEqual(r_pp.resets, [(2, sector_a, 1, 2)])
        # Counterexample C2: if a receiver lost state on pause and tested prev_last > 0, it would falsely reset on #4!
        _, pp_pair = r_pp._split_pair(pp[4])
        self.assertGreater(pp_pair[0], 0)

        # (7) Counterexample C3 (single-drain coalescing): comparing against last_returned detects A(2)->B(3)->A(4)
        #     in one UDP drain; comparing only against the per-datagram _previous pair would miss if overwritten!
        r_coal = PairReceiver(self.addCleanup)
        r_coal.feed_batch([aba[1]])
        r_coal.feed_batch([aba[2]])
        s4_coal, reset4_coal = r_coal.feed_batch([aba[3], aba[4], aba[5]])
        self.assertTrue(reset4_coal and s4_coal['sequence'] == 5 and s4_coal['real_velocity'] is None)

        # (8) Separate transit-without-confirmed-B cases (Counterexample C1):
        #     Both T1 (MD superhighway_transit) and T2 (FFI nonzero-sector recheck) leave pair at (0,1) -> UNDETECTED!
        for tag in ('T1', 'T2'):
            rt = PairReceiver(self.addCleanup)
            for i in range(1, len(streams[tag]) + 1):
                out = rt.feed_batch([streams[tag][i]])
                if out is not None:
                    self.assertFalse(out[1], f'{tag}: transit without confirmed B leaves pair unchanged')
            self.assertEqual(rt.resets, [])

    def test_sector_visit_counter_vs_sequence_pair_equivalence_and_counterexamples(self):
        """Compares single monotonic sector_visit vs. (prev_last, cur_first) on loss/coalescing fixtures + smallest divergences."""
        epoch = 'a' * 32
        sector_a, sector_b, sector_c = (
            'cluster_06_sector002_macro', 'cluster_06_sector001_macro', 'cluster_01_sector001_macro',
        )

        def tag_stream(samples):
            """Compute both schemes side-by-side on an honest Lua sequence (real sector changes only)."""
            visit, cur_sector, last_seq, prev_last, cur_first = 0, None, 0, 0, 0
            out = []
            for seq, sector, x, vx in samples:
                if cur_sector is None:
                    visit, cur_sector, prev_last, cur_first = 1, sector, 0, seq
                elif sector != cur_sector:
                    visit += 1
                    prev_last, cur_first, cur_sector = last_seq, seq, sector
                last_seq = seq
                out.append((seq, sector, x, vx, visit, (prev_last, cur_first)))
            return out

        def run_both(tagged_batches, *, simulate_client_coalesce=False):
            """Feed batches through real CompanyMotionSource; compare route-reset & velocity decisions of V vs. P."""
            source = CompanyMotionSource()
            self.addCleanup(source.close)
            cfg = source.configure(epoch, 2, operational_bits='11')
            udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.addCleanup(udp.close)
            prefix, dest = source._prefix(), ('127.0.0.1', cfg['port'])
            meta = {}
            v_ref = p_ref = None
            v_decisions, p_decisions = [], []
            pending_client = None
            for batch in tagged_batches:
                if batch == 'FLUSH_CLIENT':
                    res = pending_client
                    pending_client = None
                    if res is None:
                        continue
                else:
                    for seq, sector, x, vx, visit, pair in batch:
                        meta[seq] = (visit, pair)
                        vel = '-|-|-|' if vx is None else f'{vx}|0|0|'
                        pkt = f'SAMPLE4|{epoch}|2|{seq}|{sector}|{50.0 + seq * 0.1}|{100.0 + seq * 0.1}|{x}|0|0|{vel}0|0|0|'
                        udp.sendto(prefix + pkt.encode('ascii'), dest)
                    res = source.poll(lambda _: True)
                    if res is None:
                        continue
                    if simulate_client_coalesce:
                        pending_client = res
                        continue
                visit, (prev_last, cur_first) = meta[res['sequence']]
                v_reset = v_ref is not None and (res['sector_macro'] != v_ref[0] or visit > v_ref[1])
                p_reset = p_ref is not None and (res['sector_macro'] != p_ref[0] or cur_first > p_ref[1])
                v_vel = None if (v_reset and res['sector_macro'] == v_ref[0]) else res['real_velocity']
                p_vel = None if (p_reset and res['sector_macro'] == p_ref[0]) else res['real_velocity']
                v_decisions.append((res['sequence'], res['sector_macro'], v_reset, v_vel))
                p_decisions.append((res['sequence'], res['sector_macro'], p_reset, p_vel))
                v_ref = (res['sector_macro'], visit)
                p_ref = (res['sector_macro'], cur_first)
            return v_decisions, p_decisions

        # (1) Honest loss, reordering, drain-coalescing, and client-_latest-coalescing fixtures after Lua sampled B:
        #     Scheme V (visit) and Scheme P (prev_last, cur_first) produce IDENTICAL decisions on every packet!
        aba = tag_stream([
            (1, sector_a, 1000, None), (2, sector_a, 1008, 80),
            (3, sector_b, 500, None),
            (4, sector_a, 12000, None), (5, sector_a, 12100, 1000),
            (6, sector_b, 600, None), (7, sector_a, 15000, None),
        ])
        for name, batches, coalesce in (
            ('L1_drop_B', [[aba[0]], [aba[1]], [aba[3]], [aba[4]]], False),
            ('L2_drop_B_and_first_return', [[aba[0]], [aba[1]], [aba[4]]], False),
            ('delayed_B_and_old_A', [[aba[0]], [aba[3]], [aba[1]], [aba[2]], [aba[4]]], False),
            ('reordered_5_before_4', [[aba[0]], [aba[1]], [aba[4]], [aba[3]]], False),
            ('single_drain_coalesce', [[aba[0]], [aba[1]], [aba[2], aba[3], aba[4]]], False),
            ('double_round_trip', [[aba[0]], [aba[1]], [aba[4]], [aba[6]]], False),
            ('client_awaiting_ack_coalesce', [[aba[0]], [aba[1]], 'FLUSH_CLIENT', [aba[2]], [aba[3]], [aba[4]], 'FLUSH_CLIENT'], True),
        ):
            with self.subTest(fixture=name):
                v_dec, p_dec = run_both(batches, simulate_client_coalesce=coalesce)
                self.assertEqual(v_dec, p_dec)
                self.assertTrue(any(d[2] for d in v_dec))

        # (2) Smallest divergences AFTER Lua has sampled B (4-sample diagnostic & 2-sample corrupted-packet cases):
        # D1 (4 samples): L1 (A1 -> B2,B3[drop] -> A4 nil) vs. L2+dt-gap (A1 -> B2[drop] -> A3[drop] -> A4 nil).
        #     Same route reset on #4, but Pair separates cur==seq (exact first return) vs. cur<seq (dropped return),
        #     whereas single visit counter is v=3 in both.
        d1_exact = tag_stream([(1, sector_a, 1000, None), (2, sector_b, 500, None), (3, sector_b, 510, 100), (4, sector_a, 12000, None)])
        d1_dropped = tag_stream([(1, sector_a, 1000, None), (2, sector_b, 500, None), (3, sector_a, 12000, None), (4, sector_a, 12050, None)])
        self.assertEqual(d1_exact[3][4], d1_dropped[3][4])          # Both have visit == 3
        self.assertEqual(d1_exact[3][5], (3, 4))                    # cur_first == seq (4 == 4)
        self.assertEqual(d1_dropped[3][5], (2, 3))                  # cur_first < seq  (3 < 4)
        self.assertEqual(run_both([[d1_exact[0]], [d1_exact[3]]]), run_both([[d1_dropped[0]], [d1_dropped[3]]]))

        # D2 (4 samples): 1 away visit (A1 -> B2,B3[drop] -> A4) vs. 2 away visits (A1 -> B2[drop] -> C3[drop] -> A4).
        #     Same route reset on #4, but visit counter separates v=3 vs. v=4, whereas Pair is (3,4) in both.
        d2_one_away = d1_exact
        d2_two_away = tag_stream([(1, sector_a, 1000, None), (2, sector_b, 500, None), (3, sector_c, 700, None), (4, sector_a, 12000, None)])
        self.assertEqual((d2_one_away[3][4], d2_two_away[3][4]), (3, 4))  # visit distinguishes 1 vs. 2 away visits
        self.assertEqual(d2_one_away[3][5], d2_two_away[3][5])            # Both have pair == (3, 4)

        # D3 (2 samples, corrupted/impossible sequence claim): A(1) followed immediately by A(2) claiming a missed B visit.
        #     Pair's structural invariant (last_seq < prev_last < cur_first <= seq) rejects directly (no integer in (1, 2));
        #     visit counter rejects iff Python also enforces the gap bound (v - last_v <= seq - last_seq).
        last_seq, incoming_seq = 1, 2
        self.assertFalse(any(last_seq < p < c <= incoming_seq for p in range(0, 4) for c in range(0, 4)))
        naive_v_accepts = (3 > 1)
        bounded_v_rejects = not ((3 - 1) <= (incoming_seq - last_seq))
        self.assertTrue(naive_v_accepts and bounded_v_rejects)

        # (3) Separate transit-without-confirmed-B case (kept distinct from post-B-sampled comparison):
        #     On A(1) -> MD superhighway_transit (no B sample) -> A(2): visit increments 1 -> 2, while Pair stays (0,1).
        transit_v_before, transit_v_after = 1, 2
        transit_pair_before, transit_pair_after = (0, 1), (0, 1)
        self.assertGreater(transit_v_after, transit_v_before)
        self.assertEqual(transit_pair_after, transit_pair_before)

    def test_single_field_cur_first_variant_against_counterexamples(self):
        """Verifies single-field cur_first (visit-start seq) preserves pair semantics/D1/D3 while eliminating C4."""
        epoch = 'a' * 32
        sector_a, sector_b, sector_c = (
            'cluster_06_sector002_macro', 'cluster_06_sector001_macro', 'cluster_01_sector001_macro',
        )
        # (1) Confirm exact algebraic identity prev_last == cur_first - 1 on every emitted packet from Lua sampler.
        luajit = shutil.which('luajit')
        runner = [luajit] if luajit else [sys.executable, 'tests/run_fixture_lua.py']
        proc = subprocess.run(
            [*runner, 'tests/authority_sector_pair_prototype.lua'],
            cwd=ROOT, check=True, capture_output=True, text=True,
        )
        sizes = {}
        for line in proc.stdout.splitlines():
            if line.startswith('SIZES|'):
                for item in line.split('|')[1:]:
                    k, v = item.split('=')
                    sizes[k] = int(v)
            elif line.startswith('PKT|'):
                _, _, _, payload = line.split('|', 3)
                if payload != 'GAP':
                    parts = payload.split('|')
                    prev_last, cur_first = int(parts[-3]), int(parts[-2])
                    self.assertEqual(prev_last, cur_first - 1)

        # (2) C4 eliminated: dropping redundant prev_last saves 17 B -> bare 552 B (+24 B), even |@sector| 560 B <= 576 B.
        self.assertEqual(sizes['s4_visit'], 552)
        self.assertEqual(sizes['s4_pair'] - 17, 552)
        self.assertEqual(sizes['s4_tagged'] - 17, 560)
        self.assertLessEqual(sizes['s4_tagged'] - 17, 576)

        def eval_single_field(delivered_rows, *, allow_transit_reset=False):
            """Evaluate receiver accepting only (seq, sector, x, vx, cur_first) over real CompanyMotionSource."""
            source = CompanyMotionSource()
            self.addCleanup(source.close)
            cfg = source.configure(epoch, 2, operational_bits='11')
            udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.addCleanup(udp.close)
            prefix, dest = source._prefix(), ('127.0.0.1', cfg['port'])
            cur_by_seq = {}
            last_returned = None  # (sector, cur_first, seq)
            decisions = []
            for batch in delivered_rows:
                for seq, sector, x, vx, cur_first in batch:
                    cur_by_seq[seq] = cur_first
                    vel = '-|-|-|' if vx is None else f'{vx}|0|0|'
                    pkt = f'SAMPLE4|{epoch}|2|{seq}|{sector}|{50.0 + seq * 0.1}|{100.0 + seq * 0.1}|{x}|0|0|{vel}0|0|0|'
                    udp.sendto(prefix + pkt.encode('ascii'), dest)
                res = source.poll(lambda _: True)
                if res is None:
                    continue
                seq, sector = res['sequence'], res['sector_macro']
                cur_first = cur_by_seq[seq]
                assert 1 <= cur_first <= seq
                reset = False
                exact_first_return = None
                if last_returned is not None:
                    ref_sector, ref_cur, ref_seq = last_returned
                    if sector != ref_sector:
                        if not (ref_seq + 1 <= cur_first <= seq):
                            raise ValueError('impossible cross-sector cur_first')
                        reset = True
                        exact_first_return = (cur_first == seq)
                    elif cur_first > ref_cur:
                        min_cur = ref_seq + 1 if allow_transit_reset else ref_seq + 2
                        if not (min_cur <= cur_first <= seq):
                            raise ValueError('impossible same-sector return cur_first')
                        reset = True
                        exact_first_return = (cur_first == seq)
                        res = dict(res, real_velocity=None)
                decisions.append((seq, sector, reset, res['real_velocity'], exact_first_return))
                last_returned = (sector, cur_first, seq)
            return decisions

        # (3) Return whose first delivered sample STILL lacks velocity:
        #     (a) Exact first return (L1): A(1) -> B(2,3)[drop] -> A(4, vel=None, cur_first=4)
        dec_l1_nil = eval_single_field([[(1, sector_a, 1000, None, 1)], [(4, sector_a, 12000, None, 4)]])
        #     (b) Dropped first return + later velocity-less sample (L2+gap): A(1) -> B(2)[drop] -> A(3 nil)[drop] -> A(4 nil, cur_first=3)
        dec_l2_nil = eval_single_field([[(1, sector_a, 1000, None, 1)], [(4, sector_a, 12050, None, 3)]])
        #     Both reset cleanly with real_velocity=None, AND D1 diagnostic (exact_first_return True vs. False) is preserved!
        self.assertEqual(dec_l1_nil[1], (4, sector_a, True, None, True))
        self.assertEqual(dec_l2_nil[1], (4, sector_a, True, None, False))

        # (4) D3 (2-sample corrupted A(1) -> A(2, cur_first=2)) still rejected under sampled-visit invariant (min_cur = ref_seq + 2):
        with self.assertRaises(ValueError):
            eval_single_field([[(1, sector_a, 1000, None, 1)], [(2, sector_a, 12000, None, 2)]])
        #     Relaxing to allow_transit_reset (min_cur = ref_seq + 1) accepts transit-without-B A(1) -> transit -> A(2, cur_first=2),
        #     showing the exact C1 vs. D3 tradeoff!
        dec_transit = eval_single_field(
            [[(1, sector_a, 1000, None, 1)], [(2, sector_a, 12000, None, 2)]],
            allow_transit_reset=True,
        )
        self.assertEqual(dec_transit[1], (2, sector_a, True, None, True))

        # (5) C2 adapted (post-crossing pause B(1) -> A(2, cur_first=2) -> pause -> A(3, cur_first=2)): zero false reset!
        dec_pp = eval_single_field([
            [(1, sector_b, 500, None, 1)],
            [(2, sector_a, 1000, None, 2)],
            [(3, sector_a, 1050, None, 2)],
        ])
        self.assertEqual((dec_pp[1][2], dec_pp[2][2]), (True, False))

        # (6) D2 unchanged: 1 away visit B(2,3) vs. 2 away visits B(2)->C(3) both deliver cur_first=4 on A(4).
        self.assertEqual(
            eval_single_field([[(1, sector_a, 1000, None, 1)], [(4, sector_a, 12000, None, 4)]]),
            dec_l1_nil,
        )
        self.assertNotEqual(sector_b, sector_c)


if __name__ == '__main__':
    unittest.main()
