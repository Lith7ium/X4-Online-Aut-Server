"""Loopback IPC and real Lua sampler with synthetic selected-seat observations."""
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import threading
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from authority.client_seat_overlay import company_motion_config, company_motion_md, company_motion_ui
from authority.company_motion_client import CompanyMotionClient
from authority.company_motion_frames import MAX_COUNTER, MAX_SAMPLE_AGE
from authority.company_motion_reconnect import ReconnectingCompanyMotionClient
from authority.company_motion_observer import MAX_OBSERVER_DATAGRAM
from authority.company_motion_source import CompanyMotionSource
from authority.company_npc_measurement import NPC_CODE, NPC_INDEX, PILOT_INDEX, RADAR_ENDED, REGISTRY_EPOCH, SECTOR


class CompanyMotionSourceTest(unittest.TestCase):
    def test_only_opted_in_cockpit_passes_shield_preview_to_health_bridge(self):
        for enabled in (False, True):
            with self.subTest(enabled=enabled):
                source = CompanyMotionSource()
                self.addCleanup(source.close)
                source.enable_cockpit_health(**({'shield_preview_trial': True} if enabled else {}))
                config = source.configure('a' * 32, 1)
                self.assertEqual('shield_preview_trial' in config, enabled)
                if enabled:
                    self.assertIs(config['shield_preview_trial'], True)
                with patch('authority.company_motion_source.CompanyCockpitHealthBridge') as bridge:
                    actual = source.bind_cockpit_health({'epoch': 'a' * 32, 'index': 1, 'generation': 'b' * 32})
                self.assertIs(actual, bridge.return_value)
                self.assertEqual('shield_preview_trial' in bridge.call_args.kwargs, enabled)
                if enabled:
                    self.assertIs(bridge.call_args.kwargs['shield_preview_trial'], True)

    def test_private_radar_contact_is_authenticated_fresh_and_fenced(self):
        for options in ({}, {'cockpit_radar_playback': True, 'playback_index': 2}):
            with self.assertRaisesRegex(ValueError, 'requires automatic cockpit'):
                CompanyMotionSource(private_radar_contact=True, **options)
        epoch = 'a' * 32
        source = CompanyMotionSource(cockpit_radar_playback=True, private_radar_contact=True)
        self.addCleanup(source.close)
        config = source.configure(epoch, 1)
        self.assertIs(config['private_radar_contact'], True)
        destination = ('127.0.0.1', config['port'])
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as native, \
                socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as foreign, \
                patch('authority.company_motion_source.native_capture_now', return_value=50.0) as clock:
            native.bind(('127.0.0.1', 0))
            validate = lambda address: address == native.getsockname()
            source.observe(validate)

            def scope(stamp, revision=1, sector='sector_a', radius=900, *, nonce=config['nonce'], peer=native):
                row = f'RADAR_SCOPE|{nonce}|{epoch}|1|{revision}|{sector}|{radius}|{stamp}'
                peer.sendto(source._prefix() + row.encode('ascii'), destination)

            def send(row):
                native.sendto(source._prefix() + row.encode('ascii'), destination)

            scope(49.9, peer=foreign)
            scope(49.9, nonce='b' * 32)
            scope(49.74)
            scope(50.01)
            scope(49.9, radius=100000001)
            source.poll(validate)
            self.assertIsNone(source.radar_contact_scope())

            scope(49.85)
            scope(49.9, radius=1000)
            scope(49.89, revision=2)
            scope(49.95, sector='sector_b')
            source.poll(validate)
            self.assertEqual(source.radar_contact_scope(), ('sector_a', 1000.0, 49.9, 1))
            scope(50.0, radius=1100)
            source.poll(validate)
            self.assertEqual(source.radar_contact_scope(), ('sector_a', 1100.0, 50.0, 1))
            clock.return_value = 50.25
            self.assertIsNotNone(source.radar_contact_scope())
            clock.return_value = 50.251
            self.assertIsNone(source.radar_contact_scope())
            scope(50.2)
            source.poll(validate)
            self.assertEqual(source.radar_contact_scope(), ('sector_a', 900.0, 50.2, 2))

            scope(50.22, sector='-', radius=0)
            scope(50.23)
            source.poll(validate)
            self.assertIsNone(source.radar_contact_scope())
            scope(50.24, revision=2)
            source.poll(validate)
            self.assertEqual(source.radar_contact_scope(), ('sector_a', 900.0, 50.24, 3))
            send('GAP')
            scope(50.25, revision=2)
            source.poll(validate)
            self.assertIsNone(source.radar_contact_scope())

            clock.return_value = 50.4
            scope(50.3, revision=3)
            send(f'SAMPLE3|{epoch}|1|1|sector_b|10|50.31|1|2|3|0|0|0|')
            scope(50.32, revision=3, sector='sector_b')
            source.poll(validate)
            self.assertIsNone(source.radar_contact_scope())
            scope(50.33, revision=4, sector='sector_b')
            source.poll(validate)
            self.assertEqual(source.radar_contact_scope(), ('sector_b', 900.0, 50.33, 5))
            source.discard_pending_motion()
            scope(50.39, revision=4, sector='sector_b')
            source.poll(validate)
            self.assertIsNone(source.radar_contact_scope())
            clock.return_value = 50.5
            scope(50.45, revision=4, sector='sector_b')
            source.poll(validate)
            self.assertEqual(source.radar_contact_scope(), ('sector_b', 900.0, 50.45, 6))
            source.close()
            self.assertIsNone(source.radar_contact_scope())

    def test_placement_returns_only_to_the_current_cockpit_with_its_native_revision(self):
        epoch, generation = 'a' * 32, 'c' * 32
        contact = dict(index=2, code='ABC-002', generation=generation, sector_macro='sector_a',
                       sector_revision=0, sequence=3, x=10.5, y=0, z=1)
        readonly = CompanyMotionSource(cockpit_radar_playback=True, private_radar_contact=True)
        self.addCleanup(readonly.close)
        self.assertFalse(readonly.forward_radar_contact(contact, lambda address: True))

        source = CompanyMotionSource(cockpit_radar_playback=True, private_radar_placement=True)
        self.addCleanup(source.close)
        config = source.configure(epoch, 1)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as cockpit, \
                patch('authority.company_motion_source.native_capture_now', return_value=50.0) as clock:
            cockpit.bind(('127.0.0.1', 0))
            cockpit.settimeout(0.25)
            def owns_cockpit(address):
                return address == cockpit.getsockname()

            observer = source.observe(owns_cockpit)
            scope_frame = f'RADAR_SCOPE|{config["nonce"]}|{epoch}|1|17|sector_a|35000|50'
            cockpit.sendto(source._prefix() + scope_frame.encode('ascii'), ('127.0.0.1', config['port']))
            source.poll(owns_cockpit)
            self.assertEqual(source.radar_contact_scope(), ('sector_a', 35000.0, 50.0, 1))
            self.assertFalse(source.forward_radar_contact(contact, owns_cockpit))
            observer.set_pilot_roster((2,))
            self.assertEqual(cockpit.recv(1024), source._prefix() + f'ROSTER|{epoch}|1|2'.encode('ascii'))
            self.assertFalse(source.forward_radar_contact(contact, lambda address: False))
            self.assertFalse(source.forward_radar_contact(dict(contact, index=1), owns_cockpit))
            self.assertFalse(source.forward_radar_contact(dict(contact, sector_macro='sector_b'), owns_cockpit))
            with self.assertRaisesRegex(ValueError, 'invalid radar contact'):
                source.forward_radar_contact(dict(contact, x=float('nan')), owns_cockpit)
            self.assertTrue(source.forward_radar_contact(contact, owns_cockpit))
            expected = f'RADAR_CONTACT|{epoch}|2|ABC-002|{generation}|sector_a|0|3|10.5|0|1|17|50.5|1'
            self.assertEqual(cockpit.recv(1024), source._prefix() + expected.encode('ascii'))
            for revision, start in ((0, 1), (2, 0), (2, True), (2, 4)):
                with self.assertRaisesRegex(ValueError, 'invalid radar contact'):
                    source.forward_radar_contact(dict(contact, sector_revision=revision, visit_start_sequence=start),
                                                 owns_cockpit)
            visit = dict(contact, sector_revision=2, visit_start_sequence=2)
            self.assertTrue(source.forward_radar_contact(visit, owns_cockpit))
            expected = f'RADAR_CONTACT|{epoch}|2|ABC-002|{generation}|sector_a|2|3|10.5|0|1|17|50.5|1|2'
            self.assertEqual(cockpit.recv(1024), source._prefix() + expected.encode('ascii'))
            clock.return_value = 50.251
            self.assertFalse(source.forward_radar_contact(contact, owns_cockpit))

    def test_continuous_playback_requires_automatic_cockpit_and_serializes_explicit_opt_in(self):
        for options in ({}, {'cockpit_radar_playback': True, 'playback_index': 1074}):
            with self.assertRaisesRegex(ValueError, 'requires automatic cockpit'):
                CompanyMotionSource(cockpit_continuous_playback=True, **options)
        for enabled in (False, True):
            source = CompanyMotionSource(cockpit_radar_playback=True, cockpit_continuous_playback=enabled)
            try:
                installed = company_motion_config(source, 1073, {
                    'epoch': 'a' * 32, 'operational_bits': '1' * 2000,
                })
                self.assertEqual('cockpit_continuous_playback=true' in installed, enabled)
            finally:
                source.close()

    def test_local_npc_measurement_opt_in_requires_pinned_read_only_seat(self):
        target = (NPC_INDEX, NPC_CODE)
        operational = '1' * PILOT_INDEX
        defaults = CompanyMotionSource(observed_npc=target)
        self.addCleanup(defaults.close)
        self.assertFalse(defaults.registered_npc_local_measurement)
        self.assertNotIn('registered_npc_local_measurement',
                         defaults.configure(REGISTRY_EPOCH, PILOT_INDEX, operational_bits=operational))
        for options in ({}, {'observed_npc': (NPC_INDEX, 'ABC-123')},
                        {'observed_npc': target, 'registered_npc_hold_trial': True},
                        {'observed_npc': target, 'registered_npc_hold_trial': True,
                         'registered_npc_alignment_trial': True}):
            with self.assertRaisesRegex(ValueError, 'read-only observation'):
                CompanyMotionSource(registered_npc_local_measurement=True, **options)
        source = CompanyMotionSource(observed_npc=target, registered_npc_local_measurement=True)
        self.addCleanup(source.close)
        for epoch, index in (('b' * 32, PILOT_INDEX), (REGISTRY_EPOCH, PILOT_INDEX - 1)):
            with self.assertRaisesRegex(ValueError, 'verified HVC-420'):
                source.configure(epoch, index, operational_bits=operational)
        settings = source.configure(REGISTRY_EPOCH, PILOT_INDEX, operational_bits=operational)
        self.assertTrue(source.registered_npc_local_measurement)
        self.assertTrue(settings['registered_npc_local_measurement'])
        self.assertIsNone(source.take_npc_measurement())

    def test_owned_udp_measurement_is_latest_only_and_ends_once_beside_own_motion(self):
        source = CompanyMotionSource(observed_npc=(NPC_INDEX, NPC_CODE), registered_npc_local_measurement=True)
        self.addCleanup(source.close)
        settings = source.configure(REGISTRY_EPOCH, PILOT_INDEX, operational_bits='1' * PILOT_INDEX)
        destination = ('127.0.0.1', settings['port'])
        prefix = source._prefix()

        def point(sequence, capture, *, actor='0xabc', code=NPC_CODE, game=12, sector=SECTOR):
            return f'NPC_POINT|{NPC_INDEX}|{code}|{sector}|{actor}|{sequence}|visible|{capture}|{game}|1|2|3|4|5|6'

        def own(sequence):
            return f'SAMPLE3|{REGISTRY_EPOCH}|{PILOT_INDEX}|{sequence}|{SECTOR}|20|{sequence}|1|2|3|0|0|0|'

        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as owned, \
                socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as foreign, \
                patch('authority.company_motion_source.native_capture_now', return_value=100) as clock:
            owned.bind(('127.0.0.1', 0))
            validate = Mock(side_effect=lambda address: address == owned.getsockname())
            observer = source.observe(validate)
            observer.bind_views(Mock())

            def send(*rows):
                for row in rows:
                    owned.sendto(prefix + row.encode('ascii'), destination)

            foreign.sendto(prefix + point(9, 99.9).encode('ascii'), destination)
            owned.sendto(b'C|' + b'f' * 32 + b'|' + settings['generation'].encode() + b'|'
                         + point(8, 99.8).encode('ascii'), destination)
            owned.sendto(b'C|' + settings['lease'].encode() + b'|' + b'f' * 32 + b'|'
                         + point(7, 99.7).encode('ascii'), destination)
            # The untrusted map must not convert a point into radar telemetry.
            send(f'VIEW|map|1|{REGISTRY_EPOCH}|{SECTOR}|{NPC_INDEX}|0xabc|{NPC_CODE}',
                 point(6, 99.6), own(1))
            self.assertEqual(source.poll(validate)['sequence'], 1)
            self.assertIsNone(source.take_npc_measurement())
            self.assertIsNone(observer.cockpit_binding())
            self.assertEqual(validate.call_count, 2)

            radar = f'VIEW|cockpit|1|{REGISTRY_EPOCH}|{SECTOR}|{NPC_INDEX}|0xabc|{NPC_CODE}'
            send(point(1, 99.1), radar, own(2))
            self.assertEqual(source.poll(validate)['sequence'], 2)
            self.assertEqual(observer.cockpit_binding(), (SECTOR, NPC_INDEX, '0xabc', NPC_CODE))
            self.assertEqual(source.take_npc_measurement()['sequence'], 1)
            send(radar, point(2, 99.15), point(3, 99.2), point(3, 99.3), point(4, 99.1))
            self.assertIsNone(source.poll(validate))
            measurement = source.take_npc_measurement()
            self.assertEqual((measurement['index'], measurement['sequence'], measurement['actor']),
                             (NPC_INDEX, 3, '0xabc'))
            self.assertEqual(measurement['velocity_m_per_game_second'], [4., 5., 6.])
            self.assertIsNone(source.take_npc_measurement())
            measurement['sequence'] = 0  # The caller cannot reset the producer's progress.

            send(point(3, 99.3), point(4, 99.4, actor='0xabd'), point(4, 99.5, game=11),
                 point(5, 98), point(5, 101), point(5, 99.7, code='ABC-123'),
                 point(5, 99.7, sector='sector_other'),
                 point(5, 'NaN'), point(5, 99.7).replace('|1|2|3|', '|1_0|2|3|'),
                 point(5, 99.7) + '|' + 'Z' * 600, own(3))
            owned.sendto(prefix + b'NPC_POINT|\xff', destination)
            self.assertEqual(source.poll(validate)['sequence'], 3)
            self.assertIsNone(source.take_npc_measurement())

            self.assertEqual(source.motion_gap_count, 0)
            send(point(4, 99.7), 'GAP', point(5, 99.8))
            self.assertIsNone(source.poll(validate))
            self.assertEqual(source.motion_gap_count, 1)
            self.assertIsNone(source.take_npc_measurement())
            send(own(4), point(5, 99.8))
            self.assertEqual(source.poll(validate)['sequence'], 4)
            errors = []

            def read_from_wrong_thread():
                try:
                    source.take_npc_measurement()
                except RuntimeError as error:
                    errors.append(str(error))

            thread = threading.Thread(target=read_from_wrong_thread)
            thread.start()
            thread.join(timeout=1)
            self.assertEqual(errors, ['exclusive company motion owner thread required'])
            self.assertEqual(source.take_npc_measurement()['sequence'], 5)

            send(point(6, 99.9))
            self.assertIsNone(source.poll(validate))
            clock.return_value = 101
            self.assertIsNone(source.take_npc_measurement())
            clock.return_value = 100
            send(point(6, 100))
            self.assertIsNone(source.poll(validate))
            self.assertIsNone(source.take_npc_measurement())

            send(point(7, 100), f'VIEW|cockpit|2|{REGISTRY_EPOCH}|-|0|-|-',
                 f'NPC_END|{NPC_INDEX}|ABC-123')
            self.assertIsNone(source.poll(validate))
            self.assertIsNone(source.take_npc_measurement())  # Map retains its view.
            self.assertIsNone(observer.cockpit_binding())
            send(f'NPC_END|{NPC_INDEX}|{NPC_CODE}', own(5), f'NPC_END|{NPC_INDEX}|{NPC_CODE}', point(8, 100))
            self.assertEqual(source.poll(validate)['sequence'], 5)
            self.assertIs(source.take_npc_measurement(), RADAR_ENDED)
            self.assertIsNone(source.take_npc_measurement())
            send(f'VIEW|cockpit|3|{REGISTRY_EPOCH}|{SECTOR}|{NPC_INDEX}|0xabc|{NPC_CODE}', point(9, 100))
            self.assertIsNone(source.poll(validate))
            self.assertIsNone(source.take_npc_measurement())

    def test_local_npc_datagram_limit_and_measurement_without_observer(self):
        source = CompanyMotionSource(observed_npc=(NPC_INDEX, NPC_CODE), registered_npc_local_measurement=True)
        self.addCleanup(source.close)
        settings = source.configure(REGISTRY_EPOCH, PILOT_INDEX, operational_bits='1' * PILOT_INDEX)
        destination = ('127.0.0.1', settings['port'])
        prefix = source._prefix()
        point = f'NPC_POINT|{NPC_INDEX}|{NPC_CODE}|{SECTOR}|0xabc|1|visible|99.9|12|1|2|3|4|5|6'.encode()
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as owned, \
                patch('authority.company_motion_source.native_capture_now', return_value=100):
            owned.bind(('127.0.0.1', 0))
            validate = lambda address: address == owned.getsockname()
            owned.sendto(prefix + point, destination)
            owned.sendto(prefix + f'NPC_END|{NPC_INDEX}|{NPC_CODE}'.encode(), destination)
            self.assertIsNone(source.poll(validate))
            self.assertIsNone(source.take_npc_measurement())

            at_limit = (prefix + point).ljust(MAX_OBSERVER_DATAGRAM, b'0')
            with patch.object(source, '_receive_npc_measurement', wraps=source._receive_npc_measurement) as receive:
                owned.sendto(at_limit, destination)
                owned.sendto(at_limit + b'0', destination)
                self.assertIsNone(source.poll(validate))
                receive.assert_called_once_with(at_limit[len(prefix):])

            def owned_sample(sequence, size):
                header = prefix + f'SAMPLE3|{REGISTRY_EPOCH}|{PILOT_INDEX}|{sequence}|{SECTOR}|'.encode()
                body = f'20|{sequence}|1|2|3|0|0|0|'.encode()
                return header + b'0' * (size - len(header) - len(body)) + body

            owned.sendto(owned_sample(1, 512), destination)
            self.assertEqual(source.poll(validate)['sequence'], 1)
            owned.sendto(owned_sample(2, 513), destination)
            with self.assertRaisesRegex(ValueError, 'invalid local company motion packet'):
                source.poll(validate)

    def test_hold_trial_is_explicit_and_bound_to_a_single_vanilla_pair(self):
        target = (943, 'MFQ-419')
        epoch = '26a1a365c66788aa06f0aeb9e18ff62e'
        operational = '1' * 1073
        observer = CompanyMotionSource(observed_npc=target)
        self.addCleanup(observer.close)
        self.assertNotIn('registered_npc_hold_trial', observer.configure(epoch, 1073, operational_bits=operational))
        self.assertNotIn('authority_saved_replica_control.xml', company_motion_md(observer))
        self.assertNotIn('saved_replica_control.lua', company_motion_ui(observer))
        with self.assertRaisesRegex(ValueError, 'requires observation'):
            CompanyMotionSource(observed_npc=(943, 'NPC-042'), registered_npc_hold_trial=True)
        trial = CompanyMotionSource(observed_npc=target, registered_npc_hold_trial=True)
        self.addCleanup(trial.close)
        for world, pilot in ((epoch, 1072), ('b' * 32, 1073)):
            with self.assertRaisesRegex(ValueError, 'verified HVC-420'):
                trial.configure(world, pilot, operational_bits=operational)
        self.assertTrue(trial.configure(epoch, 1073, operational_bits=operational)['registered_npc_hold_trial'])
        self.assertIn('authority_saved_replica_control.xml', company_motion_md(trial))
        self.assertIn('registered_npc_hold_trial.lua', company_motion_ui(trial))

    def test_alignment_adds_only_local_cockpit_receive_time_and_clears_track_on_loss(self):
        epoch, generation = '26a1a365c66788aa06f0aeb9e18ff62e', 'd' * 32
        source = CompanyMotionSource(observed_npc=(943, 'MFQ-419'), registered_npc_hold_trial=True,
                                     registered_npc_alignment_trial=True)
        self.addCleanup(source.close)
        config = source.configure(epoch, 1073, operational_bits='1' * 1073)
        self.assertTrue(config['registered_npc_alignment_trial'])
        link = ReconnectingCompanyMotionClient.observing(1, {'ticket': 'f' * 64}, source, lambda peer: True)
        self.addCleanup(link.close)
        observer = source._observer
        packets = []
        observer._send = lambda packet: packets.append(packet) is None
        for slot in ('cockpit', 'map'):
            observer.receive(['VIEW', slot, '1', epoch, 'sector_a', '943', '0xab', 'MFQ-419'])
        sample = dict(version=3, epoch=epoch, index=943, sequence=7, generation=generation, sector_macro='sector_a',
                      source_time=31.0, capture_time=113.0, x=1.0, y=2.0, z=3.0, real_velocity=None)
        # Receipt uses the native capture clock: time.monotonic on Linux, QPC on Windows.
        with patch('authority.company_motion_observer.time.monotonic', return_value=29.0), \
                patch('authority.company_motion_observer.time.perf_counter', return_value=29.0):
            observer.snapshot(sample)
        rows = {packet.split('|')[1]: packet.split('|') for packet in packets if packet.startswith('REMOTE|')}
        self.assertEqual((len(rows['cockpit']), rows['cockpit'][-2:]), (17, ['113', '29']))
        self.assertEqual((len(rows['map']), rows['map'][-1]), (16, '113'))
        link._on_transport_lost(943, generation)
        self.assertTrue(any(packet.startswith('END|cockpit|') for packet in packets))
        self.assertIsNone(observer.resume_route())

    def test_loopback_coalesces_and_refuses_foreign_peer_and_selection(self):
        source = CompanyMotionSource()
        self.addCleanup(source.close)
        epoch = 'a' * 32
        config = source.configure(epoch, 1961)
        self.assertEqual(source.registry, (epoch, 1961))
        self.assertEqual(source.local_generation, config['generation'])
        destination = ('127.0.0.1', config['port'])
        prefix = f'C|{config["lease"]}|{config["generation"]}|'
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as owned, \
                socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as foreign:
            owned.bind(('127.0.0.1', 0))
            validate = lambda peer: peer == owned.getsockname()
            payload = f'{prefix}SAMPLE3|{epoch}|1961|'
            foreign.sendto(f'{payload}100|sector_a|20|20|1|2|3|10|0|0|'.encode(), destination)
            self.assertIsNone(source.poll(validate))
            owned.sendto(f'{payload}1|sector_a|20|1|1|2|3|-|-|-|'.encode(), destination)
            owned.sendto(f'{payload}2|sector_a|20|2|2|2|3|10|0|0|'.encode(), destination)
            newest = source.poll(validate)
            self.assertEqual((newest['sequence'], newest['x'], newest['capture_time']), (2, 2, 2))
            self.assertIsNone(newest['real_velocity'])
            self.assertIsNone(source.poll(validate))
            owned.sendto(f'{payload}3|sector_a|20|3|3|2|3|10|0|0|'.encode(), destination)
            self.assertEqual(source.poll(validate)['real_velocity'], {'x': 10, 'y': 0, 'z': 0})
            owned.sendto(f'{payload}4|sector_b|20|4|4|2|3|-|-|-|'.encode(), destination)
            owned.sendto(f'{payload}5|sector_b|20|5|5|2|3|10|0|0|'.encode(), destination)
            newest = source.poll(validate)
            self.assertEqual(newest['sequence'], 5)
            self.assertIsNone(newest['real_velocity'])
            owned.sendto(f'{payload}6|sector_b|20|6|6|2|3|10|0|0|'.encode(), destination)
            owned.sendto(f'{prefix}GAP'.encode(), destination)
            self.assertIsNone(source.poll(validate))
            owned.sendto(f'{prefix}SAMPLE3|{epoch}|1960|7|sector_b|20|7|7|2|3|10|0|0|'.encode(), destination)
            with self.assertRaisesRegex(ValueError, 'foreign local'):
                source.poll(validate)

    def test_lua_visit_survives_udp_loss_and_does_not_repeat_after_pause(self):
        luajit = shutil.which('luajit')
        runner = [luajit] if luajit else [sys.executable, 'tests/run_fixture_lua.py']
        trace = subprocess.check_output(
            [*runner, 'tests/authority_company_motion_source.lua', 'sector-visits'], cwd=ROOT).splitlines()
        samples = {int(row.split(b'|')[3]): row for row in trace if row != b'GAP'}
        self.assertEqual([int(row.split(b'|')[-2]) for row in samples.values()],
                         [1, 1, 3, 4, 4, 4, 4, 4, 9, 10, 10])
        source = CompanyMotionSource(sector_visit_trial=True, flight_trail_trial=True)
        self.addCleanup(source.close)
        config = source.configure('a' * 32, 1961)
        self.assertIs(config['sector_visit_trial'], True)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as game:
            game.bind(('127.0.0.1', 0))

            def receive(*sequences):
                for sequence in sequences:
                    payload = samples[sequence] if sequence else b'GAP'
                    game.sendto(source._prefix() + payload, ('127.0.0.1', config['port']))
                return source.poll(lambda peer: peer == game.getsockname())

            first = receive(1, 2)
            # B3 and A4 disappear. Both subsequent A samples have a rate
            # in Lua, but the first delivered pose must open a new baseline.
            returned = receive(5, 6)
            self.assertEqual(source.coalesced_return(first, returned), [3, 4])
            self.assertEqual(returned['orientation'], dict(yaw=0.25, pitch=-0.5, roll=0))
            self.assertIsNone(returned['real_velocity'])
            self.assertEqual(source.flight_trail.previous_points(returned), [])
            resumed = receive(0, 7)
            self.assertIsNone(source.coalesced_return(returned, resumed))
            self.assertIsNone(resumed['real_velocity'])
            moving = receive(3, 4, 8)  # two stale arrivals
            self.assertEqual(moving['real_velocity']['x'], 10)
            self.assertIsNone(source.coalesced_return(resumed, moving))
            second_return = receive(11)
            self.assertEqual(source.coalesced_return(moving, second_return), [9, 10])
            self.assertIsNone(second_return['real_velocity'])

    def test_sector_visit_datagrams_fit_existing_limits_and_require_matching_mode(self):
        epoch = 'a' * 32
        # Long decimal representations in Lua's %.17g format, including
        # negative exponents and the largest supported sequence number.
        tiny = '2.2250738585072014e-308'
        for version in (3, 4):
            fields = [f'SAMPLE{version}', epoch, '200000', str(MAX_COUNTER), 'a' * 128,
                      tiny, tiny, *(['-' + tiny] * (9 if version == 4 else 6))]
            for enabled in (False, True):
                with self.subTest(version=version, enabled=enabled), socket.socket(
                        socket.AF_INET, socket.SOCK_DGRAM) as game:
                    source = CompanyMotionSource(sector_visit_trial=enabled)
                    self.addCleanup(source.close)
                    config = source.configure(epoch, 200000)
                    game.bind(('127.0.0.1', 0))

                    def send(with_visit):
                        suffix = [str(MAX_COUNTER)] if with_visit else []
                        payload = '|'.join([*fields, *suffix, '']).encode()
                        game.sendto(source._prefix() + payload, ('127.0.0.1', config['port']))
                        return source.poll(lambda peer: peer == game.getsockname())

                    with self.assertRaisesRegex(ValueError, 'motion packet'):
                        send(not enabled)
                    self.assertEqual(send(enabled)['sequence'], MAX_COUNTER)

    def test_visit_boundaries_must_fit_the_received_measurements(self):
        epoch = 'a' * 32
        source = CompanyMotionSource(sector_visit_trial=True)
        self.addCleanup(source.close)
        destination = ('127.0.0.1', source.configure(epoch, 1)['port'])
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as game:
            game.bind(('127.0.0.1', 0))

            def receive(sequence, sector, first):
                packet = f'SAMPLE3|{epoch}|1|{sequence}|{sector}|{sequence}|{sequence}|1|2|3|10|0|0|{first}|'
                game.sendto(source._prefix() + packet.encode(), destination)
                return source.poll(lambda peer: peer == game.getsockname())

            baseline = receive(5, 'sector_a', 2)
            for sector, start in [('sector_a', 1), ('sector_a', 5), ('sector_a', 6),
                                  ('sector_b', 2), ('sector_b', 5), ('sector_b', 9),
                                  ('sector_b', 0), ('sector_b', '06'), ('sector_b', '-1')]:
                with self.subTest(sector=sector, start=start), self.assertRaisesRegex(ValueError, 'visit'):
                    receive(8, sector, start)
            # Neither a rejected boundary nor several dropped A measurements
            # should invent a visit or suppress ordinary flight.
            latest = receive(8, 'sector_a', 2)
            self.assertEqual(latest['real_velocity']['x'], 10)
            self.assertIsNone(source.coalesced_return(baseline, latest))
            self.assertIsNone(receive(10, 'sector_b', 9)['real_velocity'])

    def test_only_a_measured_different_sector_proves_a_coalesced_return(self):
        source = CompanyMotionSource()
        self.addCleanup(source.close)
        epoch = 'a' * 32
        destination = ('127.0.0.1', source.configure(epoch, 1)['port'])
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as game:
            game.bind(('127.0.0.1', 0))

            def sample(sequence, sector='sector_a'):
                data = f'SAMPLE3|{epoch}|1|{sequence}|{sector}|{sequence}|{sequence}|1|2|3|-|-|-|'
                game.sendto(source._prefix() + data.encode(), destination)

            def poll():
                return source.poll(lambda peer: peer == game.getsockname())

            sample(1)
            first = poll()
            game.sendto(source._prefix() + b'GAP', destination)
            sample(4)
            self.assertIsNone(source.coalesced_return(first, poll()))
            sample(3, 'sector_b')  # Out of order, so it cannot establish a visit.
            sample(5)
            self.assertIsNone(source.coalesced_return(first, poll()))
            sample(6, 'sector_b')
            sample(7)
            sample(8)
            latest = poll()
            self.assertEqual(source.coalesced_return(first, latest), [6, 7])
            self.assertIsNone(source.coalesced_return(latest, latest))
            source.discard_pending_motion()
            self.assertIsNone(source.coalesced_return(first, latest))

    def test_bounded_drain_retains_final_brake_but_respects_gap_age_and_peer(self):
        source = CompanyMotionSource(cockpit_radar_playback=True, cockpit_max_pilots=1)
        self.addCleanup(source.close)
        epoch = 'a' * 32
        config = source.configure(epoch, 1073)
        destination = ('127.0.0.1', config['port'])
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as owned, \
                patch('authority.company_motion_source.native_capture_now', return_value=102) as clock:
            owned.bind(('127.0.0.1', 0))
            validate = Mock(side_effect=lambda address: address == owned.getsockname())
            source.observe(validate)
            view = f'VIEW|cockpit|1|{epoch}|sector_a|1074|0xabc|KHI-630'

            def send(body):
                owned.sendto(source._prefix() + body.encode('ascii'), destination)

            def sample(sequence, rate=0):
                send(f'SAMPLE3|{epoch}|1073|{sequence}|sector_a|20|{100 + sequence / 10}'
                     f'|{sequence}|2|3|{rate}|0|0|')

            def backlog(sequence):
                sample(sequence)
                for _ in range(32):
                    send(view)
                self.assertIsNone(source.poll(validate))  # One VIEW is still queued.

            sample(1, rate=10)
            self.assertEqual(source.poll(validate)['sequence'], 1)
            backlog(2)
            brake = source.poll(validate)
            self.assertEqual((brake['sequence'], brake['real_velocity']), (2, dict(x=0, y=0, z=0)))
            self.assertIsNone(source.poll(validate))

            backlog(3)
            send('GAP')
            self.assertIsNone(source.poll(validate))
            backlog(4)
            sample(5, rate=12)
            self.assertEqual(source.poll(validate)['sequence'], 5)
            backlog(6)
            clock.return_value = 100.6 + MAX_SAMPLE_AGE
            self.assertIsNone(source.poll(validate))
            clock.return_value = 102
            validate.side_effect = None
            # The observer suffix cannot release a deferred sample once native ownership fails.
            validate.return_value = True
            backlog(7)
            validate.return_value = False
            self.assertIsNone(source.poll(validate))
            validate.return_value = True
            self.assertIsNone(source.poll(validate))

    def test_client_resume_and_rebind_keep_fresh_pose_behind_old_datagrams(self):
        source = CompanyMotionSource(cockpit_radar_playback=True, cockpit_max_pilots=1)
        self.addCleanup(source.close)
        epoch = 'a' * 32
        config = source.configure(epoch, 1073)
        destination = ('127.0.0.1', config['port'])
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as owned, \
                patch('authority.company_motion_client.socket.create_connection') as connect, \
                patch('authority.company_motion_source.native_capture_now', return_value=100) as clock:
            owned.bind(('127.0.0.1', 0))
            validate = lambda address: address == owned.getsockname()
            source.observe(validate)
            connect.return_value.send.side_effect = len
            credential = dict(epoch=epoch, generation='b' * 32, session_epoch='c' * 32,
                              index=1073, ticket='f' * 64)

            def send(body):
                owned.sendto(source._prefix() + body.encode('ascii'), destination)

            def sample(sequence):
                send(f'SAMPLE3|{epoch}|1073|{sequence}|sector_a|20|{100 + sequence / 10}'
                     f'|{sequence}|2|3|0|0|0|')

            def backlog(sequence):
                sample(sequence)
                for _ in range(32):
                    send(f'VIEW|cockpit|1|{epoch}|sector_a|1074|0xabc|KHI-630')
                self.assertIsNone(source.poll(validate))
                sample(sequence + 1)  # Also leave an unread own pose in the old drain.

            def after_resume(window, running):
                if window == 3 and running:
                    sample(3)  # Native capture after the resume, in the same UDP drain.
                    clock.return_value = 100.31

            client = CompanyMotionClient(1, credential, source, validate, on_clock=after_resume)
            bind = dict(kind='motion_bound', window=1, running=True, last_sequence=0)
            client._receive(bind)
            backlog(1)
            clock.return_value = 100.21
            client._receive(dict(kind='motion_state', window=2, running=False))
            clock.return_value = 100.25
            resume = dict(kind='motion_state', window=3, running=True)
            with patch('authority.company_motion_client.read_frames', return_value=[resume]):
                client.poll()
            self.assertIsNotNone(client._awaiting_sample)
            self.assertEqual(client._awaiting_sample['sequence'], 3)
            self.assertIsNone(source.poll(validate))

            backlog(4)
            clock.return_value = 100.51
            client.close(transport_lost=True)
            rebound = CompanyMotionClient(1, credential, source, validate)
            self.addCleanup(rebound.close)
            clock.return_value = 100.55
            rebound._receive(dict(bind, window=3))
            sample(6)
            self.assertEqual(source.poll(validate)['sequence'], 6)
            self.assertIsNone(source.poll(validate))

    def test_first_local_motion_stages_require_matching_datagram_owned_peer_and_valid_pose(self):
        stages = []
        source = CompanyMotionSource(on_stage=stages.append)
        self.addCleanup(source.close)
        epoch = 'a' * 32
        config = source.configure(epoch, 1961)
        destination = ('127.0.0.1', config['port'])
        prefix = source._prefix()
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as owned, \
                socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as foreign:
            owned.bind(('127.0.0.1', 0))
            validate = Mock(side_effect=lambda peer: peer == owned.getsockname())
            receive = Mock()
            receive.recvfrom.side_effect = [(prefix + b'GAP', ('192.0.2.1', 7)),
                                            (b'wrong-prefix|GAP', owned.getsockname()),
                                            BlockingIOError]
            with patch.object(source, '_socket', receive):
                self.assertIsNone(source.poll(validate))
            validate.assert_not_called()
            self.assertEqual(stages, [])

            foreign.sendto(prefix + b'GAP', destination)
            self.assertIsNone(source.poll(validate))
            self.assertEqual(stages, ['first_local_motion_datagram_matched'])

            owned.sendto(prefix + b'GAP', destination)
            self.assertIsNone(source.poll(validate))
            self.assertEqual(stages[-1], 'first_local_motion_peer_verified')
            owned.sendto(prefix + f'SAMPLE3|{epoch}|1960|1|sector_a|20|1|1|2|3|-|-|-|'.encode(),
                         destination)
            with self.assertRaisesRegex(ValueError, 'foreign local'):
                source.poll(validate)
            self.assertEqual(len(stages), 2)

            for sequence in (1, 2):
                owned.sendto(prefix + f'SAMPLE3|{epoch}|1961|{sequence}|sector_a|20|{sequence}|1|2|3|-|-|-|'.encode(),
                             destination)
                self.assertEqual(source.poll(validate)['sequence'], sequence)
            self.assertEqual(stages, ['first_local_motion_datagram_matched',
                                      'first_local_motion_peer_verified',
                                      'first_local_own_pose_validated'])

    def test_selected_sampler_only_captures_after_resume_and_resets_rates(self):
        luajit = shutil.which('luajit')
        runner = [luajit] if luajit else [sys.executable, 'tests/run_fixture_lua.py']
        subprocess.run([*runner, 'tests/authority_company_motion_source.lua'], cwd=ROOT, check=True)

    def test_auto_cockpit_roster_retries_on_the_owned_udp_peer_without_subscribing(self):
        source = CompanyMotionSource(cockpit_radar_playback=True, cockpit_max_pilots=1)
        self.addCleanup(source.close)
        epoch = 'a' * 32
        config = source.configure(epoch, 1961)
        destination = ('127.0.0.1', config['port'])
        prefix = source._prefix()
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as owned, \
                socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as foreign, \
                patch('authority.company_motion_observer.time.monotonic', return_value=10) as clock:
            owned.bind(('127.0.0.1', 0))
            owned.settimeout(.1)
            foreign.setblocking(False)
            validate = lambda peer: peer == owned.getsockname()
            observer = source.observe(validate)
            set_views = Mock()
            observer.bind_views(set_views)
            observer.set_pilot_roster(())
            observer.set_pilot_roster((12, 7354))
            foreign.sendto(prefix + b'GAP', destination)
            clock.return_value = 10.5
            source.poll(validate)
            with self.assertRaises(BlockingIOError):
                foreign.recv(576)
            owned.sendto(prefix + b'GAP', destination)
            source.poll(validate)
            clock.return_value = 11
            source.poll(validate)
            expected = prefix + f'ROSTER|{epoch}|2|12|7354'.encode()
            self.assertEqual(owned.recv(576), expected)

            observer.set_pilot_roster((12, 7354))
            for malformed in ((7354, 12), (12, 12), (1961,), (200001,), (True,), (1, 2, 3, 4)):
                observer.set_pilot_roster(malformed)
            source.poll(validate)
            with self.assertRaises(socket.timeout):
                owned.recv(576)
            clock.return_value = 11.5
            source.poll(validate)
            self.assertEqual(owned.recv(576), expected)
            observer.set_pilot_roster(())
            self.assertEqual(owned.recv(576), prefix + f'ROSTER|{epoch}|3'.encode())
            observer.set_pilot_roster(None)
            self.assertEqual(owned.recv(576), prefix + f'ROSTER|{epoch}|4|-'.encode())
            observer.set_pilot_roster(())
            self.assertEqual(owned.recv(576), prefix + f'ROSTER|{epoch}|5'.encode())
            set_views.assert_not_called()


class CompanyMotionObserverTest(unittest.TestCase):
    def setUp(self):
        self.epoch, self.generation = 'a' * 32, 'b' * 32
        self.source = CompanyMotionSource()
        self.addCleanup(self.source.close)
        config = self.source.configure(self.epoch, 1961)
        self.destination = ('127.0.0.1', config['port'])
        self.prefix = f'C|{config["lease"]}|{config["generation"]}|'.encode('ascii')
        self.owned = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.foreign = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        for peer in (self.owned, self.foreign):
            self.addCleanup(peer.close)
            peer.bind(('127.0.0.1', 0))
            peer.settimeout(.1)
        self.validator_live = True
        self.observer = self.source.observe(self.validate)
        self.views = []
        self.observer.bind_views(self.views.append)

    def validate(self, peer):
        return self.validator_live and peer == self.owned.getsockname()

    def send(self, body, *, peer=None):
        if type(body) is str:
            body = body.encode('ascii')
        (peer or self.owned).sendto(self.prefix + body, self.destination)

    def view(self, slot, serial, *, sector='sector_a', index=7354, actor='0xabcdef',
             code='WRN-302', peer=None):
        self.send(f'VIEW|{slot}|{serial}|{self.epoch}|{sector}|{index}|{actor}|{code}', peer=peer)

    def clear(self, slot, serial):
        self.send(f'VIEW|{slot}|{serial}|{self.epoch}|-|0|-|-')

    def poll(self):
        return self.source.poll(self.validate)

    def sample(self, sequence, *, velocity=None, sector='sector_a', index=7354):
        return {'version': 3, 'epoch': self.epoch, 'generation': self.generation,
                'index': index, 'sequence': sequence, 'sector_macro': sector, 'source_time': 1.0,
                'capture_time': sequence, 'x': 10.5, 'y': 11, 'z': -3, 'real_velocity': velocity}

    def remote(self):
        raw = self.owned.recv(MAX_OBSERVER_DATAGRAM + 1)
        self.assertTrue(raw.startswith(self.prefix))
        fields = raw[len(self.prefix):].decode('ascii').split('|')
        self.assertEqual((len(fields), fields[0]), (16, 'REMOTE'))
        return fields

    def seen(self, remote, *, actor='0xabcdef', code='WRN-302', peer=None):
        self.send('|'.join(('SEEN', *remote[1:8], actor, code, *remote[8:])), peer=peer)

    def test_opt_in_map_receives_launcher_stamp_and_transport_end(self):
        default_source = CompanyMotionSource()
        self.addCleanup(default_source.close)
        self.assertNotIn('private_map_marker', default_source.configure(self.epoch, 1961))
        self.assertNotIn('company_map_marker.lua', company_motion_ui(default_source))
        self.source.close()
        self.source = CompanyMotionSource(private_map_marker=True)
        self.addCleanup(self.source.close)
        config = self.source.configure(self.epoch, 1961)
        self.assertIs(config['private_map_marker'], True)
        self.assertIn('company_map_marker.lua', company_motion_ui(self.source))
        self.destination = ('127.0.0.1', config['port'])
        self.prefix = f'C|{config["lease"]}|{config["generation"]}|'.encode('ascii')
        self.observer = self.source.observe(self.validate)
        self.observer.bind_views(self.views.append)
        self.view('cockpit', 1)
        self.view('map', 5)
        self.poll()
        with patch('authority.company_motion_observer.time.monotonic', return_value=36.25), \
                patch('authority.company_motion_observer.time.perf_counter', return_value=36.25):
            self.observer.snapshot(self.sample(6))
            cockpit = self.remote()
            raw = self.owned.recv(MAX_OBSERVER_DATAGRAM).removeprefix(self.prefix).decode('ascii').split('|')
            self.assertEqual((len(raw), raw[:4]), (17, ['REMOTE', 'map', '5', self.epoch]))
            self.assertEqual(raw[14:], ['1', '6', '36.25'])
            self.seen(cockpit)
            self.seen(raw[:-1])
            self.poll()
            self.assertEqual(self.source.observer_stats()['slots']['map']['samples_confirmed'], 1)
            self.observer.transport_lost(7354, self.generation)
        self.assertEqual(self.owned.recv(MAX_OBSERVER_DATAGRAM), self.prefix +
                         f'END|map|5|{self.epoch}|7354|{self.generation}|sector_a'.encode('ascii'))

        # Lua renews the same selection at a new serial after END. The
        # launcher's view subscription stays selected and rejects stale SEEN.
        self.view('map', 6)
        self.seen(raw[:-1])
        self.poll()
        self.assertEqual(self.views, [[{'sector_macro': 'sector_a', 'indices': [7354]}]])
        self.assertEqual(self.source.observer_stats()['slots']['map']['samples_confirmed'], 1)
        replacement = 'c' * 32
        self.observer.snapshot(dict(self.sample(1), generation=replacement))
        self.assertEqual(self.remote()[1], 'cockpit')
        fresh = self.owned.recv(MAX_OBSERVER_DATAGRAM).removeprefix(self.prefix).decode('ascii').split('|')
        self.assertEqual(fresh[1:8], ['map', '6', self.epoch, '7354', replacement, '1', 'sector_a'])
        self.seen(fresh[:-1])
        self.poll()
        stats = self.source.observer_stats()['slots']['map']
        self.assertEqual(stats['samples_confirmed'], 2)
        self.assertEqual(stats['last_confirmed']['generation'], replacement)

    def test_server_npc_reading_follows_only_the_matching_acknowledged_pose(self):
        self.view('cockpit', 1)
        self.view('map', 1, code='OLD-001')
        self.poll()
        sample = self.sample(1)
        health = dict(shield=5724, shieldmax=5750, hull=6400, hullmax=6400)
        self.observer.snapshot(sample)
        self.observer.correlate_npc_health(sample, 'WRN-302', health)
        cockpit, map_view = self.remote(), self.remote()
        self.seen(cockpit, peer=self.foreign)
        self.seen(map_view, code='OLD-001')
        self.poll()
        slots = self.source.observer_stats()['slots']
        self.assertIsNone(slots['cockpit']['last_confirmed'])
        self.assertNotIn('server_npc_health', slots['map']['last_confirmed'])
        self.seen(cockpit)
        self.poll()
        self.assertEqual(self.source.observer_stats()['last_confirmed']['server_npc_health'], health)
        self.clear('map', 2)
        self.poll()
        self.observer.snapshot(self.sample(2))
        self.observer.correlate_npc_health(sample, 'WRN-302', health)
        self.seen(self.remote())
        self.poll()
        self.assertNotIn('server_npc_health', self.source.observer_stats()['last_confirmed'])

    def test_simultaneous_views_deduplicate_subscription_but_confirm_each_slot(self):
        self.view('cockpit', 1)
        self.view('map', 5)
        self.poll()
        self.assertEqual(self.views, [[{'sector_macro': 'sector_a', 'indices': [7354]}]])
        stopped = {'x': -0.0, 'y': 0, 'z': 0}
        for sequence, rate in ((1, None), (2, stopped)):
            self.observer.snapshot(self.sample(sequence, velocity=rate))
            self.seen(self.remote())
            self.seen(self.remote())
            self.poll()
            self.assertTrue(all(slot['last_nonzero_velocity_confirmed'] is None
                                for slot in self.source.observer_stats()['slots'].values()))

        velocity = {'x': -2, 'y': 0, 'z': 4}
        self.observer.snapshot(self.sample(3, velocity=velocity))
        cockpit, map_view = self.remote(), self.remote()
        self.assertEqual(cockpit[1:4], ['cockpit', '1', self.epoch])
        self.assertEqual(map_view[1:4], ['map', '5', self.epoch])
        self.assertEqual(map_view[8:], ['10.5', '11', '-3', '-2', '0', '4', '1', '3'])
        self.seen(cockpit, peer=self.foreign)
        self.seen(map_view, actor='0x9999')
        self.seen([*map_view[:13], '999', *map_view[14:]])  # changed rate
        self.seen([*map_view[:-2], '999', map_view[-1]])  # changed game clock
        self.seen([*map_view[:-1], '999'])  # changed capture clock
        self.seen(map_view[:-2])  # previous, shorter packet format
        self.poll()
        stats = self.source.observer_stats()
        self.assertEqual(stats['samples_confirmed'], 4)
        self.assertTrue(all(slot['last_nonzero_velocity_confirmed'] is None for slot in stats['slots'].values()))
        self.seen(cockpit)
        self.seen(map_view)
        self.seen(cockpit)
        self.poll()
        stats = self.source.observer_stats()
        self.assertEqual(stats['samples_confirmed'], 6)
        self.assertEqual(stats['velocity_samples_confirmed'], 4)
        self.assertEqual(stats['last_confirmed']['slot'], 'map')
        self.assertEqual(stats['last_confirmed']['real_velocity'], velocity)
        self.assertEqual({name: slot['samples_confirmed'] for name, slot in stats['slots'].items()},
                         {'cockpit': 3, 'map': 3})
        self.assertNotIn(self.prefix.decode().split('|')[1], str(stats))
        self.assertNotIn(self.source.local_generation, str(stats))

        moving = {name: slot['last_confirmed'] for name, slot in stats['slots'].items()}
        self.observer.snapshot(self.sample(4, velocity=stopped))
        self.seen(self.remote())
        self.seen(self.remote())
        self.observer.snapshot(self.sample(5))
        self.seen(self.remote())
        self.seen(self.remote())
        self.seen(cockpit)  # Valid once, but too late to modify the current evidence.
        self.poll()
        stats = self.source.observer_stats()
        self.assertEqual((stats['samples_confirmed'], stats['velocity_samples_confirmed']), (10, 6))
        self.assertEqual(stats['last_confirmed']['sequence'], 5)
        for name, slot in stats['slots'].items():
            self.assertIsNone(slot['last_confirmed']['real_velocity'])
            self.assertEqual(slot['last_nonzero_velocity_confirmed'], moving[name])

    def test_heartbeat_expiry_old_serial_and_end_drop_pending_receipts(self):
        with patch('authority.company_motion_observer.time.monotonic') as clock:
            clock.return_value = 0
            self.view('map', 4)
            self.view('cockpit', 2, sector='sector_b', index=1970)
            self.poll()
            self.assertEqual(self.views[-1], [{'sector_macro': 'sector_a', 'indices': [7354]},
                                               {'sector_macro': 'sector_b', 'indices': [1970]}])
            clock.return_value = 2
            self.view('cockpit', 2, sector='sector_b', index=1970)
            self.view('map', 3, sector='sector_b', index=1970)
            self.view('map', 4, sector='sector_b', index=1970)
            self.poll()
            self.observer.snapshot(self.sample(1))
            delayed = self.remote()
            self.assertEqual(delayed[11:14], ['-', '-', '-'])
            clock.return_value = 3
            self.seen(delayed)
            self.poll()
            self.assertEqual(self.views[-1], [{'sector_macro': 'sector_b', 'indices': [1970]}])
            self.assertEqual(self.source.observer_stats()['samples_confirmed'], 0)
            self.observer.snapshot(self.sample(2, sector='sector_b', index=1970))
            active = self.remote()
            self.observer.end(1970, self.generation)
            self.seen(active)
            self.poll()
            self.assertEqual(self.source.observer_stats()['samples_confirmed'], 0)
            self.observer.snapshot(self.sample(3, sector='sector_b', index=1970))
            active = self.remote()
            self.clear('cockpit', 3)
            self.seen(active)
            self.poll()
            self.assertEqual(self.views[-1], [])
            self.assertEqual(self.source.observer_stats()['samples_confirmed'], 0)

    def test_maximum_formatted_observer_roundtrip_fits_its_datagram_limit(self):
        sector, index = 's' * 128, 200000
        actor = str(2**64 - 1)
        self.view('cockpit', MAX_COUNTER, sector=sector, index=index, actor=actor)
        self.poll()
        point = -1.2345678901234567e-300
        sample = self.sample(MAX_COUNTER, velocity=dict.fromkeys('xyz', point), sector=sector, index=index)
        sample.update(x=point, y=point, z=point, source_time=-point, capture_time=-point)
        self.observer.snapshot(sample)
        remote = self.remote()
        receipt_fields = ('SEEN', *remote[1:8], actor, 'WRN-302', *remote[8:])
        self.assertEqual(len(self.prefix) + len('|'.join(remote)), 516)
        self.assertEqual(len(self.prefix) + len('|'.join(receipt_fields)), 543)
        self.assertLessEqual(543, MAX_OBSERVER_DATAGRAM)
        self.seen(remote, actor=actor)
        self.poll()
        last = self.source.observer_stats()['last_confirmed']
        self.assertEqual(last['source_time'], sample['source_time'])
        self.assertEqual(last['capture_time'], sample['capture_time'])

    def test_bad_optional_datagrams_and_peer_loss_keep_cockpit_path_available(self):
        self.view('map', 1, peer=self.foreign)
        self.view('map', 1, index=1961)
        self.view('map', 9007199254740992)
        self.view('map', 1, actor='18446744073709551616')
        self.send(b'VIEW|map|1|' + b'x' * 600)
        self.send(b'VIEW|map|1|\xff')
        self.send('VIEW2|unknown observer version')
        self.send(f'SAMPLE3|{self.epoch}|1961|1|sector_a|20|1|1|2|3|-|-|-|')
        self.assertEqual(self.poll()['sequence'], 1)
        self.assertEqual(self.views, [])
        self.view('map', 1)
        self.poll()
        self.observer.set_pilot_roster((7354,))
        self.validator_live = False
        self.observer.snapshot(self.sample(1))
        with self.assertRaises(socket.timeout):
            self.remote()
        self.validator_live = True
        self.send(f'SAMPLE3|{self.epoch}|1961|2|sector_a|20|2|2|2|3|10|0|0|')
        self.assertEqual(self.poll()['sequence'], 2)


if __name__ == '__main__':
    unittest.main()
