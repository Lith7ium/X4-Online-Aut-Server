"""Offline regression cases for pilot motion continuity during stock highway transfers.

Synthetic/mocked FFI, LuaJIT, and loopback socket checks only; never launches X4.
"""
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from authority.company_motion_client import CompanyMotionClient
from authority.company_motion_frames import MAX_SAMPLE_AGE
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


if __name__ == '__main__':
    unittest.main()
