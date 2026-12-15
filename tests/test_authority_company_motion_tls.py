"""One pinned TLS port, real motion and control sockets, synthetic cockpits."""
import asyncio
import hashlib
import json
import socket
from pathlib import Path
from types import SimpleNamespace
import ssl
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from authority.checkpoints import CheckpointStore
from authority.company_motion_client import CompanyMotionClient
from authority.company_motion_observer import CompanyMotionObserver, MAX_OBSERVER_DATAGRAM
from authority.company_motion_reconnect import ReconnectingCompanyMotionClient
from authority.company_motion_service import CompanyMotionService
from authority.company_motion_source import CompanyMotionSource
from authority.company_ships import CompanyShip, CompanyShipCatalogue
from authority.experimental_local_host import ExperimentalLocalHost
from authority.experimental_remote_load_client import ExperimentalRemoteLoadClient, SessionFull
from authority.experimental_tcp_control import ExperimentalTCPControl, offer_request
from authority.experimental_tls_tunnel import create_server_context, start_client, start_server
from authority.menu_motion import attach_menu_motion
from authority.save_transfer import SaveOffer, SaveOffers, receive
from authority.trusted_load_messages import decode_bound_offer, encode_load_claim
from authority.trusted_marker_load_session import TrustedMarkerLoadSession
from authority.world import WorldCoordinator
from authority_recovered_tls_gateway import COMPANY_RELIABLE_CONNECTIONS
from lockstep.launcher.joinfiles import FileService
from test_authority_tls_tunnel_integration import TEST_CERTIFICATE, TEST_PRIVATE_KEY, listening_socket
from test_authority_trusted_marker_load_session import FakeEngine, FakeService, claim_for

REGISTRY_EPOCH = 'b' * 32
SESSION_EPOCH = 'a' * 32
KEY = b'm' * 32
VELOCITY = {'x': 16.0, 'y': 3.0, 'z': -2.0}


class SelectedCockpit:
    def __init__(self, index):
        self.registry = REGISTRY_EPOCH, index
        self.local_generation = f'{100 + index:032x}'
        self.sample = None

    def stage(self, sequence, sector, x):
        self.sample = {
            'version': 3, 'epoch': self.registry[0], 'index': self.registry[1],
            'generation': self.local_generation, 'sequence': sequence,
            'sector_macro': sector, 'source_time': sequence / 2, 'capture_time': float(sequence),
            'x': x, 'y': 5.0, 'z': 7.0, 'real_velocity': VELOCITY,
        }

    def poll(self, validate_peer):
        if self.sample is None or not validate_peer(('127.0.0.1', 21000 + self.registry[1])):
            return None
        sample, self.sample = self.sample, None
        return sample


class CompanyMotionTLSHarness(unittest.IsolatedAsyncioTestCase):
    snapshot_credit_trial = False
    coalesced_return_trial = False

    async def asyncSetUp(self):
        self.service = CompanyMotionService(snapshot_credit_trial=self.snapshot_credit_trial,
                                           coalesced_return_trial=self.coalesced_return_trial)
        self.addCleanup(self.service.close)
        self.clients = []
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        certificate, key = (Path(temp.name) / name for name in ('cert.pem', 'key.pem'))
        certificate.write_text(TEST_CERTIFICATE, encoding='ascii')
        key.write_text(TEST_PRIVATE_KEY, encoding='ascii')
        self.certificate, self.key = certificate, key
        self.fingerprint = hashlib.sha256(ssl.PEM_cert_to_DER_cert(TEST_CERTIFICATE)).hexdigest()

    async def start_gateway(self, control_port, max_connections=1, max_motion_connections=3, *, file_port=None):
        if file_port is None:
            file_port = self.listener().getsockname()[1]
        public = self.listener()
        self.public_port = public.getsockname()[1]
        gateway = await start_server(listener=public, ssl_context=create_server_context(self.certificate, self.key),
            shared_key=KEY, control_port=control_port,
            file_port=file_port, motion_port=self.service.port,
            max_connections=max_connections, max_motion_connections=max_motion_connections, idle_timeout=15)
        self.addAsyncCleanup(gateway.close)

    @staticmethod
    async def echo_control(reader, writer):
        try:
            while request := await reader.readline():
                writer.write(b'control:' + request)
                await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    def listener(self):
        listener = listening_socket()
        self.addCleanup(listener.close)
        return listener

    async def link(self, *, key=KEY, fingerprint=None):
        control, _, motion = await self.link_ports(key=key, fingerprint=fingerprint)
        return control, motion

    async def link_ports(self, *, key=KEY, fingerprint=None, max_connections=1):
        control, files, motion = (self.listener() for _ in range(3))
        tunnel = await start_client(control_listener=control, file_listener=files, motion_listener=motion,
            server_host='127.0.0.1', server_port=self.public_port,
            server_fingerprint=fingerprint or self.fingerprint, shared_key=key,
            max_connections=max_connections, idle_timeout=15)
        self.addAsyncCleanup(tunnel.close)
        return tuple(listener.getsockname()[1] for listener in (control, files, motion))

    def grant(self, handle, index, sector):
        return self.service.admit(handle, f'{handle:032x}', index, sector, SESSION_EPOCH, REGISTRY_EPOCH)

    def attach(self, port, grant, *, observed_npc=None, health_sink=None):
        source = SelectedCockpit(grant['index'])
        source.observed_npc = observed_npc
        source.npc_health_sink = health_sink
        snapshots, ends = [], []
        client = CompanyMotionClient(port, grant, source,
            lambda address: address == ('127.0.0.1', 21000 + grant['index']),
            on_snapshot=snapshots.append, on_end=lambda index, generation: ends.append((index, generation)))
        self.addCleanup(client.close)
        return client, source, snapshots, ends

    async def drive(self, until):
        async with asyncio.timeout(4):
            while not until():
                self.service.poll()
                for client in self.clients:
                    client.poll()
                await asyncio.sleep(.003)

    async def control_roundtrip(self, port, request):
        async with asyncio.timeout(4):
            reader, writer = await asyncio.open_connection('127.0.0.1', port)
            try:
                writer.write(request + b'\n')
                await writer.drain()
                self.assertEqual(await reader.readline(), b'control:' + request + b'\n')
            finally:
                writer.close()
                await writer.wait_closed()

class CoalescedReturnTLSTests(CompanyMotionTLSHarness):
    coalesced_return_trial = True

    async def test_return_in_one_local_drain(self):
        await self.exercise_return(single_drain=True)

    async def test_return_while_a_source_receipt_is_in_flight(self):
        await self.exercise_return(single_drain=False)

    async def test_menu_pilot_reports_a_return_after_reconnecting_the_motion_link(self):
        await self.exercise_return(single_drain=True, reconnect=True)

    async def test_return_when_the_other_sector_and_first_return_udp_packets_are_lost(self):
        await self.exercise_return(single_drain=True, local_loss=True)

    async def test_lost_sector_packets_while_a_previous_receipt_is_in_flight(self):
        await self.exercise_return(single_drain=False, local_loss=True)

    async def exercise_return(self, *, single_drain, reconnect=False, local_loss=False):
        await self.start_gateway(self.listener().getsockname()[1])
        self.service.set_running(True)
        _, publisher_port = await self.link()
        _, observer_port = await self.link()
        local = CompanyMotionSource(cockpit_radar_playback=reconnect, sector_visit_trial=local_loss)
        self.addCleanup(local.close)
        destination = ('127.0.0.1', local.configure(REGISTRY_EPOCH, 2, operational_bits='11')['port'])
        game = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(game.close)
        game.bind(('127.0.0.1', 0))
        grant = self.grant(2, 2, 'sector_a')
        def owns_publisher(address):
            return address == game.getsockname()

        if reconnect:
            owner = SimpleNamespace(motion_port=publisher_port, ship_motion_credential=grant)
            publisher = attach_menu_motion(owner, local, world_epoch=SESSION_EPOCH, ship_index=2,
                                           validate_peer=owns_publisher, route_reset_trial=True,
                                           coalesced_return_trial=True)
        else:
            publisher = CompanyMotionClient(publisher_port, grant, local, owns_publisher, coalesced_return_trial=True)
        self.addCleanup(publisher.close)
        if reconnect:
            self.clients = [publisher]
            await self.drive(lambda: publisher._client is not None and publisher._client._running)
            first_link = publisher._client
            peer, = self.service._peers.values()
            self.assertTrue(peer.coalesced_return)
            self.service._drop(peer)
            await self.drive(lambda: publisher._client is None)
            await self.drive(lambda: publisher._client is not None and publisher._client._running)
            self.assertIsNot(first_link, publisher._client)
            replacement, = self.service._peers.values()
            self.assertTrue(replacement.coalesced_return)
        packets = []
        cockpit = CompanyMotionSource(cockpit_radar_playback=True)
        self.addCleanup(cockpit.close)
        cockpit.configure(REGISTRY_EPOCH, 1, operational_bits='11')
        owner = SimpleNamespace(motion_port=observer_port, ship_motion_credential=self.grant(1, 1, 'sector_a'))
        viewer = attach_menu_motion(owner, cockpit, world_epoch=SESSION_EPOCH, ship_index=1,
                                    validate_peer=lambda _: True, route_reset_trial=True)
        self.addCleanup(viewer.close)
        self.clients = [publisher, viewer]
        observer = cockpit._observer
        observer._send = lambda msg: packets.append(msg.split('|')) or True

        def watch(serial):
            observer.receive(['VIEW', 'cockpit', str(serial), REGISTRY_EPOCH, 'sector_a', '2', '0x20', 'TST-002'])

        watch(1)
        link = publisher._client if reconnect else publisher
        await self.drive(lambda: link._running and viewer._client is not None and viewer._client._running)

        def send(sequence, sector='sector_a'):
            packet = f'SAMPLE4|{REGISTRY_EPOCH}|2|{sequence}|{sector}|{sequence}|{time.monotonic()}'
            suffix = ''
            if local_loss:
                # Only A1, A2 and A5+ reach Python. Lua measured B3 and A4.
                suffix = '1|' if sequence < 3 else '4|'
            game.sendto(local._prefix() + f'{packet}|{sequence}|0|0|1|0|0|0|0|0|{suffix}'.encode(), destination)

        send(1)
        await self.drive(lambda: observer.resume_routes() and publisher.stats()['samples_acknowledged'] == 1)
        original, = self.service.take_application_batch()
        if not single_drain:
            send(2)
            publisher.poll()
            self.assertIsNotNone(publisher._awaiting_sample)
        if not local_loss:
            send(3, 'sector_b')
            if not single_drain:
                # Do not let the provider acknowledge sample 2 yet.
                publisher.poll()
                self.assertEqual(publisher._latest['sector_macro'], 'sector_b')
            send(4)
        send(5)
        publisher.poll()
        await self.drive(lambda: any(p[0] == 'RESET_VIEW' for p in packets))
        await self.drive(lambda: publisher.stats()['last_acknowledged_sample']['sequence'] == 5)
        self.assertIsNone(publisher.stats()['last_acknowledged_sample']['real_velocity'])
        self.assertFalse(self.service.is_application_current(original))
        self.assertFalse(observer.resume_routes())
        self.assertEqual(self.service.accepted_samples, 2 if single_drain else 3)
        current = self.service._grants[2]
        self.assertEqual((current.sector_revision, current.visit_start_sequence), (2, 4))
        self.assertEqual(current.last_sample['sector_macro'], 'sector_a')
        self.assertFalse(any('sector_b' in p or p[0] == 'END' for p in packets))
        watch(3)
        send(6)
        await self.drive(lambda: any(p[0] == 'REMOTE4' and p[6] == '6' for p in packets))
        self.assertIsNotNone(current.last_sample['real_velocity'])
        poses = [p for p in packets if p[0] == 'REMOTE4']
        self.assertTrue(all(int(p[6]) < 4 or p[2] == '3' for p in poses))
        self.assertEqual({p[5] for p in poses}, {grant['generation']})
        self.assertEqual(sum(p[0] == 'RESET_VIEW' for p in packets), 1)
        self.assertEqual(current.sector_revision, 2)


class SnapshotCreditTLSTests(CompanyMotionTLSHarness):
    snapshot_credit_trial = True

    async def test_three_in_flight_ships_preserve_cockpit_when_map_closes(self):
        await self.start_gateway(self.listener().getsockname()[1], max_motion_connections=4)
        self.service.set_running(True)
        sources = {}
        for index, sector in ((1, 'sector_a'), (2, 'sector_a'), (3, 'sector_b')):
            _, port = await self.link()
            client, sources[index], _, _ = self.attach(port, self.grant(index, index, sector))
            self.clients.append(client)
        _, port = await self.link()
        seen = []
        viewer = ReconnectingCompanyMotionClient(
            port, self.grant(4, 4, 'sector_a'), SelectedCockpit(4), lambda _: True,
            on_snapshot=seen.append, on_end=lambda *_: None, snapshot_credit_trial=True)
        self.addCleanup(viewer.close)
        self.clients.append(viewer)
        cockpit = dict(sector_macro='sector_a', indices=[1, 2])
        map_view = dict(sector_macro='sector_b', indices=[3])
        viewer.set_views([cockpit, map_view])

        def observer_peer():
            return next((peer for peer in self.service._peers.values() if peer.grant and peer.grant.index == 4), None)

        await self.drive(lambda: observer_peer() and len(observer_peer().views) == 2)
        self.assertEqual(viewer.stats()['last_bound_snapshot_credit'], 3)
        self.clients.remove(viewer)  # Hold its reads while all three snapshots enter the TLS tunnel.
        for index, source in sources.items():
            source.stage(1, 'sector_b' if index == 3 else 'sector_a', index * 100)
        await self.drive(lambda: len(observer_peer().awaiting_ack) == 3)
        viewer.set_views([cockpit])
        self.clients.append(viewer)
        await self.drive(lambda: not observer_peer().awaiting_ack and len(observer_peer().views) == 1)
        self.assertEqual({(sample['index'], sample['sequence']) for sample in seen}, {(1, 1), (2, 1)})
        for index, source in sources.items():
            source.stage(2, 'sector_b' if index == 3 else 'sector_a', index * 100 + 10)
        await self.drive(lambda: len(seen) == 4)
        self.assertEqual({(sample['index'], sample['sequence']) for sample in seen[2:]}, {(1, 2), (2, 2)})
        self.assertIsNone(viewer.failure)
        self.service.revoke(4)
        closed = self.service.participant_traffic()['recently_closed'][-1]
        self.assertEqual((closed['ship_index'], closed['peak_snapshots_awaiting_receipt']), (4, 3))


class NpcHealthTLSTests(CompanyMotionTLSHarness):
    async def test_refresh_requires_capture_after_the_server_accepts_the_new_view(self):
        await self.start_gateway(self.listener().getsockname()[1])
        self.service.set_running(True)
        _, port = await self.link()
        sector = 'sector_a'
        npc = self.service.register_npc_source(REGISTRY_EPOCH, 40, 'NPC-040', reservation_guard=lambda: True)
        source = SelectedCockpit(1)
        source.observed_npc = (40, 'NPC-040')
        source.sync_npc_shield = True
        received, readings, withdrawals = [], [], []
        source.npc_health_sink = lambda sample, hp: readings.append((sample['sequence'], hp['shield']))
        client = ReconnectingCompanyMotionClient(
            port, self.grant(1, 1, sector), source, lambda _: False,
            on_snapshot=received.append, on_end=lambda *_: None,
            on_window_change=lambda: withdrawals.append('cleared'))
        self.addCleanup(client.close)
        self.clients = [client]
        self.assertFalse(client.request_fresh_npc_health())
        client.set_view(sector, [40])
        await self.drive(lambda: any(peer.view_id for peer in self.service._peers.values()))
        peer, = self.service._peers.values()

        def publish(sequence, capture, shield):
            sample = dict(version=3, epoch=npc.epoch, index=npc.index, generation=npc.generation,
                          sequence=sequence, sector_macro=sector, source_time=sequence / 2,
                          capture_time=capture, x=0., y=0., z=0., real_velocity=None)
            health = dict(shield=shield, shieldmax=5750, hull=6400, hullmax=6400)
            self.assertTrue(self.service.publish_npc_sample(npc, sample, health=health))

        publish(1, time.monotonic(), 5750)
        await self.drive(lambda: len(readings) == 1)
        queued_capture = time.monotonic()
        self.assertTrue(client.request_fresh_npc_health())
        self.assertEqual(withdrawals, ['cleared'])
        await self.drive(lambda: peer.view_id == 2)
        self.assertGreater(peer.npc_view_started_at, queued_capture)
        # Both poses can still move the ship. Neither one can restore its old shield.
        publish(2, queued_capture, 5750)
        await self.drive(lambda: len(received) == 2)
        publish(3, peer.npc_view_started_at, 5750)
        await self.drive(lambda: len(received) == 3)
        self.assertEqual(readings, [(1, 5750)])
        publish(4, time.monotonic(), 5724)
        await self.drive(lambda: len(readings) == 2)
        self.assertEqual(readings[-1], (4, 5724))

    async def test_server_reading_is_correlated_after_the_local_pose_receipt(self):
        await self.start_gateway(self.listener().getsockname()[1])
        self.service.set_running(True)
        _, port = await self.link()
        grant = self.grant(1, 1073, 'sector_a')
        source = CompanyMotionSource(observed_npc=(943, 'MFQ-419'), observe_npc_health=True)
        self.addCleanup(source.close)
        config = source.configure(REGISTRY_EPOCH, grant['index'], operational_bits='1' * 1073)
        overlay = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(overlay.close)
        overlay.bind(('127.0.0.1', 0))
        overlay.setblocking(False)
        destination = ('127.0.0.1', config['port'])
        prefix = f'C|{config["lease"]}|{config["generation"]}|'.encode('ascii')
        client = ReconnectingCompanyMotionClient.observing(
            port, grant, source, lambda address: address == overlay.getsockname())
        self.clients = [client]
        self.addCleanup(client.close)
        overlay.sendto(prefix + f'VIEW|cockpit|1|{REGISTRY_EPOCH}|sector_a|943|0x301|MFQ-419'.encode(), destination)
        await self.drive(lambda: any(peer.view_id for peer in self.service._peers.values()))
        npc = self.service.register_npc_source(REGISTRY_EPOCH, 943, 'MFQ-419', reservation_guard=lambda: True)
        sample = dict(version=3, epoch=npc.epoch, index=npc.index, generation=npc.generation,
                      sequence=1, sector_macro='sector_a', source_time=1., capture_time=time.monotonic(),
                      x=5., y=6., z=7., real_velocity=None)
        health = dict(shield=5698, shieldmax=5750, hull=6400, hullmax=6400)
        self.assertTrue(self.service.publish_npc_sample(npc, sample, health=health))
        await self.drive(lambda: source.observer_stats()['npc_health_samples'] == 1)
        self.assertEqual(source.observer_stats()['samples_confirmed'], 0)
        packet, sender = overlay.recvfrom(MAX_OBSERVER_DATAGRAM + 1)
        self.assertEqual(sender, destination)
        self.assertTrue(packet.startswith(prefix))
        row = packet[len(prefix):].decode('ascii').split('|')
        self.assertEqual((row[0], row[5], len(row)), ('REMOTE', npc.generation, 16))
        seen = '|'.join(('SEENHP', *row[1:8], '0x301', 'MFQ-419', *row[8:16]))
        for invalid in ('nan', '5751', '-1', '1e500'):
            overlay.sendto(prefix + f'{seen}|{invalid}|5750|6400|6400'.encode(), destination)
        overlay.sendto(prefix + f'{seen}|5750|5750|6400|6400'.encode(), destination)
        await self.drive(lambda: source.observer_stats()['samples_confirmed'] == 1)
        report = source.observer_stats()['last_confirmed']
        self.assertEqual((report['sequence'], report['code'], report['server_npc_health']), (1, 'MFQ-419', health))
        self.assertEqual(report['local_npc_health'], dict(health, shield=5750))
        self.assertEqual(source.observer_stats()['npc_comparisons'], 1)
        self.assertEqual(source.observer_stats()['largest_npc_shield_gap']['difference'], 52)

    async def test_two_pilots_read_only_the_selected_visible_npcs_current_health(self):
        await self.start_gateway(self.listener().getsockname()[1], max_motion_connections=4)
        self.service.set_running(True)
        sector = 'sector_a'
        npc = self.service.register_npc_source(REGISTRY_EPOCH, 40, 'NPC-040', reservation_guard=lambda: True)
        readings = [[], [], []]
        snapshots = []
        for index, code in enumerate(('NPC-040', 'NPC-040', 'NPC-999', None), start=1):
            _, port = await self.link()
            options = {}
            if code:
                options = dict(observed_npc=(40, code),
                               health_sink=lambda sample, hp, log=readings[index - 1]: log.append((sample, hp)))
            client, _, seen, _ = self.attach(port, self.grant(index, index, sector), **options)
            self.clients.append(client)
            snapshots.append(seen)
        await self.drive(lambda: all(client._running for client in self.clients))
        for client in self.clients:
            client.set_view(sector, [40])

        def publish(sequence, shield):
            sample = dict(version=3, epoch=npc.epoch, index=npc.index, generation=npc.generation,
                          sequence=sequence, sector_macro=sector, source_time=sequence / 2,
                          capture_time=time.monotonic(), x=0., y=0., z=0., real_velocity=None)
            health = None if shield is None else dict(shield=shield, shieldmax=5750, hull=6400, hullmax=6400)
            self.assertTrue(self.service.publish_npc_sample(npc, sample, health=health))
            return sample, health

        first = publish(1, 5750)
        await self.drive(lambda: all(seen for seen in snapshots))
        self.assertEqual(readings, [[first], [first], []])
        publish(2, 5724)
        both_hits = publish(3, 5698)
        await self.drive(lambda: all(len(seen) == 2 for seen in snapshots))
        self.assertEqual(readings, [[first, both_hits], [first, both_hits], []])
        publish(4, None)
        await self.drive(lambda: all(len(seen) == 3 for seen in snapshots))
        self.assertEqual(readings, [[first, both_hits], [first, both_hits], []])
        self.clients[1].set_view('sector_b', [40])
        await self.drive(lambda: 40 not in self.clients[1]._visible)
        recharged = publish(5, 5750)
        await self.drive(lambda: len(snapshots[-1]) == 4)
        self.assertEqual(readings, [[first, both_hits, recharged], [first, both_hits], []])
        self.assertEqual(self.service.freeze_application(), ())


class CompanyMotionTLSTests(CompanyMotionTLSHarness):
    async def test_legacy_provider_retries_without_return_evidence_but_keeps_route_reset(self):
        self.service.set_running(True)
        _, port = await self.link()
        source = CompanyMotionSource(cockpit_radar_playback=True)
        self.addCleanup(source.close)
        source.configure(REGISTRY_EPOCH, 1, operational_bits='11')
        owner = SimpleNamespace(motion_port=port, ship_motion_credential=self.grant(1, 1, 'sector_a'))
        for invalid in (dict(route_reset_trial=False, coalesced_return_trial=True),
                        dict(route_reset_trial=True, coalesced_return_trial=1)):
            with self.assertRaises(ValueError):
                attach_menu_motion(owner, source, world_epoch=SESSION_EPOCH, ship_index=1,
                                   validate_peer=lambda _: True, **invalid)
        client = attach_menu_motion(owner, source, world_epoch=SESSION_EPOCH, ship_index=1,
                                    validate_peer=lambda _: True, route_reset_trial=True, coalesced_return_trial=True)
        self.addCleanup(client.close)
        self.clients = [client]
        await self.drive(lambda: client._client is not None and client._client._running)
        peer, = self.service._peers.values()
        self.assertFalse(peer.coalesced_return)
        self.assertTrue(peer.route_reset)
        self.assertIsNone(client.failure)

    async def test_server_npcs_in_two_sectors_follow_independent_pilot_views(self):
        self.service.set_running(True)
        sector_a, sector_b = 'cluster_06_sector002_macro', 'cluster_14_sector001_macro'
        _, port_a = await self.link()
        _, port_b = await self.link()
        pilot_a, _, seen_a, ended_a = self.attach(port_a, self.grant(1, 1, sector_a))
        pilot_b, _, seen_b, ended_b = self.attach(port_b, self.grant(2, 2, sector_b))
        self.clients = [pilot_a, pilot_b]
        await self.drive(lambda: pilot_a._running and pilot_b._running)

        def publish(binding, sector, sequence):
            sample = dict(version=3, epoch=binding.epoch, index=binding.index, generation=binding.generation,
                          sequence=sequence, sector_macro=sector, source_time=sequence / 2,
                          capture_time=time.monotonic(), x=sequence * 4.0, y=0., z=0., real_velocity=VELOCITY)
            self.assertTrue(self.service.publish_npc_sample(binding, sample))
            return sample

        npc_a = self.service.register_npc_source(REGISTRY_EPOCH, 3, 'NPC-003', reservation_guard=lambda: True)
        npc_b = self.service.register_npc_source(REGISTRY_EPOCH, 4, 'NPC-004', reservation_guard=lambda: True)
        first_a = publish(npc_a, sector_a, 1)
        first_b = publish(npc_b, sector_b, 1)
        pilot_a.set_view(sector_a, [3, 4])
        pilot_b.set_view(sector_b, [3, 4])
        await self.drive(lambda: seen_a and seen_b)
        self.assertEqual(seen_a, [first_a])
        self.assertEqual(seen_b, [first_b])

        pilot_a.set_views([dict(sector_macro=sector_a, indices=[3]), dict(sector_macro=sector_b, indices=[4])])
        await self.drive(lambda: len(seen_a) == 2)
        self.assertEqual(seen_a[-1], first_b)
        self.assertTrue(self.service.withdraw_npc_source(npc_a))
        second_b = publish(npc_b, sector_b, 2)
        await self.drive(lambda: ended_a and len(seen_a) == 3 and len(seen_b) == 2)
        self.assertEqual(ended_a, [(npc_a.index, npc_a.generation)])
        self.assertEqual(ended_b, [])
        self.assertEqual(seen_a[-1], second_b)
        self.assertEqual(seen_b[-1], second_b)
        self.assertFalse(self.service.publish_npc_sample(npc_a, first_a))
        self.assertEqual(self.service.freeze_application(), ())

    async def test_verified_npc_uses_existing_visible_snapshots_without_pilot_authority(self):
        self.service.set_running(True)
        _, port = await self.link()
        pilot = self.grant(1, 1, 'sector_a')
        client, _, snapshots, ended = self.attach(port, pilot)
        self.clients.append(client)
        await self.drive(lambda: client._running)
        guard = Mock(return_value=True)
        npc = self.service.register_npc_source(REGISTRY_EPOCH, 3, 'NPC-003', reservation_guard=guard)

        def publish(sequence, sector='sector_a', velocity=VELOCITY):
            sample = dict(version=3, epoch=npc.epoch, index=npc.index, generation=npc.generation,
                          sequence=sequence, sector_macro=sector, source_time=sequence / 2,
                          capture_time=time.monotonic(), x=-141.3, y=3.1, z=41.7, real_velocity=velocity)
            self.assertTrue(self.service.publish_npc_sample(npc, sample))
            return sample

        publish(1)
        latest = publish(2)
        client.set_view('sector_a', [3])
        await self.drive(lambda: len(snapshots) == 1)
        self.assertEqual(snapshots, [latest])
        self.assertEqual(self.service.take_application_batch(), ())
        traffic = self.service.participant_traffic()['active']
        self.assertEqual([(row['ship_index'], row['samples_accepted']) for row in traffic], [(1, 0)])
        self.assertEqual(len(self.service._tickets), 1)

        client.set_views([])
        await self.drive(lambda: not next(iter(self.service._peers.values())).views)
        self.assertEqual(ended, [(npc.index, npc.generation)])
        publish(3, sector='sector_b', velocity=None)
        latest = publish(4, sector='sector_b')
        client.set_view('sector_a', [3])
        await self.drive(lambda: bool(next(iter(self.service._peers.values())).views))
        self.assertEqual(len(snapshots), 1)
        client.set_view('sector_b', [3])
        await self.drive(lambda: len(snapshots) == 2)
        self.assertEqual(snapshots[-1], latest)
        guard.return_value = False
        await self.drive(lambda: len(ended) == 2)
        self.assertFalse(self.service.publish_npc_sample(npc, latest))
        self.assertEqual(self.service.freeze_application(), ())

    async def asyncSetUp(self):
        await super().asyncSetUp()
        control = await asyncio.start_server(self.echo_control, '127.0.0.1', 0)
        self.addAsyncCleanup(control.wait_closed)
        self.addCleanup(control.close)
        await self.start_gateway(control.sockets[0].getsockname()[1])

    async def test_owned_observer_confirmations_cross_real_motion_tunnel(self):
        _, viewer_port = await self.link()
        _, publisher_port = await self.link()
        viewer_grant = self.grant(1, 1970, 'sector_a')
        publisher_grant = self.grant(2, 7354, 'sector_a')
        publisher, cockpit, _, _ = self.attach(publisher_port, publisher_grant)
        viewer_source = CompanyMotionSource(playback_index=7354, cockpit_radar_playback=True)
        self.addCleanup(viewer_source.close)
        config = viewer_source.configure(REGISTRY_EPOCH, viewer_grant['index'], operational_bits='1' * 7354)
        overlay = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(overlay.close)
        overlay.bind(('127.0.0.1', 0))
        overlay.setblocking(False)
        destination = ('127.0.0.1', config['port'])
        prefix = f'C|{config["lease"]}|{config["generation"]}|'.encode('ascii')
        actor, code = '0x20000000000001', 'WRN-302'
        viewer = ReconnectingCompanyMotionClient.observing(
            viewer_port, viewer_grant, viewer_source, lambda address: address == overlay.getsockname(),
        )
        self.addCleanup(viewer.close)
        self.clients = [viewer, publisher]

        def send(message):
            overlay.sendto(prefix + message.encode('ascii'), destination)

        def viewer_peer():
            return next((peer for peer in self.service._peers.values()
                         if peer.grant is not None and peer.grant.handle == 1), None)

        remote = []

        def collect(count):
            while len(remote) < count:
                try:
                    raw, source = overlay.recvfrom(MAX_OBSERVER_DATAGRAM + 1)
                except BlockingIOError:
                    return False
                self.assertEqual(source, destination)
                self.assertTrue(raw.startswith(prefix))
                remote.append(raw[len(prefix):].decode('ascii').split('|'))
            return True

        def seen(row):
            send('|'.join(('SEEN', *row[1:8], actor, code, *row[8:16])))

        send(f'VIEW|cockpit|1|{REGISTRY_EPOCH}|sector_a|7354|{actor}|{code}')
        send(f'VIEW|map|1|{REGISTRY_EPOCH}|sector_a|7354|{actor}|{code}')
        self.service.set_running(True)
        await self.drive(lambda: publisher._running and viewer_peer() is not None and
                         viewer_peer().view_id == 1)
        self.assertEqual(viewer_peer().trial_index, 7354)
        cockpit.stage(1, 'sector_a', 10)
        await self.drive(lambda: collect(2))
        self.assertEqual({row[1] for row in remote}, {'cockpit', 'map'})
        for row in remote:
            self.assertEqual(row[5], publisher_grant['generation'])
            self.assertEqual(row[11:16], ['-', '-', '-', '0.5', '1'])
            if row[1] == 'cockpit':
                self.assertEqual(len(row), 17)
                now = time.perf_counter() if sys.platform == 'win32' else time.monotonic()
                self.assertLess(float(row[16]), now)
            else:
                self.assertEqual(len(row), 16)
        for row in remote:
            seen(row)
        await self.drive(lambda: viewer_source.observer_stats()['samples_confirmed'] == 2)
        self.assertEqual(viewer.stats()['snapshots_received'], 1)

        send(f'VIEW|map|2|{REGISTRY_EPOCH}|-|0|-|-')
        viewer.poll()
        remote.clear()
        cockpit.stage(2, 'sector_a', 26)
        await self.drive(lambda: collect(1))
        self.assertEqual(remote[0][1], 'cockpit')
        self.assertEqual(remote[0][11:16], ['16', '3', '-2', '1', '2'])
        seen(remote[0])
        await self.drive(lambda: viewer_source.observer_stats()['velocity_samples_confirmed'] == 1)

        remote.clear()
        cockpit.stage(3, 'sector_a', 42)
        await self.drive(lambda: collect(1))
        self.service._drop(viewer_peer())
        await self.drive(lambda: viewer._client is None)
        seen(remote[0])
        viewer.poll()
        stats = viewer_source.observer_stats()
        self.assertEqual(stats['samples_confirmed'], 3)
        self.assertEqual(stats['last_confirmed']['sequence'], 2)

    async def test_stationary_turn_reaches_the_other_pilots_lua_cockpit(self):
        await self.exercise_lua_cockpit(menu=False)

    async def test_menu_publisher_motion_reaches_the_other_pilots_lua_cockpit(self):
        await self.exercise_lua_cockpit(menu=True)

    async def test_cancelled_join_renews_local_cockpit_without_revoking_either_pilot(self):
        await self.exercise_lua_cockpit(menu=True, pause=True)

    async def exercise_lua_cockpit(self, *, menu, pause=False):
        from lupa.luajit21 import LuaRuntime

        def local_overlay(source, ship_index):
            self.addCleanup(source.close)
            settings = source.configure(REGISTRY_EPOCH, ship_index, operational_bits='11')
            overlay = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.addCleanup(overlay.close)
            overlay.connect(('127.0.0.1', settings['port']))
            overlay.setblocking(False)
            prefix = f'C|{settings["lease"]}|{settings["generation"]}|'
            return overlay, prefix

        _, publisher_port = await self.link()
        _, observer_port = await self.link()
        publisher_source = CompanyMotionSource()
        publisher_socket, publisher_prefix = local_overlay(publisher_source, 1)
        publisher_grant = self.grant(1, 1, 'sector_a')
        observer_grant = self.grant(2, 2, 'sector_a')
        publisher_peer = lambda address: address == publisher_socket.getsockname()
        observer_source = CompanyMotionSource(playback_index=None if menu else 1, cockpit_radar_playback=True)
        observer_socket, observer_prefix = local_overlay(observer_source, 2)
        observer_peer = lambda address: address == observer_socket.getsockname()

        if menu:
            def attach(port, grant, source, validate_peer):
                owner = SimpleNamespace(motion_port=port, ship_motion_credential=grant)
                return attach_menu_motion(owner, source, world_epoch=SESSION_EPOCH,
                                          ship_index=grant['index'], validate_peer=validate_peer)

            publisher = attach(publisher_port, publisher_grant, publisher_source, publisher_peer)
            observer = attach(observer_port, observer_grant, observer_source, observer_peer)
        else:
            publisher = CompanyMotionClient(publisher_port, publisher_grant, publisher_source, publisher_peer)
            observer = ReconnectingCompanyMotionClient.observing(
                observer_port, observer_grant, observer_source, observer_peer)
        self.addCleanup(publisher.close)
        self.addCleanup(observer.close)
        self.clients = [publisher, observer]

        # The Lua overlay consumes the actual observer datagram and sends its
        # own SEEN4. Only the game objects, radar read and playback sink are simulated.
        lua = LuaRuntime()
        stream_file = Path(__file__).resolve().parents[1] / 'src/authority/lua/company_observer_stream.lua'
        stream = lua.execute(stream_file.read_text(encoding='utf-8'))
        actor, code = '0xaf', 'TST-001'
        binding = lua.table(epoch=REGISTRY_EPOCH, sector_macro='sector_a', index=1, actor=actor, code=code)

        def receive(_):
            try:
                return observer_socket.recv(1024).decode('ascii')
            except BlockingIOError:
                return None

        def send(_, packet):
            encoded = packet.encode('ascii')
            return observer_socket.send(encoded) == len(encoded)

        cockpit = lua.table(tick=lambda _: binding,
                            matches=lambda _, *identity: identity == (REGISTRY_EPOCH, 'sector_a', 1, actor, code))
        played, serials, ended = [], [], []

        def play(_, bound, serial, sample, arrival, slot):
            serials.append(serial)
            played.append(sample)

        playback = lua.table(view=lambda *_: None, tick=lambda *_: None,
                             sample=play, end_track=lambda *args: ended.append(args))
        clock = time.perf_counter if sys.platform == 'win32' else time.monotonic
        reader = stream.new(lua.table(cockpit=cockpit, map=lua.table(tick=lambda _: None)),
                            REGISTRY_EPOCH, lua.table(send=send, receive=receive), observer_prefix,
                            clock, playback)
        reader.tick(reader, True)
        self.service.set_running(True)
        def publisher_running():
            link = publisher._client if menu else publisher
            return link is not None and link._running

        def viewing_ship():
            return any(peer.views and (not menu or peer.last_pilot_roster == (1,))
                       for peer in self.service._peers.values())

        await self.drive(lambda: publisher_running() and viewing_ship())

        # The menu case moves the publisher. The original case holds the pose
        # and game time still to exercise a change in attitude alone.
        samples = [
            (8, 10, None, (3.12, .2, -.4)),
            (8, 10, (0, 0, 0), (-3.12, .4, -.1)),
        ]
        if menu:
            samples[1:] = [
                (8.5, 26, (16, 3, -2), (-3.12, .4, -.1)),
                (9, 18, (-8, 1, 4), (-2.5, .5, 0)),
            ]
        if pause:
            samples.insert(2, (8.75, 26, None, (-3.12, .4, -.1)))
        for sequence, (source_time, x, speed, angles) in enumerate(samples, start=1):
            if pause and sequence == 3:
                # The same two grants survive a third pilot cancelling ship selection.
                self.service.set_running(False)
                await self.drive(lambda: not publisher_running() and not observer._client._running)
                self.service.set_running(True)
                await self.drive(lambda: publisher_running() and observer._client._running)
            rates = '-|-|-' if speed is None else '|'.join(map(str, speed))
            yaw, pitch, roll = angles
            packet = (f'SAMPLE4|{REGISTRY_EPOCH}|1|{sequence}|sector_a|{source_time}|{clock():.9f}|{x}|20|30|'
                      f'{rates}|{yaw}|{pitch}|{roll}|')
            publisher_socket.send((publisher_prefix + packet).encode('ascii'))

            def confirmed():
                reader.tick(reader, True)
                return (observer_source.observer_stats()['samples_confirmed'] == sequence
                        and publisher.stats()['samples_acknowledged'] == sequence)

            await self.drive(confirmed)
            self.assertEqual(len(played), sequence)
            sample = played[-1]
            self.assertEqual((sample.version, sample.index, sample.sequence), (4, 1, sequence))
            self.assertEqual((sample.x, sample.y, sample.z), (x, 20, 30))
            self.assertEqual((sample.attitude.yaw, sample.attitude.pitch, sample.attitude.roll), angles)
            if speed is not None:
                rate = sample.real_velocity
                self.assertEqual((rate.x, rate.y, rate.z), speed)
        velocity_count = sum(speed is not None for _, _, speed, _ in samples)
        self.assertEqual(publisher.stats()['velocity_samples_acknowledged'], velocity_count)
        self.assertEqual(observer_source.observer_stats()['velocity_samples_confirmed'], velocity_count)
        if pause:
            self.assertEqual(ended, [])
            self.assertEqual(serials, [1, 1, 3, 3])
            self.assertEqual({sample.generation for sample in played}, {publisher_grant['generation']})
            self.service.revoke(1)

            def revoked():
                reader.tick(reader, True)
                return bool(ended)

            await self.drive(revoked)
            self.assertEqual(ended[0][2:], (3, publisher_grant['generation'], 'cockpit'))

    async def test_two_grantees_exchange_visible_motion_and_control_survives_pause_and_revoke(self):
        control_port, motion_a = await self.link()
        _, motion_b = await self.link()
        first_grant, second_grant = self.grant(1, 1970, 'sector_a'), self.grant(2, 7354, 'sector_b')
        a, source_a, seen_a, _ = self.attach(motion_a, first_grant)
        b, source_b, seen_b, lost_b = self.attach(motion_b, second_grant)
        self.clients = [a, b]
        await self.drive(lambda: a._window == b._window == 0)
        a.set_view('sector_b', [1970, 7354])
        b.set_view('sector_b', [1970])  # A starts outside this view.
        self.service.set_running(True)
        await self.drive(lambda: a._running and b._running)
        source_a.stage(1, 'sector_a', 10)
        source_b.stage(1, 'sector_b', 20)
        await self.drive(lambda: a.stats()['samples_acknowledged'] == b.stats()['samples_acknowledged'] == 1
                         and len(seen_a) == 1)
        self.assertEqual([(sample['index'], sample['real_velocity']) for sample in seen_a], [(7354, None)])
        self.assertEqual(seen_b, [])
        self.assertEqual(b.stats()['last_acknowledged_sample'], dict(seen_a[0], window=1))
        self.assertNotIn('last_nonzero_velocity_acknowledged', b.stats())
        await self.control_roundtrip(control_port, b'both-motion-slots-occupied')

        b.set_view('sector_a', [1970])
        await self.drive(lambda: len(seen_b) == 1)
        self.assertEqual((seen_b[0]['index'], seen_b[0]['sector_macro']), (1970, 'sector_a'))
        source_a.stage(2, 'sector_a', 26)
        source_b.stage(2, 'sector_b', 36)
        await self.drive(lambda: len(seen_a) == len(seen_b) == 2 and
                         all(client.stats()['velocity_samples_acknowledged'] == 1 for client in (a, b)))
        self.assertEqual(self.service.samples_with_velocity, 2)
        for sample, grant, x in ((seen_a[-1], second_grant, 36), (seen_b[-1], first_grant, 26)):
            self.assertEqual((sample['index'], sample['generation'], sample['x'], sample['real_velocity']),
                             (grant['index'], grant['generation'], x, VELOCITY))

        moving_receipt = dict(seen_b[-1], window=1)
        self.assertEqual(a.stats()['last_nonzero_velocity_acknowledged'], moving_receipt)
        a.stats()['last_nonzero_velocity_acknowledged']['real_velocity']['x'] = -999
        self.assertEqual(a.stats()['last_acknowledged_sample'], moving_receipt)

        source_a.stage(3, 'sector_c', 42)
        await self.drive(lambda: lost_b and a.stats()['samples_acknowledged'] == 3)
        self.assertEqual(lost_b, [(1970, first_grant['generation'])])
        self.assertEqual(len(seen_b), 2)
        b.set_view('sector_c', [1970])
        await self.drive(lambda: len(seen_b) == 3)
        self.assertEqual((seen_b[-1]['sector_macro'], seen_b[-1]['real_velocity']), ('sector_c', None))

        self.service.set_running(False)
        await self.drive(lambda: a._window == b._window == 2)
        source_a.stage(4, 'sector_c', 58)
        await self.drive(lambda: source_a.sample is None)
        await self.control_roundtrip(control_port, b'paused-control')
        self.assertEqual(self.service.accepted_samples, 5)
        self.assertEqual(a.stats()['last_acknowledged_sample'], dict(seen_b[-1], window=1))
        self.assertEqual(a.stats()['last_nonzero_velocity_acknowledged'], moving_receipt)
        self.assertEqual(len(seen_b), 3)
        self.service.set_running(True)
        await self.drive(lambda: a._window == b._window == 3)
        source_a.stage(5, 'sector_c', 74)
        await self.drive(lambda: len(seen_b) == 4)
        self.assertEqual((seen_b[-1]['sequence'], seen_b[-1]['real_velocity']), (5, None))
        self.assertEqual(self.service.accepted_samples, 6)

        self.service.revoke(1)
        self.clients = [b]
        await self.drive(lambda: len(lost_b) == 3)
        self.assertEqual(lost_b[-1], (1970, first_grant['generation']))
        with self.assertRaises(ConnectionError):
            await self.drive(a.poll)
        await self.control_roundtrip(control_port, b'after-motion-revocation')
        stale, _, _, _ = self.attach(motion_a, first_grant)
        with self.assertRaises(ConnectionError):
            await self.drive(stale.poll)
        self.assertEqual(self.service.accepted_samples, 6)

    async def test_motion_only_drop_rebinds_with_same_control_socket_and_sequence_baseline(self):
        control_port, motion_port = await self.link()
        reader, writer = await asyncio.open_connection('127.0.0.1', control_port)

        async def close_control():
            writer.close()
            await writer.wait_closed()
        self.addAsyncCleanup(close_control)

        async def check_control(marker):
            async with asyncio.timeout(3):
                writer.write(marker + b'\n')
                await writer.drain()
                self.assertEqual(await reader.readline(), b'control:' + marker + b'\n')

        source = SelectedCockpit(1970)
        client = ReconnectingCompanyMotionClient(motion_port, self.grant(1, 1970, 'sector_a'),
            source, lambda address: address == ('127.0.0.1', 22970))
        self.addCleanup(client.close)
        self.clients = [client]
        self.service.set_running(True)
        await self.drive(lambda: client._client is not None and client._client._running)
        source.stage(1, 'sector_a', 10)
        await self.drive(lambda: client.stats()['samples_acknowledged'] == 1)
        await check_control(b'before-drop')
        first_link = client._client
        peer, = self.service._peers.values()
        with patch.object(self.service, '_write'):  # Sequence 2 reaches the server, but its ACK cannot reach the client.
            source.stage(2, 'sector_a', 26)
            await self.drive(lambda: self.service.accepted_samples == 2)
        self.assertEqual(client.stats()['last_acknowledged_sample']['sequence'], 1)
        self.assertNotIn('last_nonzero_velocity_acknowledged', client.stats())
        self.service._drop(peer)
        await self.drive(lambda: client._client is None)
        source.stage(3, 'sector_a', 42)
        await self.drive(lambda: source.sample is None)
        await check_control(b'during-motion-drop')
        await self.drive(lambda: client._client is not None and client._client._running)
        self.assertIsNot(client._client, first_link)
        self.assertEqual(client._client._last_sequence, 2)
        self.assertEqual(self.service.accepted_samples, 2)
        source.stage(2, 'sector_a', 26)
        await self.drive(lambda: source.sample is None)
        self.assertEqual(self.service.accepted_samples, 2)

        source.stage(4, 'sector_a', 58)
        await self.drive(lambda: client.stats()['samples_acknowledged'] == 2)
        self.assertEqual(client.stats()['velocity_samples_acknowledged'], 0)
        self.assertEqual(self.service._grants[1].last_sequence, 4)
        source.stage(5, 'sector_a', 74)
        await self.drive(lambda: client.stats()['samples_acknowledged'] == 3)
        self.assertEqual(client.stats()['velocity_samples_acknowledged'], 1)
        await check_control(b'after-motion-rebind')

        moving_receipt = client.stats()['last_nonzero_velocity_acknowledged']
        self.assertEqual((moving_receipt['sequence'], moving_receipt['real_velocity']), (5, VELOCITY))
        self.service._drop(next(iter(self.service._peers.values())))
        await self.drive(lambda: client._client is None)
        self.assertEqual(client.stats()['last_nonzero_velocity_acknowledged'], moving_receipt)
        await self.drive(lambda: client._client is not None and client._client._running)
        for sequence in (6, 7):
            source.stage(sequence, 'sector_a', 74)
            source.sample['real_velocity'] = dict.fromkeys(VELOCITY, 0.0)
            await self.drive(lambda: client.stats()['last_acknowledged_sample']['sequence'] == sequence)

        client.close()
        await self.drive(lambda: not self.service._peers)
        self.assertEqual(client.stats()['samples_acknowledged'], 5)
        self.assertEqual(client.stats()['velocity_samples_acknowledged'], 2)
        self.assertEqual(client.stats()['last_acknowledged_sample']['real_velocity'], dict.fromkeys(VELOCITY, 0.0))
        self.assertEqual(client.stats()['last_nonzero_velocity_acknowledged'], moving_receipt)
        self.assertIsNone(client._credential)
        await check_control(b'after-motion-close')

    async def test_reconnecting_view_retires_visibility_and_accepts_only_fresh_samples(self):
        _, viewer_port = await self.link()
        _, source_port = await self.link()
        viewer_grant = self.grant(1, 1970, 'sector_a')
        source_grant = self.grant(2, 7354, 'sector_a')
        source_client, source, _, _ = self.attach(source_port, source_grant)
        seen, ended = [], []
        viewer = ReconnectingCompanyMotionClient(
            viewer_port, viewer_grant, SelectedCockpit(1970), lambda _: True,
            on_snapshot=seen.append, on_end=lambda index, generation: ended.append((index, generation)),
        )
        self.addCleanup(viewer.close)
        self.clients = [viewer, source_client]

        viewer.set_view('sector_a', [1970, 7354])
        await self.drive(lambda: viewer._client is not None and viewer._client._window == 0)

        def viewer_peer():
            return next((peer for peer in self.service._peers.values()
                         if peer.grant is not None and peer.grant.handle == 1), None)

        self.assertEqual(viewer_peer().view_id, 0)
        self.service.set_running(True)
        await self.drive(lambda: source_client._running and viewer_peer().views == {'sector_a': {7354}})
        self.assertEqual(viewer_peer().view_id, 1)
        source.stage(1, 'sector_a', 10)
        await self.drive(lambda: len(seen) == 1)
        source.stage(2, 'sector_a', 26)
        await self.drive(lambda: len(seen) == 2)
        self.assertEqual(seen[-1]['real_velocity'], VELOCITY)

        first_link = viewer._client
        self.service._drop(viewer_peer())
        await self.drive(lambda: viewer._client is None)
        identity = (7354, source_grant['generation'])
        self.assertEqual(ended, [identity])
        viewer.set_view('sector_a', [7354, 999])
        # Server really sends its cached sample after rebinding. The callback
        # must only see it once although the wire records another receipt.
        await self.drive(lambda: viewer.stats()['snapshots_received'] == 3)
        self.assertIsNot(viewer._client, first_link)
        self.assertEqual((viewer_peer().view_id, viewer_peer().views), (1, {'sector_a': {7354, 999}}))
        self.assertEqual([row['sequence'] for row in seen], [1, 2])
        self.assertEqual(ended, [identity])
        source.stage(3, 'sector_a', 42)
        await self.drive(lambda: len(seen) == 3)
        self.assertEqual((seen[-1]['sequence'], seen[-1]['real_velocity']), (3, VELOCITY))

        viewer.set_view('sector_b', [7354])
        viewer.set_view('sector_b', [7354, 1970])  # Same effective view.
        self.assertEqual(ended, [identity, identity])
        await self.drive(lambda: viewer_peer().view_id == 2)
        source.stage(4, 'sector_b', 58)
        await self.drive(lambda: len(seen) == 4)
        self.assertEqual(seen[-1]['sector_macro'], 'sector_b')

        self.service.set_running(False)
        await self.drive(lambda: viewer._client._window == 2 and source_client._window == 2)
        self.assertEqual(viewer_peer().view_id, 0)
        self.assertEqual(ended, [identity] * 3)
        self.service.set_running(True)
        await self.drive(lambda: source_client._window == 3 and viewer_peer().view_id == 1)
        source.stage(5, 'sector_b', 74)
        await self.drive(lambda: len(seen) == 5)
        source.stage(6, 'sector_a', 90)
        await self.drive(lambda: len(ended) == 4)
        self.assertEqual(len(seen), 5)
        source.stage(7, 'sector_b', 106)
        await self.drive(lambda: len(seen) == 6)
        self.assertEqual(seen[-1]['sequence'], 7)
        viewer.close()
        viewer.close()
        self.assertEqual(ended, [identity] * 5)

    async def test_dual_view_replaces_map_and_preserves_cockpit_over_tls(self):
        control, viewer_port = await self.link()
        _, cockpit_port = await self.link()
        _, map_port = await self.link()
        viewer_grant = self.grant(1, 101, 'sector_a')
        cockpit_grant = self.grant(2, 1970, 'sector_a')
        map_grant = self.grant(3, 7354, 'sector_b')
        cockpit, source_a, _, _ = self.attach(cockpit_port, cockpit_grant)
        map_client, source_b, _, _ = self.attach(map_port, map_grant)
        seen, ended = [], []
        viewer = ReconnectingCompanyMotionClient(
            viewer_port, viewer_grant, SelectedCockpit(101), lambda _: True,
            on_snapshot=seen.append, on_end=lambda index, generation: ended.append((index, generation)),
        )
        self.addCleanup(viewer.close)
        self.clients = [viewer, cockpit, map_client]

        def row(sector, *indices):
            return {'sector_macro': sector, 'indices': list(indices)}

        def viewer_peer():
            return next((peer for peer in self.service._peers.values()
                         if peer.grant is not None and peer.grant.handle == 1), None)

        view_ab = [row('sector_a', 101, 1970), row('sector_a', 1970), row('sector_b', 7354)]
        view_ac = [row('sector_a', 1970), row('sector_c', 7354)]
        viewer.set_views(view_ab)
        with self.assertRaises(ValueError):
            viewer.set_views(view_ab + [row('sector_c', 999)])
        with self.assertRaises(ValueError):
            viewer.set_views([row('sector_a', *range(1000, 1256)), row('sector_b', 7354)])
        self.service.set_running(True)
        await self.drive(lambda: cockpit._running and map_client._running and viewer_peer() is not None
                         and viewer_peer().views == {'sector_a': {1970}, 'sector_b': {7354}})
        await self.control_roundtrip(control, b'dual-subscription')
        source_a.stage(1, 'sector_a', 10)
        source_b.stage(1, 'sector_b', 20)
        await self.drive(lambda: len(seen) == 2)
        self.assertEqual({(r['index'], r['sector_macro'], r['sequence']) for r in seen},
                         {(1970, 'sector_a', 1), (7354, 'sector_b', 1)})
        self.assertEqual(ended, [])

        viewer.set_views(view_ac)
        map_identity = (7354, map_grant['generation'])
        cockpit_identity = (1970, cockpit_grant['generation'])
        self.assertEqual(ended, [map_identity])
        source_a.stage(2, 'sector_a', 26)
        source_b.stage(2, 'sector_b', 36)
        await self.drive(lambda: len(seen) == 3 and map_client.stats()['samples_acknowledged'] == 2
                         and viewer_peer().view_id == 2)
        self.assertEqual((seen[-1]['index'], seen[-1]['sequence'], seen[-1]['real_velocity']),
                         (1970, 2, VELOCITY))
        source_b.stage(3, 'sector_c', 52)
        await self.drive(lambda: len(seen) == 4)
        self.assertEqual((seen[-1]['index'], seen[-1]['sector_macro']), (7354, 'sector_c'))
        self.assertEqual(ended, [map_identity])

        viewer.set_views([])
        await self.drive(lambda: not viewer_peer().views)
        self.assertCountEqual(ended, [map_identity, cockpit_identity, map_identity])
        self.service._drop(viewer_peer())
        await self.drive(lambda: viewer._client is None)
        viewer.set_views(view_ac)
        await self.drive(lambda: viewer.stats()['snapshots_received'] == 6)
        self.assertEqual(len(seen), 4)  # Cached positions cannot reappear after clear/reconnect.
        source_a.stage(3, 'sector_a', 42)
        source_b.stage(4, 'sector_c', 68)
        await self.drive(lambda: len(seen) == 6)
        self.assertEqual({(r['index'], r['sector_macro'], r['sequence']) for r in seen[-2:]},
                         {(1970, 'sector_a', 3), (7354, 'sector_c', 4)})
        self.assertIsNone(viewer.failure)
        await self.control_roundtrip(control, b'after-dual-rebind')

    async def test_publisher_control_eof_notifies_tls_viewer_and_revokes_ticket(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / 'store').mkdir()
        store = CheckpointStore(root / 'store')
        engine = FakeEngine(root)
        world = WorldCoordinator('1' * 32, engine, store, SaveOffers(FakeService(), store))
        catalogue = CompanyShipCatalogue(REGISTRY_EPOCH, (
            CompanyShip(7354, '[0x345]', 'sector_a', 'Scout', 'WRN-302'),
            CompanyShip(1970, '[0x346]', 'sector_a', 'Scout', 'WOO-831'),
        ))
        session = TrustedMarkerLoadSession(world, enabled=True, company_ship_reader=lambda _: catalogue)
        control = ExperimentalTCPControl(session, enabled=True, motion_service=self.service)
        self.addCleanup(control.close)
        upstream = self.listener()
        upstream.setblocking(False)
        await self.start_gateway(upstream.getsockname()[1], max_connections=2)

        async def drive_control(until):
            def poll():
                try:
                    connection, _ = upstream.accept()
                except BlockingIOError:
                    pass
                else:
                    control.adopt(connection)
                control.poll()
                return until()
            await self.drive(poll)

        async def connect():
            control_port, motion_port = await self.link()
            reader, writer = await asyncio.open_connection('127.0.0.1', control_port)
            async def close_connection():
                writer.close()
                await writer.wait_closed()
            self.addAsyncCleanup(close_connection)

            async def exchange(message):
                writer.write(message if message.endswith(b'\n') else message + b'\n')
                await writer.drain()
                response = asyncio.create_task(reader.readline())
                await drive_control(response.done)
                result = response.result()
                self.assertTrue(result.endswith(b'\n'))
                return result.rstrip(b'\n')

            return writer, motion_port, exchange

        async def join(connection, index):
            writer, motion_port, exchange = connection
            offer_reply = await exchange(offer_request())
            self.assertEqual(json.loads(offer_reply)['kind'], 'marked_offer')
            offer = decode_bound_offer(offer_reply).offer
            chosen = await exchange(json.dumps({'version':1, 'kind':'choose_company_ship',
                'attempt_id':offer.attempt_id, 'ship_index':index}).encode())
            self.assertEqual(json.loads(chosen)['kind'], 'company_ship_chosen')
            accepted = json.loads(await exchange(encode_load_claim(claim_for(offer), ship_motion=True)))
            self.assertEqual(accepted['kind'], 'accepted')
            return writer, motion_port, offer.connection_handle, accepted['ship_motion']

        publisher_link, viewer_link = await asyncio.gather(connect(), connect())
        await drive_control(lambda: len(control._peers) == 2)
        world.step()
        world.step()
        publisher_control, publisher_port, publisher_handle, publisher_grant = await join(publisher_link, 7354)
        viewer_control, viewer_port, viewer_handle, viewer_grant = await join(viewer_link, 1970)
        world._participants = Mock()
        world._participants.resume.return_value = True
        with patch.object(engine, 'resume'):
            world.step()
        self.assertEqual(world.session.state, 'running')

        publisher, source, _, _ = self.attach(publisher_port, publisher_grant)
        viewer_source = SelectedCockpit(1970)
        snapshots, notices = [], []
        viewer = ReconnectingCompanyMotionClient(viewer_port, viewer_grant, viewer_source, lambda _: True,
            on_snapshot=snapshots.append, on_end=lambda *route: notices.append(('end', *route)),
            on_transport_lost=lambda *route: notices.append(('lost', *route)),
            trial_index=7354, resume_route=lambda: None)
        self.addCleanup(viewer.close)
        viewer.set_view('sector_a', [7354])
        self.clients = [publisher, viewer]
        self.service.set_running(True)
        await drive_control(lambda: publisher._running and viewer._client is not None and viewer._client._running)
        source.stage(1, 'sector_a', 10)
        await drive_control(lambda: len(snapshots) == 1)
        self.assertEqual(snapshots[0]['generation'], publisher_grant['generation'])

        # Leave the motion tunnel connected; it must be severed by control EOF.
        self.clients.remove(publisher)
        publisher_control.close()
        await publisher_control.wait_closed()
        await drive_control(lambda: bool(notices))
        self.assertEqual(notices, [('lost', 7354, publisher_grant['generation'])])
        self.assertNotIn(publisher_handle, self.service._grants)
        self.assertEqual([handle for handle, _ in world.session.ready_players], [viewer_handle])
        self.assertFalse(viewer_control.is_closing())
        self.assertEqual(world.session.state, 'running')
        self.assertIsNone(world.session.pending)

        async def require_eof(client):
            def poll():
                try:
                    client.poll()
                except ConnectionError:
                    return True
                return False
            await drive_control(poll)

        await require_eof(publisher)
        _, retry_port = await self.link()
        refused, retry_source, _, _ = self.attach(retry_port, publisher_grant)
        retry_source.stage(2, 'sector_a', 20)
        await require_eof(refused)
        self.assertEqual(refused.stats()['samples_acknowledged'], 0)
        self.assertEqual([row['sequence'] for row in snapshots], [1])
        self.assertEqual(notices, [('lost', 7354, publisher_grant['generation'])])

        viewer_source.stage(1, 'sector_a', 100)
        await drive_control(lambda: viewer.stats()['samples_acknowledged'] == 1)
        self.assertEqual(self.service.accepted_samples, 2)

    async def test_trial_publisher_drop_is_soft_until_hard_authority_change(self):
        _, viewer_port = await self.link()
        _, source_port = await self.link()
        viewer_grant = self.grant(1, 1970, 'sector_a')
        source_grant = self.grant(2, 7354, 'sector_a')
        events, snapshots = [], []
        viewer = ReconnectingCompanyMotionClient(
            viewer_port, viewer_grant, SelectedCockpit(1970), lambda _: True,
            on_snapshot=snapshots.append,
            on_end=lambda *identity: events.append(('end', *identity)),
            on_transport_lost=lambda *identity: events.append(('lost', *identity)),
            trial_index=7354, resume_route=lambda: None,
        )
        self.addCleanup(viewer.close)
        viewer.set_view('sector_a', [7354])
        self.service.set_running(True)
        self.clients = [viewer]
        identity = (7354, source_grant['generation'])

        async def connect_source():
            client, source, _, _ = self.attach(source_port, source_grant)
            self.clients.append(client)
            await self.drive(lambda: client._running)
            return client, source

        def drop_source(client):
            peer = next(peer for peer in self.service._peers.values()
                        if peer.grant is not None and peer.grant.handle == 2)
            self.service._drop(peer)
            self.clients.remove(client)
            client.close()

        client, source = await connect_source()
        source.stage(1, 'sector_a', 10)
        await self.drive(lambda: len(snapshots) == 1)
        drop_source(client)
        await self.drive(lambda: events == [('lost', *identity)])
        client, source = await connect_source()
        source.stage(2, 'sector_a', 20)
        await self.drive(lambda: len(snapshots) == 2)
        self.assertEqual(events, [('lost', *identity)])
        drop_source(client)
        await self.drive(lambda: len(events) == 2)

        client, source = await connect_source()
        source.stage(3, 'sector_b', 30)
        await self.drive(lambda: len(events) == 3)
        self.assertEqual(events[-2:], [('lost', *identity), ('end', *identity)])
        self.assertEqual([sample['sequence'] for sample in snapshots], [1, 2])
        viewer.set_view('sector_b', [7354])
        await self.drive(lambda: len(snapshots) == 3)

        drop_source(client)
        await self.drive(lambda: len(events) == 4)
        self.service.revoke(2)
        await self.drive(lambda: len(events) == 5)
        self.assertEqual(events[-2:], [('lost', *identity), ('end', *identity)])
        source_grant = self.grant(2, 7354, 'sector_b')
        self.assertNotEqual(source_grant['generation'], identity[1])
        client, source = await connect_source()
        source.stage(1, 'sector_b', 40)
        await self.drive(lambda: len(snapshots) == 4)
        self.assertEqual(snapshots[-1]['generation'], source_grant['generation'])

    async def test_trial_viewer_reconnect_distinguishes_same_and_changed_world_clock(self):
        _, viewer_port = await self.link()
        _, source_port = await self.link()
        viewer_grant = self.grant(1, 1970, 'sector_a')
        source_grant = self.grant(2, 7354, 'sector_a')
        publisher, source, _, _ = self.attach(source_port, source_grant)
        events, snapshots = [], []
        viewer = ReconnectingCompanyMotionClient(
            viewer_port, viewer_grant, SelectedCockpit(1970), lambda _: True,
            on_snapshot=snapshots.append, on_end=lambda *identity: events.append(('end', *identity)),
            on_transport_lost=lambda *identity: events.append(('lost', *identity)),
            on_world_reset=lambda: events.append(('reset',)), trial_index=7354,
            resume_route=lambda: (7354, source_grant['generation'], 'sector_a') if snapshots else None,
        )
        self.addCleanup(viewer.close)
        self.clients = [viewer, publisher]
        self.service.set_running(True)
        viewer.set_view('sector_a', [7354])
        await self.drive(lambda: publisher._running)
        source.stage(1, 'sector_a', 10)
        await self.drive(lambda: len(snapshots) == 1)
        identity = (7354, source_grant['generation'])

        def viewer_server_peer():
            return next(peer for peer in self.service._peers.values()
                        if peer.grant is not None and peer.grant.handle == 1)

        self.service._drop(viewer_server_peer())
        await self.drive(lambda: viewer._client is None)
        self.assertEqual(events, [('lost', *identity)])
        await self.drive(lambda: viewer.stats()['snapshots_received'] == 2)
        self.assertEqual(len(snapshots), 1)  # Cached frame cannot become fresh after rebind.
        source.stage(2, 'sector_a', 20)
        await self.drive(lambda: len(snapshots) == 2)
        self.assertEqual(events, [('lost', *identity)])
        self.service._drop(viewer_server_peer())
        await self.drive(lambda: viewer._client is None)
        self.service.set_running(False)
        self.service.set_running(True)
        await self.drive(lambda: viewer._client is not None and viewer._client._running)
        self.assertEqual(events, [('lost', *identity), ('lost', *identity), ('reset',), ('end', *identity)])

    async def _trial_hard_end_while_viewer_is_disconnected(self, *, sector_change):
        _, viewer_port = await self.link()
        _, source_port = await self.link()
        viewer_grant = self.grant(1, 1970, 'sector_a')
        source_grant = self.grant(2, 7354, 'sector_a')
        publisher, source, _, _ = self.attach(source_port, source_grant)
        messages = []
        observer = CompanyMotionObserver(
            (REGISTRY_EPOCH, 1970), lambda message: messages.append(message.split('|')) or True,
            trial_index=7354,
        )
        viewer = ReconnectingCompanyMotionClient(
            viewer_port, viewer_grant, SelectedCockpit(1970), lambda _: True,
            on_snapshot=observer.snapshot, on_end=observer.end, on_transport_lost=observer.transport_lost,
            on_world_reset=observer.reset_world, trial_index=7354, resume_route=observer.resume_route,
        )
        self.addCleanup(viewer.close)
        self.clients = [viewer, publisher]
        observer.bind_views(viewer.set_views)
        observer.receive(['VIEW', 'cockpit', '1', REGISTRY_EPOCH, 'sector_a', '7354', '0x123abc', 'WRN-302'])
        self.service.set_running(True)
        await self.drive(lambda: publisher._running)
        source.stage(1, 'sector_a', 10)
        await self.drive(lambda: bool(messages))
        initial, = messages
        self.assertEqual(initial[0], 'REMOTE')
        initial_window = self.service.window
        viewer_peer = next(peer for peer in self.service._peers.values()
                           if peer.grant is not None and peer.grant.handle == 1)
        self.service._drop(viewer_peer)
        await self.drive(lambda: viewer._client is None)
        self.assertEqual(messages, [initial])

        if sector_change:
            source.stage(2, 'sector_b', 20)
            await self.drive(lambda: publisher.stats()['samples_acknowledged'] == 2)
        else:
            self.clients.remove(publisher)
            self.service.revoke(2)

        await self.drive(lambda: len(messages) == 2)
        end = ['END', 'cockpit', '1', REGISTRY_EPOCH, '7354', source_grant['generation'], 'sector_a']
        self.assertEqual(messages, [initial, end])
        self.assertEqual(viewer._client._window, initial_window)
        self.assertIsNone(observer.resume_route())

    async def test_trial_same_window_rebind_hard_ends_a_revoked_source_without_new_sample(self):
        await self._trial_hard_end_while_viewer_is_disconnected(sector_change=False)

    async def test_trial_same_window_rebind_hard_ends_a_source_that_changed_sector(self):
        await self._trial_hard_end_while_viewer_is_disconnected(sector_change=True)

    async def test_trial_refuses_a_bind_without_loss_capability(self):
        _, viewer_port = await self.link()
        viewer_grant = self.grant(1, 1970, 'sector_a')
        viewer = ReconnectingCompanyMotionClient(
            viewer_port, viewer_grant, SelectedCockpit(1970), lambda _: True,
            on_snapshot=lambda _: None, on_end=lambda *_: None, on_transport_lost=lambda *_: None,
            trial_index=7354, resume_route=lambda: None,
        )
        self.addCleanup(viewer.close)
        self.clients = [viewer]
        self.service.set_running(True)
        bind = self.service._bind

        def bind_legacy(peer, message):
            bind(peer, {key: value for key, value in message.items() if key not in {'loss_notifications', 'trial_index'}})

        with patch.object(self.service, '_bind', side_effect=bind_legacy):
            await self.drive(lambda: viewer.failure is not None)
        self.assertEqual(viewer.failure, 'motion_local_or_protocol_failure')
        self.assertIsNone(viewer._client)

    async def test_trial_legacy_eof_across_sockets_exhausts_one_initial_bind_budget(self):
        _, viewer_port = await self.link()
        viewer_grant = self.grant(1, 1970, 'sector_a')
        attempts = []

        def legacy_disconnect(peer, message):
            self.assertIs(message.get('loss_notifications'), True)
            attempts.append(peer)
            self.service._drop(peer)

        with patch('authority.company_motion_reconnect.BIND_TIMEOUT', .65), \
                patch.object(self.service, '_bind', side_effect=legacy_disconnect):
            viewer = ReconnectingCompanyMotionClient(
                viewer_port, viewer_grant, SelectedCockpit(1970), lambda _: True,
                on_snapshot=lambda _: None, on_end=lambda *_: None, on_transport_lost=lambda *_: None,
                trial_index=7354, resume_route=lambda: None,
            )
            self.addCleanup(viewer.close)
            self.clients = [viewer]
            await self.drive(lambda: viewer.failure is not None)
            self.assertGreaterEqual(len(attempts), 2)
            self.assertEqual(viewer.failure, 'motion_initial_bind_timeout')
            self.assertIsNone(viewer._client)
            admitted_attempts = len(attempts)
            viewer.poll()
            self.service.poll()
            self.assertEqual(len(attempts), admitted_attempts)

    async def test_radar_pilot_leaves_and_returns_on_the_same_grant(self):
        await self.exercise_radar_return(disconnected=False)

    async def test_sector_departure_while_the_radar_observer_is_disconnected(self):
        await self.exercise_radar_return(disconnected=True)

    async def exercise_radar_return(self, *, disconnected):
        _, observer_port = await self.link()
        _, publisher_port = await self.link()
        viewer_grant = self.grant(1, 1, 'sector_a')
        source_grant = self.grant(2, 2, 'sector_a')
        publisher, pilot, _, _ = self.attach(publisher_port, source_grant)
        source = CompanyMotionSource(cockpit_radar_playback=True)
        self.addCleanup(source.close)
        source.configure(REGISTRY_EPOCH, 1, operational_bits='11')
        owner = SimpleNamespace(motion_port=observer_port, ship_motion_credential=viewer_grant)
        viewer = attach_menu_motion(owner, source, world_epoch=SESSION_EPOCH, ship_index=1,
                                    validate_peer=lambda _: True, route_reset_trial=True)
        self.addCleanup(viewer.close)
        self.clients = [publisher, viewer]
        packets = []
        observer = source._observer
        observer._send = lambda msg: packets.append(msg.split('|')) or True

        def watch(serial):
            observer.receive(['VIEW', 'cockpit', str(serial), REGISTRY_EPOCH, 'sector_a', '2', '0x20', 'TST-002'])

        def publish(sequence, sector):
            pilot.stage(sequence, sector, sequence * 10)
            pilot.sample['real_velocity'] = None

        self.service.set_running(True)
        watch(1)
        await self.drive(lambda: publisher._running and viewer._client is not None and viewer._client._running)
        publish(1, 'sector_a')
        await self.drive(lambda: observer.resume_routes() != [])
        if disconnected:
            peer = next(p for p in self.service._peers.values() if p.grant and p.grant.handle == 1)
            self.service._drop(peer)
            await self.drive(lambda: viewer._client is None)
            self.clients = [publisher]
        publish(2, 'sector_b')
        await self.drive(lambda: publisher.stats()['samples_acknowledged'] == 2)
        self.clients = [publisher, viewer]
        await self.drive(lambda: not observer.resume_routes())
        self.assertEqual([p[0] for p in packets if p[0] != 'ROSTER'], ['REMOTE', 'RESET_VIEW'])
        self.assertIsNone(observer.cockpit_binding())
        watch(3)
        publish(3, 'sector_a')
        await self.drive(lambda: observer.resume_routes() != [])
        poses = [p for p in packets if p[0] == 'REMOTE']
        self.assertEqual([(p[2], p[6]) for p in poses], [('1', '1'), ('3', '3')])
        self.assertEqual({p[5] for p in poses}, {source_grant['generation']})
        self.service.revoke(2)
        self.clients = [viewer]  # The revoked publisher's stream is closed.
        await self.drive(lambda: any(p[0] == 'END' for p in packets))
        self.assertEqual([p[0] for p in packets if p[0] != 'ROSTER'], ['REMOTE', 'RESET_VIEW', 'REMOTE', 'END'])

    async def test_legacy_provider_can_keep_radar_when_it_lacks_route_resets(self):
        _, port = await self.link()
        grant = self.grant(1, 1, 'sector_a')
        source = CompanyMotionSource(cockpit_radar_playback=True)
        self.addCleanup(source.close)
        source.configure(REGISTRY_EPOCH, 1, operational_bits='11')
        viewer = ReconnectingCompanyMotionClient.observing(
            port, grant, source, lambda _: True, route_reset_trial=True)
        self.addCleanup(viewer.close)
        self.clients = [viewer]
        attempts = []
        bind = self.service._bind

        def legacy_bind(peer, message):
            attempts.append(message)
            if 'route_reset' in message:
                raise ValueError('unknown bind field')
            bind(peer, message)

        self.service.set_running(True)
        with patch.object(self.service, '_bind', legacy_bind):
            await self.drive(lambda: viewer._client is not None and viewer._client._running)
        self.assertEqual(len(attempts), 2)
        self.assertIs(attempts[0]['route_reset'], True)
        self.assertIs(attempts[1]['pilot_roster'], True)
        self.assertEqual(attempts[0], dict(attempts[1], route_reset=True))

    async def test_automatic_radar_retries_legacy_bind_and_negotiates_roster_after_reconnect(self):
        _, port = await self.link()
        credential = self.grant(1, 1, 'sector_a')
        self.grant(2, 2, 'sector_b')
        source = CompanyMotionSource(cockpit_radar_playback=True)
        self.addCleanup(source.close)
        config = source.configure(REGISTRY_EPOCH, 1, operational_bits='11')
        overlay = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(overlay.close)
        overlay.bind(('127.0.0.1', 0))
        overlay.setblocking(False)
        viewer = ReconnectingCompanyMotionClient.observing(
            port, credential, source, lambda address: address == overlay.getsockname())
        self.addCleanup(viewer.close)
        self.clients = [viewer]
        prefix = f'C|{config["lease"]}|{config["generation"]}|'.encode('ascii')
        overlay.sendto(prefix + f'VIEW|cockpit|1|{REGISTRY_EPOCH}|-|0|-|-'.encode('ascii'),
                       ('127.0.0.1', config['port']))
        attempts = []
        bind = self.service._bind

        def legacy_bind(peer, message):
            attempts.append(message)
            if 'pilot_roster' in message:
                raise ValueError('unknown bind field')
            bind(peer, message)

        self.service.set_running(True)
        with patch.object(self.service, '_bind', side_effect=legacy_bind):
            await self.drive(lambda: viewer._clock is not None)
        self.assertEqual([attempt.get('pilot_roster') for attempt in attempts], [True, None])
        self.assertTrue(all(attempt['ticket'] == credential['ticket'] for attempt in attempts))

        peer, = self.service._peers.values()
        self.service._drop(peer)

        def received_peer_index():
            try:
                packet, _ = overlay.recvfrom(MAX_OBSERVER_DATAGRAM)
            except BlockingIOError:
                return False
            if not packet.startswith(prefix):
                return False
            fields = packet[len(prefix):].decode('ascii').split('|')
            return fields[:2] == ['ROSTER', REGISTRY_EPOCH] and fields[3:] == ['2']

        await self.drive(received_peer_index)
        peer, = self.service._peers.values()
        self.assertEqual(peer.views, {})
        self.assertIsNone(viewer.failure)

    async def test_legacy_server_can_reject_dual_view_without_dropping_existing_control(self):
        control, motion = await self.link()
        reader, writer = await asyncio.open_connection('127.0.0.1', control)
        writer.write(b'before\n')
        await writer.drain()
        self.assertEqual(await asyncio.wait_for(reader.readline(), 2), b'control:before\n')
        self.addCleanup(writer.close)
        source = SelectedCockpit(1970)
        viewer = ReconnectingCompanyMotionClient(motion, self.grant(1, 1970, 'sector_a'),
            source, lambda _: True, on_snapshot=lambda _: None, on_end=lambda *_: None)
        self.addCleanup(viewer.close)
        self.clients = [viewer]
        self.service.set_running(True)
        await self.drive(lambda: viewer._client is not None and viewer._client._running)
        original = self.service._receive

        def legacy_receive(peer, message):
            if message['kind'] == 'motion_views':
                raise ValueError('unknown movement message')
            original(peer, message)

        with patch.object(self.service, '_receive', side_effect=legacy_receive):
            viewer.set_views([{'sector_macro': 'sector_a', 'indices': [7354]},
                              {'sector_macro': 'sector_b', 'indices': [7355]}])
            await self.drive(lambda: viewer._client is None)
            writer.write(b'during\n')
            await writer.drain()
            self.assertEqual(await asyncio.wait_for(reader.readline(), 2), b'control:during\n')
            viewer.set_view('sector_a', [7354])
            await self.drive(lambda: any(peer.views == {'sector_a': {7354}}
                                         for peer in self.service._peers.values()))
            writer.write(b'after\n')
            await writer.drain()
            self.assertEqual(await asyncio.wait_for(reader.readline(), 2), b'control:after\n')
        writer.close()
        await writer.wait_closed()

    async def test_motion_requires_both_pin_and_shared_key_before_binding(self):
        grant = self.grant(1, 1970, 'sector_a')
        for options in ({'fingerprint': '0' * 64}, {'key': b'x' * 32}):
            with self.subTest(options=tuple(options)):
                _, port = await self.link(**options)
                refused, _, _, _ = self.attach(port, grant)
                with self.assertRaises(ConnectionError):
                    await self.drive(refused.poll)
                self.assertIsNone(refused._window)
        _, port = await self.link()
        accepted, _, _, _ = self.attach(port, grant)
        self.clients = [accepted]
        await self.drive(lambda: accepted._window == 0)


class FourCompanyPilotTLSTest(CompanyMotionTLSHarness):
    async def test_four_pilots_reserve_fly_and_reuse_slot_after_departure(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        (root / 'store').mkdir()
        store = CheckpointStore(root / 'store')
        engine = FakeEngine(root)
        files = FileService('c' * 32, slots=(1,)).start()
        self.addCleanup(files.close)
        world = WorldCoordinator(SESSION_EPOCH, engine, store, SaveOffers(files, store))
        sector = 'sector_a'
        indices = {100, 101, 102, 103}
        catalogue = CompanyShipCatalogue(REGISTRY_EPOCH, tuple(
            CompanyShip(index, f'[0x{index:x}]', sector, 'Fighter', f'FTR-{index}')
            for index in sorted(indices)
        ))
        session = TrustedMarkerLoadSession(world, enabled=True, require_company_ship=True,
                                           company_ship_reader=lambda _: catalogue)
        control = ExperimentalTCPControl(session, enabled=True, motion_service=self.service)
        self.addCleanup(control.close)
        host = ExperimentalLocalHost(world, control, files, enabled=True)
        upstream = self.listener()
        upstream.setblocking(False)
        await self.start_gateway(upstream.getsockname()[1], max_connections=COMPANY_RELIABLE_CONNECTIONS,
                                 max_motion_connections=8, file_port=files.port)

        async def drive_control(until):
            def poll():
                try:
                    connection, _ = upstream.accept()
                except BlockingIOError:
                    pass
                else:
                    host.adopt(connection, defer_attach=True)
                host.tick(defer_world=True)
                return until()
            await self.drive(poll)

        async def connect():
            port, file_port, motion_port = await self.link_ports(max_connections=2)
            reader, writer = await asyncio.open_connection('127.0.0.1', port)

            async def close():
                writer.close()
                await writer.wait_closed()

            self.addAsyncCleanup(close)

            async def exchange(message):
                writer.write(message.rstrip(b'\n') + b'\n')
                await writer.drain()
                response = asyncio.create_task(reader.readline())
                await drive_control(response.done)
                reply = response.result()
                self.assertTrue(reply.endswith(b'\n'))
                return json.loads(reply)

            return close, exchange, motion_port, file_port

        async def choose(link, offer, index):
            return await link[1](json.dumps({'version': 1, 'kind': 'choose_company_ship',
                'attempt_id': offer.attempt_id, 'ship_index': index}).encode())

        async def download(link, bound, destination):
            offer = bound.offer
            checkpoint = store.get(offer.checkpoint_id)
            self.assertEqual((offer.sha256, offer.size, bound.marker),
                             (checkpoint.sha256, checkpoint.size, checkpoint.marker))
            transfer = SaveOffer(offer.name, offer.sha256, offer.size, offer.checkpoint_id)
            downloaded = await asyncio.to_thread(
                receive, '127.0.0.1', link[3], files.token, 1, transfer, destination,
                retries=0, timeout=5, deadline=time.monotonic() + 10)
            self.assertEqual(downloaded.parent, destination)
            self.assertEqual(downloaded.stat().st_size, offer.size)
            with downloaded.open('rb') as received:
                self.assertEqual(hashlib.file_digest(received, 'sha256').hexdigest(), offer.sha256)

        async def admit(link, offer):
            reply = await link[1](encode_load_claim(claim_for(offer), ship_motion=True))
            self.assertEqual(reply['kind'], 'accepted')
            return reply['ship_motion']

        probe = await connect()
        applicants = await asyncio.gather(*(connect() for _ in range(5)))
        await drive_control(lambda: len(control._peers) == 6)
        self.assertFalse(world.session.players)  # Accepted probe/control sockets are not pilots.
        replies = await asyncio.gather(*(link[1](offer_request()) for link in applicants))
        self.assertCountEqual([row['kind'] for row in replies], ['not_ready'] * 4 + ['session_full'])
        self.assertEqual(len(world.session.players), 4)
        denied, = [link for link, row in zip(applicants, replies) if row['kind'] == 'session_full']
        await denied[0]()
        await probe[0]()
        await drive_control(lambda: len(control._peers) == 4)
        self.assertEqual(len(world.session.players), 4)
        host.tick()
        host.tick()

        winners = [link for link, row in zip(applicants, replies) if row['kind'] == 'not_ready']
        bounds = []
        for link in winners:
            reply = await link[1](offer_request())
            self.assertEqual(reply['kind'], 'marked_offer')
            bounds.append(decode_bound_offer(json.dumps(reply).encode()))
        offers = [bound.offer for bound in bounds]
        self.assertEqual(len({offer.checkpoint_id for offer in offers}), 1)
        # Two independent connections request the same ship before either sees the outcome.
        requested_indices = (100, 100, 102, 103)
        choices = await asyncio.gather(*(choose(link, offer, index)
            for link, offer, index in zip(winners, offers, requested_indices)))
        self.assertCountEqual([choice['kind'] for choice in choices[:2]],
                              ['company_ship_chosen', 'company_ship_unavailable'])
        seats = {}
        for link, offer, index, choice in zip(winners, offers, requested_indices, choices):
            if choice['kind'] == 'company_ship_unavailable':
                self.assertEqual(index, 100)
                index = 101
                choice = await choose(link, offer, index)
            self.assertEqual(choice['kind'], 'company_ship_chosen')
            seats[index] = (link, offer)
        await asyncio.gather(*(download(link, bound, root / f'download-{pilot}')
                               for pilot, (link, bound) in enumerate(zip(winners, bounds, strict=True), 1)))
        grants = {index: await admit(link, offer) for index, (link, offer) in seats.items()}
        self.assertEqual({row['index'] for row in grants.values()}, indices)
        self.assertEqual(len(world.session.ready_players), 4)
        world._participants = Mock()
        world._participants.resume.return_value = world._participants.pause.return_value = True
        with patch.object(engine, 'resume'):
            host.tick()
        self.assertEqual(world.session.state, 'running')
        world._participants.resume.assert_called_once_with(tuple(offer.connection_handle for offer in
            sorted(offers, key=lambda row: row.connection_handle)))

        racers = {index: self.attach(seats[index][0][2], grant) for index, grant in grants.items()}
        self.clients = [parts[0] for parts in racers.values()]
        for client in self.clients:
            client.set_view(sector, sorted(indices))  # Own ship is automatically excluded.
        self.service.set_running(True)
        await drive_control(lambda: len(self.service._peers) == 4 and
            all(peer.grant is not None and peer.views == {sector: indices - {peer.grant.index}}
                for peer in self.service._peers.values()))

        async def fly_round(sequence):
            start = {index: len(snapshots) for index, (_, _, snapshots, _) in racers.items()}
            for index, (_, source, _, _) in racers.items():
                source.stage(sequence, sector, index + 16 * sequence)
            await drive_control(lambda: all(client.stats()['samples_acknowledged'] == sequence and
                len(snapshots) == start[index] + len(racers) - 1
                for index, (client, _, snapshots, _) in racers.items()))
            for own_index, (_, _, snapshots, _) in racers.items():
                rows = snapshots[start[own_index]:]
                self.assertCountEqual([row['index'] for row in rows], set(racers) - {own_index})
                for row in rows:
                    self.assertEqual((row['sequence'], row['sector_macro'], row['x'], row['y'], row['z']),
                                     (sequence, sector, row['index'] + 16 * sequence, 5, 7))
                    self.assertEqual(row['generation'], grants[row['index']]['generation'])
                    self.assertEqual(row['real_velocity'], VELOCITY if sequence > 1 else None)

        await fly_round(1)
        await fly_round(2)
        self.assertEqual((self.service.accepted_samples, self.service.samples_with_velocity), (8, 4))
        file_writers = []
        for link in winners:
            _, writer = await asyncio.open_connection('127.0.0.1', link[3])
            self.addCleanup(writer.close)
            file_writers.append(writer)

        def all_file_sockets_open():
            with files.lock:
                return len(files._handlers) == 4

        await drive_control(all_file_sockets_open)
        probe = await connect()
        await drive_control(lambda: len(control._peers) == 5)
        rejected_port, rejected_file_port, _ = await self.link_ports()

        def request_fifth_offer():
            with socket.create_connection(('127.0.0.1', rejected_port), timeout=2) as conn:
                client = ExperimentalRemoteLoadClient(conn, enabled=True, file_host='127.0.0.1',
                    file_port=rejected_file_port, file_token=files.token, file_slot=1,
                    deadline=time.monotonic() + 2)
                return client.request_offer()

        fifth = asyncio.create_task(asyncio.to_thread(request_fifth_offer))
        await drive_control(fifth.done)
        with self.assertRaisesRegex(SessionFull, '^Session Full$'):
            await fifth
        self.assertEqual(world.session.state, 'running')
        self.assertIsNone(world.session.pending)
        await probe[0]()
        for writer in file_writers:
            writer.close()
            await writer.wait_closed()
        await drive_control(lambda: len(control._peers) == 4)

        departing = 100
        departed_client, _, _, _ = racers.pop(departing)
        self.clients.remove(departed_client)
        departed_link, departed_offer = seats[departing]
        await departed_link[0]()  # Control EOF revokes motion without closing surviving clients.
        retired = (departing, grants[departing]['generation'])
        await drive_control(lambda: departed_offer.connection_handle not in self.service._grants
            and all(retired in ends for _, _, _, ends in racers.values()))
        self.assertEqual((world.session.state, len(world.session.ready_players)), ('running', 3))
        self.assertIsNone(world.session.pending)
        await fly_round(3)
        self.assertEqual((self.service.accepted_samples, self.service.samples_with_velocity), (11, 7))

        async def reserve_replacement():
            link = await connect()
            self.assertEqual(await link[1](offer_request()), {'version': 1, 'kind': 'not_ready'})
            self.assertEqual(world.session.pending.operation, 'pause')
            host.tick()
            host.tick()
            reply = await link[1](offer_request())
            bound = decode_bound_offer(json.dumps(reply).encode())
            self.assertEqual((await choose(link, bound.offer, departing))['kind'], 'company_ship_chosen')
            self.assertNotEqual(bound.offer.checkpoint_id, departed_offer.checkpoint_id)
            return link, bound

        abandoned, abandoned_bound = await reserve_replacement()
        abandoned_offer = abandoned_bound.offer
        self.assertIn(abandoned_offer.name, files.offered)
        confirmed = store.latest_confirmed()
        self.assertEqual(confirmed.checkpoint_id, abandoned_offer.checkpoint_id)
        survivors = world.session.ready_players
        self.assertEqual(len(survivors), 3)
        self.assertNotIn(abandoned_offer.connection_handle, self.service._grants)

        await abandoned[0]()  # Full control EOF while the fourth pilot still has a pending load.
        await drive_control(lambda: len(world.session.players) == 3)
        self.assertNotIn(abandoned_offer.name, files.offered)
        self.assertEqual(world.session.ready_players, survivors)
        self.assertEqual(world.session.pending.operation, 'resume')
        world._participants.resume.reset_mock()
        with patch.object(engine, 'resume'):
            host.tick()
        self.assertEqual(world.session.state, 'running')
        self.assertIsNone(world.session.pending)
        self.assertEqual(store.latest_confirmed(), confirmed)
        world._participants.resume.assert_called_once_with(tuple(handle for handle, _ in survivors))

        replacement, replacement_bound = await reserve_replacement()
        replacement_offer = replacement_bound.offer
        self.assertNotEqual(replacement_offer.name, abandoned_offer.name)
        await download(replacement, replacement_bound, root / 'download-replacement')
        replacement_grant = await admit(replacement, replacement_offer)
        self.assertEqual(replacement_grant['index'], departing)
        self.assertNotEqual(replacement_grant['generation'], grants[departing]['generation'])
        self.assertEqual(len(world.session.ready_players), 4)
