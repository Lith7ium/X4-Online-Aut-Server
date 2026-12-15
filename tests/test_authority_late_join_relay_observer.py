"""Offline relay & observer review for late join at running window 3, seq 0, ~140 s docked.

Strictly offline/synthetic — no production edits and no live X4 process.
Exercises the real Python relay/observer modules (CompanyMotionService,
CompanyMotionClient, ReconnectingCompanyMotionClient, CompanyMotionSource,
CompanyMotionObserver, experimental_tls_tunnel) and the real Lua modules
(company_observer_stream.lua, company_cockpit_observer.lua,
company_motion_source.lua) under lupa.luajit21.
"""
import asyncio
import hashlib
import json
from pathlib import Path
import socket
import ssl
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from lupa.luajit21 import LuaRuntime

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / 'src') not in sys.path:
    sys.path.insert(0, str(ROOT / 'src'))
if str(ROOT / 'tests') not in sys.path:
    sys.path.insert(0, str(ROOT / 'tests'))

from authority.company_motion_client import CompanyMotionClient
from authority.company_motion_frames import BIND_TIMEOUT, MAX_SAMPLE_AGE
from authority.company_motion_observer import MAX_ORIENTED_OBSERVER_DATAGRAM
from authority.company_motion_reconnect import ReconnectingCompanyMotionClient, _INITIAL_DELAY, _MAX_DELAY
from authority.company_motion_service import CompanyMotionService
from authority.company_motion_source import CompanyMotionSource
from authority.experimental_tls_tunnel import create_server_context, start_client, start_server
from test_authority_tls_tunnel_integration import TEST_CERTIFICATE, TEST_PRIVATE_KEY, listening_socket

REGISTRY_EPOCH = 'b' * 32
SESSION_EPOCH = 'a' * 32
EST_INDEX = 10083
BBS_INDEX = 10084
SECTOR = 'cluster_06_sector002_macro'
EST_ACTOR = '0x20000000001001'
EST_CODE = 'EST-101'
BBS_ACTOR = '0x20000000001002'
BBS_CODE = 'BBS-202'


def _open_local_udp_endpoint(source, ship_index):
    config = source.configure(REGISTRY_EPOCH, ship_index, operational_bits='1' * max(EST_INDEX, BBS_INDEX))
    overlay = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    overlay.connect(('127.0.0.1', config['port']))
    overlay.setblocking(False)
    prefix = f'C|{config["lease"]}|{config["generation"]}|'
    return overlay, prefix, config


def _sample4_packet(index, sequence, capture_time, *, x=100.0, vx=None, sector=SECTOR, source_time=None):
    st = float(sequence) * 0.1 if source_time is None else source_time
    rates = '-|-|-' if vx is None else f'{vx}|0|0'
    return (
        f'SAMPLE4|{REGISTRY_EPOCH}|{index}|{sequence}|{sector}|{st:.6f}|{capture_time:.6f}|'
        f'{x:.6f}|20|30|{rates}|0.1|0.2|0.3|'
    )


def _load_lua_module(lua, rel_path):
    return lua.execute((ROOT / rel_path).read_text(encoding='utf-8'))


def _pump(service, clients, steps=40, sleep_s=0.002):
    for _ in range(steps):
        service.poll()
        for client in clients:
            client.poll()
        if sleep_s:
            time.sleep(sleep_s)


class LateJoinRelayObserverReviewTests(unittest.TestCase):
    def setUp(self):
        self.service = CompanyMotionService()
        self.addCleanup(self.service.close)

    def _admit(self, handle, ship_index):
        return self.service.admit(handle, f'{handle:032x}', ship_index, SECTOR, SESSION_EPOCH, REGISTRY_EPOCH)

    def _peer_for(self, handle):
        return next(
            (peer for peer in self.service._peers.values() if peer.grant is not None and peer.grant.handle == handle),
            None,
        )

    def test_late_join_window3_seq0_140s_docked_steady_state_survives_and_delivers(self):
        """Steady-state relay + observer survive 145 s docked at window 3, seq 0, then deliver both ways."""
        est_grant = self._admit(1, EST_INDEX)
        est_source = CompanyMotionSource(cockpit_radar_playback=True)
        self.addCleanup(est_source.close)
        est_udp, est_prefix, _ = _open_local_udp_endpoint(est_source, EST_INDEX)
        self.addCleanup(est_udp.close)
        est_client = ReconnectingCompanyMotionClient.observing(
            self.service.port, est_grant, est_source, lambda addr: addr == est_udp.getsockname(),
        )
        self.addCleanup(est_client.close)

        clock = [1000.0]

        def mono():
            return clock[0]

        with patch('authority.company_motion_service.time.monotonic', side_effect=mono), \
                patch('authority.company_motion_client.time.monotonic', side_effect=mono), \
                patch('authority.company_motion_reconnect.time.monotonic', side_effect=mono), \
                patch('authority.company_motion_observer.time.monotonic', side_effect=mono), \
                patch('authority.company_motion_observer.time.perf_counter', side_effect=mono), \
                patch('authority.company_motion_source.native_capture_now', side_effect=mono):
            # Window 1: EST joins first and binds.
            self.service.set_running(True)
            self.assertEqual(self.service.window, 1)
            _pump(self.service, [est_client], steps=15, sleep_s=0.0)
            self.assertEqual(est_client._clock, (1, True))

            # Window 2: server pauses to admit late-joining BBS (initial last_sequence = 0).
            self.service.set_running(False)
            self.assertEqual(self.service.window, 2)
            bbs_grant = self._admit(2, BBS_INDEX)
            _pump(self.service, [est_client], steps=10, sleep_s=0.0)
            self.assertEqual(est_client._clock, (2, False))

            # Window 3: server resumes; BBS connects late at running window 3, last_sequence = 0.
            self.service.set_running(True)
            self.assertEqual(self.service.window, 3)

            bbs_source = CompanyMotionSource(cockpit_radar_playback=True)
            self.addCleanup(bbs_source.close)
            bbs_udp, bbs_prefix, _ = _open_local_udp_endpoint(bbs_source, BBS_INDEX)
            self.addCleanup(bbs_udp.close)
            bbs_client = ReconnectingCompanyMotionClient.observing(
                self.service.port, bbs_grant, bbs_source, lambda addr: addr == bbs_udp.getsockname(),
            )
            self.addCleanup(bbs_client.close)

            # Real Lua company_observer_stream.lua for BBS.
            lua = LuaRuntime()
            stream_mod = _load_lua_module(lua, 'src/authority/lua/company_observer_stream.lua')
            bbs_observed_est = [False]
            est_binding = lua.table(
                epoch=REGISTRY_EPOCH, sector_macro=SECTOR, index=EST_INDEX, actor=EST_ACTOR, code=EST_CODE,
            )
            rosters_seen = []
            played = []

            def lua_recv(_):
                try:
                    return bbs_udp.recv(MAX_ORIENTED_OBSERVER_DATAGRAM + 128).decode('ascii')
                except BlockingIOError:
                    return None

            def lua_send(_, packet):
                encoded = packet.encode('ascii')
                return bbs_udp.send(encoded) == len(encoded)

            cockpit_reader = lua.table(
                tick=lambda _: est_binding if bbs_observed_est[0] else None,
                matches=lambda _, *ident: bbs_observed_est[0]
                and ident == (REGISTRY_EPOCH, SECTOR, EST_INDEX, EST_ACTOR, EST_CODE),
            )
            empty_reader = lua.table(tick=lambda _: None, matches=lambda *_: False)
            pilot_roster_sink = lua.table(
                set_pilot_roster=lambda _, indices: (
                    rosters_seen.append([indices[i] for i in range(1, len(indices) + 1)]) or True
                ),
            )
            playback_sink = lua.table(
                view=lambda *_: None,
                tick=lambda *_: None,
                end_track=lambda *_: None,
                sample=lambda _, bound, serial, sample, arrival, slot: played.append(
                    (int(sample.index), int(sample.sequence), slot)
                ),
            )
            bbs_stream = stream_mod.new(
                lua.table(cockpit=cockpit_reader, cockpit2=empty_reader, cockpit3=empty_reader, map=empty_reader),
                REGISTRY_EPOCH,
                lua.table(send=lua_send, receive=lua_recv),
                bbs_prefix,
                mono,
                playback_sink,
                pilot_roster_sink,
            )

            # Bind both at window 3 and run Lua stream once so BBS local UDP peer is established.
            bbs_stream.tick(bbs_stream, True)
            _pump(self.service, [est_client, bbs_client], steps=20, sleep_s=0.0)
            bbs_stream.tick(bbs_stream, True)
            self.assertEqual(est_client._clock, (3, True))
            self.assertEqual(bbs_client._clock, (3, True))
            self.assertEqual(bbs_client._client._last_sequence, 0)
            self.assertEqual(self._peer_for(2).last_pilot_roster, (EST_INDEX,))
            self.assertIn([EST_INDEX], rosters_seen)

            # Simulate 145 s docked on BBS (no first sample, empty VIEW heartbeats) while EST flies.
            est_seq = 0
            for step in range(1, 291):  # 290 * 0.5 s = 145.0 s
                clock[0] += 0.5
                bbs_stream.tick(bbs_stream, True)
                est_seq += 1
                est_udp.send(
                    (est_prefix + _sample4_packet(
                        EST_INDEX, est_seq, clock[0], x=100.0 + est_seq,
                        vx=None if est_seq == 1 else 2.0,
                    )).encode('ascii')
                )
                _pump(self.service, [est_client, bbs_client], steps=4, sleep_s=0.0)

            self.assertIsNone(bbs_client.failure)
            self.assertIsNotNone(self._peer_for(2))
            self.assertEqual(est_client.stats()['samples_acknowledged'], 290)
            self.assertEqual(bbs_client.stats()['samples_acknowledged'], 0)
            self.assertEqual(bbs_client.stats()['snapshots_received'], 0)
            self.assertEqual(self._peer_for(2).views, {})
            self.assertEqual(rosters_seen[-1], [EST_INDEX])

            # At t = +145 s: BBS observes EST on cockpit radar AND emits its own first flight sample.
            clock[0] += 0.5
            bbs_observed_est[0] = True
            bbs_stream.tick(bbs_stream, True)
            est_seq += 1
            est_udp.send(
                (est_prefix + _sample4_packet(EST_INDEX, est_seq, clock[0], x=100.0 + est_seq, vx=2.0)).encode('ascii')
            )
            bbs_udp.send((bbs_prefix + _sample4_packet(BBS_INDEX, 1, clock[0], x=50.0, vx=None)).encode('ascii'))
            est_udp.send(
                (est_prefix + f'VIEW|cockpit|1|{REGISTRY_EPOCH}|{SECTOR}|{BBS_INDEX}|{BBS_ACTOR}|{BBS_CODE}').encode('ascii')
            )
            _pump(self.service, [est_client, bbs_client], steps=20, sleep_s=0.0)
            bbs_stream.tick(bbs_stream, True)
            _pump(self.service, [est_client, bbs_client], steps=10, sleep_s=0.0)

            # Both directions recover cleanly after 145 s docked at window 3, initial sequence 0.
            self.assertEqual(bbs_client.stats()['samples_acknowledged'], 1)
            self.assertGreaterEqual(bbs_client.stats()['snapshots_received'], 1)
            self.assertGreaterEqual(bbs_source.observer_stats()['samples_confirmed'], 1)
            self.assertTrue(any(idx == EST_INDEX for idx, _, _ in played))
            self.assertGreaterEqual(est_client.stats()['snapshots_received'], 1)

    def test_tls_relay_idle_heartbeat_survives_past_scaled_140s_docked_silence(self):
        """TLS _relay sends _PING/_PONG at idle_timeout/3 so an idle motion socket survives past 140/300."""
        async def run():
            with tempfile.TemporaryDirectory() as tmp:
                cert = Path(tmp) / 'cert.pem'
                key = Path(tmp) / 'key.pem'
                cert.write_text(TEST_CERTIFICATE, encoding='ascii')
                key.write_text(TEST_PRIVATE_KEY, encoding='ascii')
                fingerprint = hashlib.sha256(ssl.PEM_cert_to_DER_cert(TEST_CERTIFICATE)).hexdigest()
                shared_key = b'k' * 32

                public = listening_socket()
                control_backend = listening_socket()
                file_backend = listening_socket()
                client_ctrl = listening_socket()
                client_file = listening_socket()
                client_motion = listening_socket()
                self.addCleanup(public.close)
                self.addCleanup(control_backend.close)
                self.addCleanup(file_backend.close)
                self.addCleanup(client_ctrl.close)
                self.addCleanup(client_file.close)
                self.addCleanup(client_motion.close)

                # Scale 300 s -> 1.5 s (ping at 0.5 s); wait 1.9 s (> 1.5 s) with zero app frames.
                server_tun = await start_server(
                    listener=public,
                    ssl_context=create_server_context(cert, key),
                    shared_key=shared_key,
                    control_port=control_backend.getsockname()[1],
                    file_port=file_backend.getsockname()[1],
                    motion_port=self.service.port,
                    idle_timeout=1.5,
                )
                client_tun = await start_client(
                    control_listener=client_ctrl,
                    file_listener=client_file,
                    motion_listener=client_motion,
                    server_host='127.0.0.1',
                    server_port=public.getsockname()[1],
                    server_fingerprint=fingerprint,
                    shared_key=shared_key,
                    idle_timeout=1.5,
                )
                try:
                    self.service.set_running(True)  # window 1
                    self.service.set_running(False)  # window 2
                    bbs_grant = self._admit(2, BBS_INDEX)
                    self.service.set_running(True)  # window 3

                    bbs_source = CompanyMotionSource(cockpit_radar_playback=True)
                    self.addCleanup(bbs_source.close)
                    bbs_udp, bbs_prefix, _ = _open_local_udp_endpoint(bbs_source, BBS_INDEX)
                    self.addCleanup(bbs_udp.close)
                    bbs_client = ReconnectingCompanyMotionClient.observing(
                        client_motion.getsockname()[1], bbs_grant, bbs_source,
                        lambda addr: addr == bbs_udp.getsockname(),
                    )
                    self.addCleanup(bbs_client.close)

                    async def drive_until(pred, limit=3.0):
                        end = time.monotonic() + limit
                        while not pred():
                            self.assertLess(time.monotonic(), end)
                            self.service.poll()
                            bbs_client.poll()
                            await asyncio.sleep(0.01)

                    await drive_until(lambda: bbs_client._clock == (3, True))
                    first_link = bbs_client._client

                    # Stay silent across > 1.25x idle_timeout (multiple ping/pong rounds).
                    quiet_until = time.monotonic() + 1.9
                    while time.monotonic() < quiet_until:
                        self.service.poll()
                        bbs_client.poll()
                        await asyncio.sleep(0.05)

                    self.assertIs(bbs_client._client, first_link)
                    self.assertIsNone(bbs_client.failure)
                    capture_now = time.perf_counter() if sys.platform == 'win32' else time.monotonic()
                    bbs_udp.send((bbs_prefix + _sample4_packet(BBS_INDEX, 1, capture_now)).encode('ascii'))
                    await drive_until(lambda: bbs_client.stats()['samples_acknowledged'] == 1)
                    self.assertIs(bbs_client._client, first_link)
                finally:
                    await client_tun.close()
                    await server_tun.close()

        asyncio.run(run())

    def test_asymmetric_initial_bind_expiry_during_slow_resume_kills_late_joiner_only(self):
        """Finding 1: slow synchronous world.step() resume (>15 s client / >10 s server) kills late BBS, not EST."""
        clock = [500.0]

        def mono():
            return clock[0]

        with patch('authority.company_motion_service.time.monotonic', side_effect=mono), \
                patch('authority.company_motion_client.time.monotonic', side_effect=mono), \
                patch('authority.company_motion_reconnect.time.monotonic', side_effect=mono), \
                patch('authority.company_motion_observer.time.monotonic', side_effect=mono), \
                patch('authority.company_motion_source.native_capture_now', side_effect=mono):
            # EST joins and binds cleanly at window 1 -> _initial_bind_until cleared to None.
            est_grant = self._admit(1, EST_INDEX)
            est_source = CompanyMotionSource(cockpit_radar_playback=True)
            self.addCleanup(est_source.close)
            est_udp, est_prefix, _ = _open_local_udp_endpoint(est_source, EST_INDEX)
            self.addCleanup(est_udp.close)
            est_client = ReconnectingCompanyMotionClient.observing(
                self.service.port, est_grant, est_source, lambda addr: addr == est_udp.getsockname(),
            )
            self.addCleanup(est_client.close)
            self.service.set_running(True)  # window 1
            _pump(self.service, [est_client], steps=15, sleep_s=0.0)
            self.assertEqual(est_client._clock, (1, True))
            self.assertIsNone(est_client._initial_bind_until)

            # Pause (window 2), admit late BBS; BBS constructs ReconnectingCompanyMotionClient
            # immediately after activate() -> arms _initial_bind_until = t0 + BIND_TIMEOUT (15 s).
            self.service.set_running(False)  # window 2
            bbs_grant = self._admit(2, BBS_INDEX)
            bbs_source = CompanyMotionSource(cockpit_radar_playback=True)
            self.addCleanup(bbs_source.close)
            bbs_udp, bbs_prefix, _ = _open_local_udp_endpoint(bbs_source, BBS_INDEX)
            self.addCleanup(bbs_udp.close)
            bbs_client = ReconnectingCompanyMotionClient.observing(
                self.service.port, bbs_grant, bbs_source, lambda addr: addr == bbs_udp.getsockname(),
            )
            self.addCleanup(bbs_client.close)
            self.assertEqual(bbs_client._initial_bind_until, clock[0] + BIND_TIMEOUT)

            # Synchronous world.step() resume blocks server motion_service.poll() AND BBS owner.poll()
            # for 16 s (> BIND_TIMEOUT = 15 s) while server+EST+BBS confirm resume.
            self.service.set_running(True)  # window 3 (inside GuardedEngine.resume)
            clock[0] += BIND_TIMEOUT + 1.0  # 16.0 s elapsed before poll_player reaches company_client.poll()

            # Both poll now: EST receives motion_state(3, True) and accepts post-resume samples;
            # BBS permanently fails with motion_initial_bind_timeout (no exception raised).
            _pump(self.service, [est_client, bbs_client], steps=10, sleep_s=0.0)
            clock[0] += 0.1
            est_udp.send((est_prefix + _sample4_packet(EST_INDEX, 1, clock[0], vx=None)).encode('ascii'))
            bbs_udp.send((bbs_prefix + _sample4_packet(BBS_INDEX, 1, clock[0], vx=None)).encode('ascii'))
            bbs_udp.send(
                (bbs_prefix + f'VIEW|cockpit|1|{REGISTRY_EPOCH}|{SECTOR}|{EST_INDEX}|{EST_ACTOR}|{EST_CODE}').encode('ascii')
            )
            _pump(self.service, [est_client, bbs_client], steps=15, sleep_s=0.0)

            self.assertIsNone(est_client.failure)
            self.assertEqual(est_client._clock, (3, True))
            self.assertEqual(est_client.stats()['samples_acknowledged'], 1)
            self.assertEqual(bbs_client.failure, 'motion_initial_bind_timeout')
            self.assertIsNone(bbs_client._client)
            self.assertEqual(bbs_client.stats()['samples_acknowledged'], 0)
            self.assertEqual(bbs_client.stats()['snapshots_received'], 0)

        # Part B: Server-side 10 s bind_deadline checked BEFORE read_frames() drops even a buffered bind_motion.
        clock2 = [200.0]
        service2 = CompanyMotionService()
        self.addCleanup(service2.close)
        with patch('authority.company_motion_service.time.monotonic', side_effect=lambda: clock2[0]):
            est2 = service2.admit(1, '1' * 32, EST_INDEX, SECTOR, SESSION_EPOCH, REGISTRY_EPOCH)
            bbs2 = service2.admit(2, '2' * 32, BBS_INDEX, SECTOR, SESSION_EPOCH, REGISTRY_EPOCH)
            service2.set_running(True)

            est_sock = socket.create_connection(('127.0.0.1', service2.port), timeout=1)
            self.addCleanup(est_sock.close)
            est_sock.sendall(json.dumps({'kind': 'bind_motion', 'ticket': est2['ticket']}).encode() + b'\n')
            service2.poll()  # EST is now bound (peer.grant is not None).
            est_reply = json.loads(est_sock.recv(4096).decode().splitlines()[0])
            self.assertEqual(est_reply['kind'], 'motion_bound')

            # BBS connects and is accepted (bind_deadline = 210.0), then buffers bind_motion while
            # server stalls 10.5 s in world.step() before next motion_service.poll().
            bbs_sock = socket.create_connection(('127.0.0.1', service2.port), timeout=1)
            self.addCleanup(bbs_sock.close)
            service2.poll()  # Accepts BBS socket with bind_deadline = 200.0 + 10 = 210.0.
            bbs_sock.sendall(json.dumps({'kind': 'bind_motion', 'ticket': bbs2['ticket']}).encode() + b'\n')
            clock2[0] += 10.5  # Exceeds 10 s bind_deadline during world.step().
            service2.poll()  # Line 799 drops BBS BEFORE line 801 reads the buffered bind_motion!

            # Server closed BBS without reading the buffered bind_motion (EOF on POSIX, RST on Windows).
            try:
                closed_data = bbs_sock.recv(4096)
            except ConnectionResetError:
                closed_data = b''
            self.assertEqual(closed_data, b'')
            # Already-bound EST is completely unaffected.
            self.assertEqual(len(service2._peers), 1)
            remaining = next(iter(service2._peers.values()))
            self.assertEqual(remaining.grant.handle, 1)

    def test_asymmetric_disconnected_before_bind_permanently_disables_pilot_roster(self):
        """Finding 2: one pre-bind EOF makes late BBS permanently omit pilot_roster for the life of the link."""
        clock = [300.0]

        def mono():
            return clock[0]

        with patch('authority.company_motion_service.time.monotonic', side_effect=mono), \
                patch('authority.company_motion_client.time.monotonic', side_effect=mono), \
                patch('authority.company_motion_reconnect.time.monotonic', side_effect=mono), \
                patch('authority.company_motion_observer.time.monotonic', side_effect=mono), \
                patch('authority.company_motion_source.native_capture_now', side_effect=mono):
            est_grant = self._admit(1, EST_INDEX)
            self.service.set_running(True)  # window 1
            est_source = CompanyMotionSource(cockpit_radar_playback=True)
            self.addCleanup(est_source.close)
            est_udp, _, _ = _open_local_udp_endpoint(est_source, EST_INDEX)
            self.addCleanup(est_udp.close)
            est_client = ReconnectingCompanyMotionClient.observing(
                self.service.port, est_grant, est_source, lambda addr: addr == est_udp.getsockname(),
            )
            self.addCleanup(est_client.close)
            _pump(self.service, [est_client], steps=15, sleep_s=0.0)
            self.assertTrue(self._peer_for(1).pilot_roster)

            self.service.set_running(False)  # window 2
            bbs_grant = self._admit(2, BBS_INDEX)
            self.service.set_running(True)  # window 3

            bbs_source = CompanyMotionSource(cockpit_radar_playback=True)
            self.addCleanup(bbs_source.close)
            bbs_udp, _, _ = _open_local_udp_endpoint(bbs_source, BBS_INDEX)
            self.addCleanup(bbs_udp.close)
            bbs_client = ReconnectingCompanyMotionClient.observing(
                self.service.port, bbs_grant, bbs_source, lambda addr: addr == bbs_udp.getsockname(),
            )
            self.addCleanup(bbs_client.close)

            # Simulate one server bind_deadline / gateway EOF before motion_bound on BBS's first attempt.
            original_bind = self.service._bind
            dropped_once = [False]

            def drop_first_bbs_bind(peer, message):
                if not dropped_once[0] and message.get('ticket') == bbs_grant['ticket']:
                    dropped_once[0] = True
                    self.service._drop(peer)
                    return
                original_bind(peer, message)

            with patch.object(self.service, '_bind', side_effect=drop_first_bbs_bind):
                _pump(self.service, [est_client, bbs_client], steps=10, sleep_s=0.0)
                self.assertTrue(bbs_client._retry_without_roster)
                self.assertEqual(bbs_client._retry_delay, _INITIAL_DELAY * 2)
                clock[0] += _INITIAL_DELAY + 0.05
                _pump(self.service, [est_client, bbs_client], steps=15, sleep_s=0.0)

            # BBS is now bound at running window 3 with no failure, but pilot_roster is permanently False
            # for the entire lifetime of this connection — while EST keeps pilot_roster == True!
            self.assertIsNone(bbs_client.failure)
            self.assertEqual(bbs_client._clock, (3, True))
            self.assertTrue(self._peer_for(1).pilot_roster)
            self.assertFalse(self._peer_for(2).pilot_roster)
            self.assertIsNone(self._peer_for(2).last_pilot_roster)
            self.assertEqual(bbs_source._observer._pilot_roster, ())
            # Zero-sample reconnect backoff also stays elevated (> _INITIAL_DELAY) without an acked sample.
            self.assertGreater(bbs_client._retry_delay, _INITIAL_DELAY)
            self.assertLessEqual(bbs_client._retry_delay, _MAX_DELAY)

    def test_cockpit_observer_and_playback_reject_locally_docked_or_crewed_peer_yielding_zero_snapshots(self):
        """Finding 3: docked/crewed peer hull gates yield empty VIEWs -> 0 snapshots on BBS despite EST samples."""
        # Verify the exact dock + AI-captain rejection guards in the real MD & Lua sources.
        observer_xml = (ROOT / 'src/authority/md/company_cockpit_observer.xml').read_text(encoding='utf-8')
        observer_lua = (ROOT / 'src/authority/lua/company_cockpit_observer.lua').read_text(encoding='utf-8')
        playback_x4_lua = (ROOT / 'src/authority/lua/company_hull_playback_x4.lua').read_text(encoding='utf-8')
        self.assertIn('not $cand.dock.exists and not $cand.isinternallystored and not $cand.pilot.exists and not $cand.assignedpilot.exists', observer_xml)
        self.assertIn('docked ~= false or docking ~= false or pilot or assigned or ai', observer_lua)
        self.assertIn('docked ~= false or docking ~= false or stored ~= false', playback_x4_lua)
        self.assertIn('or pilot or assigned or ai', playback_x4_lua)

        # Drive real Lua company_cockpit_observer.lua (new_multi) + company_observer_stream.lua ->
        # CompanyMotionSource -> CompanyMotionObserver -> ReconnectingCompanyMotionClient -> CompanyMotionService.
        est_grant = self._admit(1, EST_INDEX)
        bbs_grant = self._admit(2, BBS_INDEX)
        self.service.set_running(True)  # window 1
        self.service.set_running(False)  # window 2
        self.service.set_running(True)  # window 3

        est_source = CompanyMotionSource(cockpit_radar_playback=True)
        bbs_source = CompanyMotionSource(cockpit_radar_playback=True)
        self.addCleanup(est_source.close)
        self.addCleanup(bbs_source.close)
        est_udp, est_prefix, _ = _open_local_udp_endpoint(est_source, EST_INDEX)
        bbs_udp, bbs_prefix, _ = _open_local_udp_endpoint(bbs_source, BBS_INDEX)
        self.addCleanup(est_udp.close)
        self.addCleanup(bbs_udp.close)

        est_client = ReconnectingCompanyMotionClient.observing(
            self.service.port, est_grant, est_source, lambda addr: addr == est_udp.getsockname(),
        )
        bbs_client = ReconnectingCompanyMotionClient.observing(
            self.service.port, bbs_grant, bbs_source, lambda addr: addr == bbs_udp.getsockname(),
        )
        self.addCleanup(est_client.close)
        self.addCleanup(bbs_client.close)

        clock = [2000.0]
        lua = LuaRuntime()
        observer_mod = _load_lua_module(lua, 'src/authority/lua/company_cockpit_observer.lua')
        stream_mod = _load_lua_module(lua, 'src/authority/lua/company_observer_stream.lua')

        est_locally_docked_or_crewed = [True]
        md_callback = [None]

        def md_issue(args):
            # Models company_cockpit_observer.xml rejecting docked/crewed EST -> MULTI|0|-
            if est_locally_docked_or_crewed[0]:
                reply = f'{args["request_id"]}|{REGISTRY_EPOCH}|MULTI|0|-'
            else:
                reply = f'{args["request_id"]}|{REGISTRY_EPOCH}|MULTI|1|{EST_INDEX},{EST_ACTOR},{SECTOR},{EST_CODE},radar'
            md_callback[0](None, reply)
            return True

        def verify_radar(actor_id, sector, code):
            if est_locally_docked_or_crewed[0]:
                return None  # Models check_company_ship rejecting docked/crewed ship.
            return lua.table(actor=actor_id, space=1, sector_macro=sector, code=code, mode='radar')

        multi = observer_mod.new_multi(
            lua.table(epoch=REGISTRY_EPOCH, nonce='c' * 32, issued_count=BBS_INDEX),
            BBS_INDEX,
            3,
            lua.table(
                clock=lambda: clock[0],
                probe=lambda: lua.table(mode='multi', hud_hull=None, hud_mode='none'),
                parse_actor=lambda text: int(text, 16),
                verify_radar_actor=verify_radar,
                validate_actor=lambda hull: not est_locally_docked_or_crewed[0],
                register=lambda cb: (md_callback.__setitem__(0, cb) or True),
                issue=md_issue,
            ),
        )

        def lua_recv(_):
            try:
                return bbs_udp.recv(MAX_ORIENTED_OBSERVER_DATAGRAM + 128).decode('ascii')
            except BlockingIOError:
                return None

        def lua_send(_, packet):
            encoded = packet.encode('ascii')
            return bbs_udp.send(encoded) == len(encoded)

        played_f3 = []
        playback_f3 = lua.table(
            view=lambda *_: None,
            tick=lambda *_: None,
            end_track=lambda *_: None,
            sample=lambda _, bound, serial, sample, arrival, slot: played_f3.append(
                (int(sample.index), int(sample.sequence), slot)
            ),
        )
        readers = lua.table(map=lua.table(tick=lambda _: None, matches=lambda *_: False))
        for name in ('cockpit', 'cockpit2', 'cockpit3'):
            readers[name] = multi.readers[name]
        bbs_stream = stream_mod.new(
            readers, REGISTRY_EPOCH, lua.table(send=lua_send, receive=lua_recv), bbs_prefix,
            lambda: clock[0], playback_f3, multi,
        )

        with patch('authority.company_motion_service.time.monotonic', side_effect=lambda: clock[0]), \
                patch('authority.company_motion_client.time.monotonic', side_effect=lambda: clock[0]), \
                patch('authority.company_motion_reconnect.time.monotonic', side_effect=lambda: clock[0]), \
                patch('authority.company_motion_observer.time.monotonic', side_effect=lambda: clock[0]), \
                patch('authority.company_motion_observer.time.perf_counter', side_effect=lambda: clock[0]), \
                patch('authority.company_motion_source.native_capture_now', side_effect=lambda: clock[0]):
            bbs_stream.tick(bbs_stream, True)
            _pump(self.service, [est_client, bbs_client], steps=15, sleep_s=0.0)

            # EST flies and delivers 20 accepted samples while EST's local hull on BBS stays docked/crewed.
            for seq in range(1, 21):
                clock[0] += 0.2
                bbs_stream.tick(bbs_stream, True)
                est_udp.send(
                    (est_prefix + _sample4_packet(EST_INDEX, seq, clock[0], x=100.0 + seq, vx=None if seq == 1 else 5.0)).encode('ascii')
                )
                _pump(self.service, [est_client, bbs_client], steps=5, sleep_s=0.0)

            self.assertEqual(est_client.stats()['samples_acknowledged'], 20)
            self.assertEqual(self._peer_for(2).grant.traffic.view_updates, 0)
            self.assertEqual(bbs_client.stats()['snapshots_received'], 0)

            # Control: once EST's local hull on BBS is undocked and uncrewed, BBS immediately subscribes & receives.
            est_locally_docked_or_crewed[0] = False
            clock[0] += 0.2
            bbs_stream.tick(bbs_stream, True)
            _pump(self.service, [est_client, bbs_client], steps=15, sleep_s=0.0)
            bbs_stream.tick(bbs_stream, True)
            _pump(self.service, [est_client, bbs_client], steps=10, sleep_s=0.0)

            self.assertEqual(self._peer_for(2).grant.traffic.view_updates, 1)
            self.assertEqual(self._peer_for(2).views, {SECTOR: frozenset({EST_INDEX})})
            self.assertEqual(bbs_client.stats()['snapshots_received'], 1)
            self.assertEqual(bbs_source.observer_stats()['samples_confirmed'], 1)

    def test_sampler_failure_couples_to_observer_shutdown_in_company_motion_source_lua(self):
        """Finding 4: on pushed 61d0d0fc, any sampler failure flips available() false and calls observe(false) forever."""
        lua = LuaRuntime()
        mod = _load_lua_module(lua, 'src/authority/lua/company_motion_source.lua')
        observe_calls = []

        observer = lua.table(
            tick=lambda _, enabled: observe_calls.append(bool(enabled)),
            close=lambda _: None,
        )
        fake_sampler = lua.table(
            register=lambda *_: False,  # e.g. docked register_dock_values or any pre-first-sample fault
            state=lambda _: 'failed',
        )
        src = mod.new(lua.table(
            observer=observer,
            observer_fault=lambda: None,
            epoch=REGISTRY_EPOCH,
            index=BBS_INDEX,
            available=lambda: True,
            actor=lambda: 12345,
            send=lambda _: True,
            make_sampler=lambda *_: fake_sampler,
        ))

        src.set_running(src, True)
        src.tick(src)  # First tick: observe(True), then sampler:register() fails -> failed = true.
        src.tick(src)  # Subsequent ticks: available() is permanently false -> observe(False)!
        src.tick(src)
        self.assertEqual(observe_calls, [True, False, False])


if __name__ == '__main__':
    unittest.main()
