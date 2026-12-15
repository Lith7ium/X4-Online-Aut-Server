"""Real pinned TLS and Company admissions with a synthetic damage adapter."""
import asyncio
from contextlib import ExitStack, contextmanager
import json
import hashlib
import socket
from pathlib import Path
import ssl
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from authority.company_combat_client import CompanyCombatClient
from authority.company_combat_frames import MAX_BATCH, encode_frame
from authority.company_combat_service import CompanyCombatService, NpcShieldTrial, derive_combat_ticket
from authority.company_combat_source import CompanyCombatSender, menu_combat_available
from authority.company_cockpit_health import CompanyCockpitHealthBridge
from authority.company_motion_client import CompanyMotionClient
from authority.company_motion_service import CompanyMotionService
from authority.company_motion_source import CompanyMotionSource
from authority.experimental_tls_tunnel import create_server_context, start_client, start_server
from test_authority_company_gun_pvp import replay_gun_pvp
from test_authority_tls_tunnel_integration import TEST_CERTIFICATE, TEST_PRIVATE_KEY, listening_socket

_KEY = b'c' * 32
_EPOCH = 'b' * 32


class CompanyCombatTLSTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.motion = CompanyMotionService()
        self.addCleanup(self.motion.close)
        self.combat = CompanyCombatService(self.motion.current_combat_grant, self.apply)
        self.addCleanup(self.combat.close)
        self.health = {1074: (30, 3600), 1700: (80, 2000)}
        self.calls = []
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        certificate, private_key = (Path(directory.name) / name for name in ('cert.pem', 'key.pem'))
        certificate.write_text(TEST_CERTIFICATE, encoding='ascii')
        private_key.write_text(TEST_PRIVATE_KEY, encoding='ascii')
        self.context = create_server_context(certificate, private_key)
        self.fingerprint = hashlib.sha256(ssl.PEM_cert_to_DER_cert(TEST_CERTIFICATE)).hexdigest()

    def apply(self, binding, target, amount):
        self.calls.append((binding[2], target, amount))
        shield, hull = self.health[target]
        self.health[target] = max(shield - amount, 0), hull - max(amount - shield, 0)
        return self.health[target]

    @staticmethod
    async def echo(reader, writer):
        try:
            writer.write(b'control:' + await reader.readline())
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    def listener(self):
        result = listening_socket()
        self.addCleanup(result.close)
        return result

    async def start(self, *, combat_enabled):
        backend = await asyncio.start_server(self.echo, '127.0.0.1', 0)
        self.addAsyncCleanup(backend.wait_closed)
        self.addAsyncCleanup(backend.close)
        public = self.listener()
        self.public_port = public.getsockname()[1]
        gateway = await start_server(
            listener=public, ssl_context=self.context, shared_key=_KEY,
            control_port=backend.sockets[0].getsockname()[1], file_port=self.listener().getsockname()[1],
            motion_port=self.motion.port, combat_port=self.combat.port if combat_enabled else None,
            max_connections=1, idle_timeout=15,
        )
        self.addAsyncCleanup(gateway.close)

    async def link(self, *, max_combat_connections=2, motion_listener=None):
        control, files, combat = (self.listener() for _ in range(3))
        ports = control.getsockname()[1], combat.getsockname()[1]
        tunnel = await start_client(
            control_listener=control, file_listener=files, combat_listener=combat, motion_listener=motion_listener,
            server_host='127.0.0.1', server_port=self.public_port, server_fingerprint=self.fingerprint,
            shared_key=_KEY, max_combat_connections=max_combat_connections, idle_timeout=15,
        )
        self.addAsyncCleanup(tunnel.close)
        return ports

    def grant(self, handle, index):
        return self.motion.admit(handle, f'{handle:032x}', index, 'sector_a', 'a' * 32, _EPOCH)

    async def drive(self, exchange):
        task = asyncio.ensure_future(exchange)
        try:
            async with asyncio.timeout(4):
                while not task.done():
                    self.motion.poll()
                    self.combat.poll()
                    await asyncio.sleep(.003)
                return await task
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    @staticmethod
    async def raw_exchange(port, message):
        reader, writer = await asyncio.open_connection('127.0.0.1', port)
        try:
            writer.write(message)
            await writer.drain()
            return await reader.readline()
        finally:
            writer.close()
            await writer.wait_closed()

    async def hit(self, client, sequence, target=1074, amount=26):
        result = await self.drive(asyncio.to_thread(
            client.exchange, [dict(id=sequence, target_index=target, amount=amount)], timeout=2,
        ))
        self.assertEqual(result[0]['status'], 'confirmed')
        return result[0]

    async def wait_for_sender(self, sender, impact_id):
        async def confirmed():
            while sender._last_confirmed_receipt is None or sender._last_confirmed_receipt['id'] < impact_id:
                if not sender._thread.is_alive():
                    self.fail('combat sender stopped before confirming its contacts')
                await asyncio.sleep(.003)
        await self.drive(confirmed())

    async def test_menu_entrypoints_send_only_current_join_over_authenticated_combat(self):
        import authority_linux_menu_sessions as linux
        import authority_windows_menu_client as windows
        from authority.multiplayer_menu import MenuCancelled

        await self.start(combat_enabled=True)
        settings = dict(server_host='127.0.0.1', server_port=self.public_port,
                        server_fingerprint=self.fingerprint, shared_key=_KEY)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / 'engine.log'
            path.write_bytes(b'engine startup\n')
            linux_log = linux._MenuLog(path)
            linux_log.read()
            workspace = Mock(run_directory=root, save_dir=root, profile_id=45850, log_path=path,
                             log_identity=linux_log.identity, read_log=linux_log.read, guard=lambda: True)
            workspace.menu_descriptor_temp_directory.return_value = root
            process = Mock(is_running=lambda: True)
            menu = Mock(nonce='f' * 32)
            bound = SimpleNamespace(offer=SimpleNamespace(world_epoch='a' * 32, checkpoint_id='fixture',
                                                        sha256='d' * 64, size=1))

            for generation, entrypoint, target in ((1, linux, 1074), (2, windows, 1700)):
                with self.subTest(entrypoint=entrypoint.__name__):
                    _, port = await self.link(max_combat_connections=1)
                    grant = self.grant(generation, 1073)
                    owner = Mock(motion_port=1234, combat_port=port, ship_motion_credential=grant)
                    owner.request_offer.return_value = bound
                    rows = (f'[=ERROR=] 1.0 [X4LAN] AUTH_COMPANY_GUN_STATUS armed|{_EPOCH}|1073\n'
                            f'[=ERROR=] 1.1 [X4LAN] AUTH_COMPANY_GUN {_EPOCH}|1073|{target}|1\n')
                    sender_stats = []
                    real_attach = entrypoint.attach_menu_combat

                    @contextmanager
                    def connect(**options):
                        self.assertTrue(options['combat_enabled'])
                        yield owner

                    def stage(*_args, **options):
                        self.assertTrue(options['combat_enabled'])
                        if entrypoint is windows:
                            self.assertEqual(options['descriptor_temp_dir'], root)
                        options['motion_source'].configure(_EPOCH, 1073)
                        options['before_publish']()
                        with path.open('a', encoding='ascii') as file:
                            file.write(rows)
                        return SimpleNamespace(registry_status=('ready', _EPOCH), registry_nonce='e' * 32,
                                               cockpit_health_overlay=object())

                    def attach(*args, **kwargs):
                        sender = real_attach(*args, **kwargs)

                        class ObservedSender:
                            def close(self):
                                stats = sender.close()
                                sender_stats.append(stats)
                                return stats
                        session.sender = sender
                        return ObservedSender()

                    session = Mock()
                    session.start.return_value = True
                    session.company_seat_status = 'controlled'

                    def observed_session(_owner, _bound, controller, **_options):
                        session.close.side_effect = controller.close
                        return session

                    wait_until = time.monotonic() + 2

                    def poll(*_args, **_kwargs):
                        if session.sender._last_confirmed_receipt is not None:
                            raise MenuCancelled()
                        if time.monotonic() >= wait_until:
                            raise AssertionError("lacking Company combat receipt")
                        time.sleep(.005)

                    def join():
                        with ExitStack() as patches:
                            for name, options in (
                                ('client_connection', dict(new=connect)),
                                ('reserve_company_ship', dict(return_value=1073)),
                                ('ObservedClientSession', dict(side_effect=observed_session)),
                                ('poll_menu_flight', dict(side_effect=poll)),
                                ('attach_menu_motion', {}),
                                ('attach_menu_combat', dict(side_effect=attach)),
                            ):
                                patches.enter_context(patch.object(entrypoint, name, **options))
                            if entrypoint is linux:
                                patches.enter_context(patch.object(linux.same_process, 'stage_session', side_effect=stage))
                                patches.enter_context(patch.object(linux.same_process, 'clear_session'))
                                patches.enter_context(patch.object(linux.same_process, 'clear_cockpit_health'))
                                args = SimpleNamespace(timeout=3, keepalive_interval=1)
                                stats = dict(server_resume_confirmations=0, admitted_sessions=0)
                                with self.assertRaises(MenuCancelled):
                                    linux._attempt(args, menu, generation, settings, root, root/'save', root,
                                        linux_log.read, lambda: True, Mock(), stats, Mock(), True, True,
                                        combat_requested=True, log=linux_log)
                            else:
                                patches.enter_context(patch.object(windows, 'WindowsMotionPeer'))
                                patches.enter_context(patch.object(windows, 'stage_session', side_effect=stage))
                                self.assertTrue(windows._join(workspace, process, menu, generation, settings,
                                    root, 3, 1, None, cockpit_radar_playback=True, combat_requested=True))

                    await self.drive(asyncio.to_thread(join))
                    self.assertEqual(len(sender_stats), 1)
                    self.assertIsNone(sender_stats[0]['failure'])
                    self.assertEqual(sender_stats[0]['confirmed'], 1)
                    self.assertEqual(sender_stats[0]['last_confirmed_receipt']['target_index'], target)
                    self.motion.revoke(generation)
        self.assertEqual(self.calls, [(1073, 1074, 26), (1073, 1700, 26)])

    async def test_two_pilots_hit_one_target_with_stock_pulse_and_bolt_guns(self):
        await self.start(combat_enabled=True)
        pulse = '|weapon_gen_s_laser_01_mk1_macro'
        with tempfile.TemporaryDirectory() as directory, ExitStack() as owned:
            for handle, pilot, weapons, expected in (
                (1, 1073, (pulse, ''), (2, 18, 2000)),
                (2, 1074, (pulse,), (3, 0, 1982)),
            ):
                _, port = await self.link(max_combat_connections=1)
                grant = self.grant(handle, pilot)
                path = Path(directory) / f'pilot-{pilot}.log'
                rows = [f'[=ERROR=] 1.0 [X4LAN] AUTH_COMPANY_GUN_STATUS armed|{_EPOCH}|{pilot}']
                for sequence, weapon in enumerate(weapons, 1):
                    rows.append(f'[=ERROR=] 1.1 [X4LAN] AUTH_COMPANY_GUN {_EPOCH}|{pilot}|1700|{sequence}{weapon}')
                path.write_text('\n'.join(rows) + '\n', encoding='ascii')
                identity = path.stat()
                sender = CompanyCombatSender(path, port, grant, epoch=_EPOCH, index=pilot,
                                             log_identity=(identity.st_dev, identity.st_ino))
                owned.callback(sender.close)
                await self.wait_for_sender(sender, len(weapons))
                receipt = sender._last_confirmed_receipt
                self.assertEqual((receipt['order'], receipt['shield'], receipt['hull']), expected)
        self.assertEqual(self.calls, [(1073, 1700, 36), (1073, 1700, 26), (1074, 1700, 36)])

    async def test_shared_npc_aim_and_overlapping_pilot_salvos_keep_separate_receipts(self):
        from authority.company_npc_measurement import REGISTRY_EPOCH, SECTOR

        def apply_shield_hits(binding, hits):
            return tuple(self.apply(binding, *impact) for impact in hits)

        self.combat.close()
        self.health[943] = (5750, 6400)
        self.combat = CompanyCombatService(
            self.motion.current_combat_grant, self.apply, apply_impacts=apply_shield_hits,
            npc_shield_trial=NpcShieldTrial(943, lambda binding, target: (binding, target),
                                            apply_shield_hits, apply_shield_hits, independent_shooters=True))
        self.addCleanup(self.combat.close)
        await self.start(combat_enabled=True)
        self.motion.set_running(True)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        pilots = {}

        def log_event(pilot, event, details):
            with pilots[pilot][0].open('a', encoding='ascii') as stream:
                stream.write(f'[=ERROR=] 5.2 [X4LAN] AUTH_{event} {REGISTRY_EPOCH}|{pilot}|943|{details}\n')

        async def until(condition):
            while not condition():
                await asyncio.sleep(.003)

        for handle, index in enumerate((1073, 1074), start=1):
            grant = self.motion.admit(handle, f'{handle:032x}', index, SECTOR, 'a' * 32, REGISTRY_EPOCH)
            _, port = await self.link()
            log = Path(directory.name) / f'{index}.log'
            log.write_text(f'[=ERROR=] 5.0 [X4LAN] AUTH_COMPANY_GUN_STATUS armed|{REGISTRY_EPOCH}|{index}\n',
                           encoding='ascii')
            info = log.stat()
            sender = CompanyCombatSender(log, port, grant, epoch=REGISTRY_EPOCH, index=index,
                log_identity=(info.st_dev, info.st_ino), pvp_shield_burst=True, npc_shield_target=943,
                sync_npc_shooter=True)
            self.addCleanup(sender.close)
            pilots[index] = log, sender.npc_receipt_reader(grant, 943)
            log_event(index, 'NPC_AIM', '1')

        # Both can fire and miss. No direct or inferred damage follows an aim alone.
        await self.drive(until(lambda: self.combat.damage_push_stats().get('npc_aim_reports') == 2))
        self.assertEqual(self.calls, [])
        for index in pilots:
            log_event(index, 'NPC_AIM', '2')
            log_event(index, 'COMPANY_GUN', '1')
        await self.drive(until(lambda: all(progress() == 1 for _, progress in pilots.values())))
        for index, extras in ((1073, 16), (1074, 17)):
            log_event(index, 'COMPANY_GUN_PVP_BURST', f'1|{extras}')
        await self.drive(until(lambda: [progress() for _, progress in pilots.values()] == [17, 18]))
        self.assertEqual(self.combat.damage_push_stats()['npc_aim_reports'], 4)
        self.assertCountEqual(self.calls, [(1073, 943, 26)] * 17 + [(1074, 943, 26)] * 18)
        self.assertEqual(self.health[943], (4840, 6400))

    async def test_shooting_observer_requires_new_capture_after_his_combat_receipt(self):
        from authority.company_motion_reconnect import ReconnectingCompanyMotionClient
        from authority.company_npc_measurement import REGISTRY_EPOCH, SECTOR

        await self.start(combat_enabled=True)
        self.motion.set_running(True)
        self.health[943] = (5750, 6400)
        target = self.motion.register_npc_source(REGISTRY_EPOCH, 943, 'MFQ-419', reservation_guard=lambda: True)
        grant = self.motion.admit(1, '1' * 32, 1073, SECTOR, 'a' * 32, REGISTRY_EPOCH)
        listener = self.listener()
        _, combat_port = await self.link(motion_listener=listener)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        log = Path(directory.name) / 'gun.log'
        log.write_text(f'[=ERROR=] 1.0 [X4LAN] AUTH_COMPANY_GUN_STATUS armed|{REGISTRY_EPOCH}|1073\n',
                       encoding='ascii')
        info = log.stat()
        sender = CompanyCombatSender(log, combat_port, grant, epoch=REGISTRY_EPOCH, index=1073,
            log_identity=(info.st_dev, info.st_ino), pvp_shield_burst=True, npc_shield_target=943, sync_npc_shooter=True)
        self.addCleanup(sender.close)
        source = CompanyMotionSource(observed_npc=(943, 'MFQ-419'), observe_npc_health=True, sync_npc_shooter=True)
        self.addCleanup(source.close)
        settings = source.configure(REGISTRY_EPOCH, 1073, operational_bits='1' * 1073)
        overlay = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(overlay.close)
        overlay.bind(('127.0.0.1', 0))
        overlay.setblocking(False)
        destination = ('127.0.0.1', settings['port'])
        prefix = f'C|{settings["lease"]}|{settings["generation"]}|'.encode('ascii')
        client = ReconnectingCompanyMotionClient.observing(listener.getsockname()[1], grant, source,
            lambda address: address == overlay.getsockname(), npc_shooter=sender)
        self.addCleanup(client.close)

        async def next_packet(kind):
            async def receive():
                while True:
                    client.poll()
                    try:
                        raw = overlay.recv(768)
                    except BlockingIOError:
                        await asyncio.sleep(.002)
                        continue
                    self.assertTrue(raw.startswith(prefix))
                    fields = raw[len(prefix):].decode('ascii').split('|')
                    if fields[0] == 'ROSTER' and kind != 'ROSTER':
                        continue
                    self.assertEqual(fields[0], kind)
                    return fields
            return await self.drive(receive())

        async def publish(sequence, shield, capture):
            sample = dict(version=3, epoch=target.epoch, index=943, generation=target.generation,
                          sequence=sequence, sector_macro=SECTOR, source_time=sequence / 2,
                          capture_time=capture, x=0., y=0., z=0., real_velocity=None)
            health = dict(shield=shield, shieldmax=5750, hull=6400, hullmax=6400)
            self.assertTrue(self.motion.publish_npc_sample(target, sample, health=health))
            row = await next_packet('REMOTE')
            seen = '|'.join(('SEENHP', *row[1:8], '0x301', 'MFQ-419', *row[8:16], '5700', '5750', '6400', '6400'))
            overlay.sendto(prefix + seen.encode(), destination)

        overlay.sendto(prefix + f'VIEW|cockpit|1|{REGISTRY_EPOCH}|{SECTOR}|943|0x301|MFQ-419'.encode(), destination)
        async def wait_for_view(revision):
            while not any(peer.view_id == revision for peer in self.motion._peers.values()):
                client.poll()
                await asyncio.sleep(.002)
        await self.drive(wait_for_view(1))
        roster = await next_packet('ROSTER')
        self.assertEqual(roster[1:], [REGISTRY_EPOCH, '1'])
        old_capture = time.monotonic()
        with log.open('a', encoding='ascii') as stream:
            stream.write(f'[=ERROR=] 1.5 [X4LAN] AUTH_COMPANY_GUN {REGISTRY_EPOCH}|1073|943|1\n')
        await self.wait_for_sender(sender, 1)
        await publish(1, 5750, old_capture)
        await next_packet('END')
        await self.drive(wait_for_view(2))
        await publish(2, 5724, time.monotonic())
        offer = await next_packet('NPC_SHIELD')
        self.assertEqual(offer[8:], ['5724', '5750', '6400', '6400', '1'])
        self.assertEqual(self.calls, [(1073, 943, 26)])

    async def test_direct_hits_and_shared_npc_readback_use_distinct_tls_streams(self):
        await self.start(combat_enabled=True)
        self.motion.set_running(True)
        target = self.motion.register_npc_source(_EPOCH, 1700, 'NPC-700', reservation_guard=lambda: True)
        pilots, observers, sources = [], [], []
        for handle, index in enumerate((1073, 1074), start=1):
            listener = self.listener()
            motion_port = listener.getsockname()[1]
            _, port = await self.link(motion_listener=listener)
            grant = self.grant(handle, index)
            pilot = CompanyCombatClient(port, grant)
            self.addCleanup(pilot.close)
            pilots.append(pilot)
            source = CompanyMotionSource(observed_npc=(1700, 'NPC-700'), observe_npc_health=True)
            self.addCleanup(source.close)
            source.configure(_EPOCH, index, operational_bits='1' * 1700)
            sources.append(source)
            source.observe(lambda _: False)
            observer = CompanyMotionClient(motion_port, grant, source, lambda _: False,
                                           on_snapshot=lambda _: None, on_end=lambda *_: None)
            self.addCleanup(observer.close)
            observers.append(observer)

        async def wait_for_views(condition):
            async with asyncio.timeout(4):
                while not condition():
                    self.motion.poll()
                    for observer in observers:
                        observer.poll()
                    await asyncio.sleep(.003)

        await wait_for_views(lambda: all(observer._running for observer in observers))
        for observer in observers:
            observer.set_view('sector_a', [1700])
        first = await self.hit(pilots[0], 1, target=1700)
        second = await self.hit(pilots[1], 1, target=1700)
        self.assertEqual(await self.hit(pilots[0], 1, target=1700), first)
        self.assertEqual((first['shield'], second['shield']), (54, 28))
        self.assertEqual(self.calls, [(1073, 1700, 26), (1074, 1700, 26)])
        self.assertTrue(all(source.observer_stats()['npc_health_samples'] == 0 for source in sources))

        # A separate world sample, never the retry receipt, drives both observers.
        shield, hull = self.health[1700]
        sample = dict(version=3, epoch=target.epoch, index=target.index, generation=target.generation,
                      sequence=1, sector_macro='sector_a', source_time=1., capture_time=time.monotonic(),
                      x=0., y=0., z=0., real_velocity=None)
        health = dict(shield=shield, shieldmax=80, hull=hull, hullmax=2000)
        self.assertTrue(self.motion.publish_npc_sample(target, sample, health=health))
        await wait_for_views(lambda: all(source.observer_stats()['npc_health_samples'] for source in sources))
        for source in sources:
            reading = source.observer_stats()['last_received_npc_health']
            self.assertEqual((reading['index'], reading['shield'], reading['hull']), (1700, 28, 2000))
            self.assertEqual(reading['generation'], target.generation)

    async def test_two_reporters_over_one_public_port_with_retry_and_revocation(self):
        await self.start(combat_enabled=True)
        control, first_port = await self.link()
        _, second_port = await self.link()
        self.assertNotIn(self.public_port, (self.motion.port, self.combat.port))
        first_grant, second_grant = self.grant(1, 1073), self.grant(2, 943)
        first = CompanyCombatClient(first_port, first_grant)
        second = CompanyCombatClient(second_port, second_grant)
        self.addCleanup(first.close)
        self.addCleanup(second.close)

        self.assertEqual(await self.drive(self.raw_exchange(control, b'ready\n')), b'control:ready\n')
        self.assertIsNone(self.motion.current_combat_grant(first_grant['ticket']))
        self.assertEqual(self.motion.current_combat_grant(derive_combat_ticket(first_grant['ticket'])),
                         (first_grant['generation'], _EPOCH, 1073))
        wrong_domain = encode_frame(dict(kind='combat_impacts', ticket=first_grant['ticket'],
                                         generation=first_grant['generation'], registry_epoch=_EPOCH,
                                         shooter_index=1073, impacts=[dict(id=1, target_index=1074, amount=26)]))
        self.assertEqual(await self.drive(self.raw_exchange(first_port, wrong_domain)), b'')
        self.assertFalse(self.calls)

        original = await self.hit(first, 1)
        following = await self.hit(second, 1)
        self.assertEqual((original['order'], original['shield'], original['hull']), (1, 4, 3600))
        self.assertEqual((following['order'], following['shield'], following['hull']), (2, 0, 3578))
        first.close()
        self.assertEqual(await self.hit(first, 1), original)
        self.assertEqual(self.health[1074], (0, 3578))

        self.motion.revoke(1)
        replacement = self.grant(3, 1073)
        self.assertNotEqual(replacement['generation'], first_grant['generation'])
        with self.assertRaises(ConnectionError):
            await self.hit(first, 1)
        remaining = await self.hit(second, 2, target=1700, amount=10)
        self.assertEqual((remaining['order'], remaining['shield'], remaining['hull']), (3, 70, 2000))
        self.assertEqual(self.calls, [(1073, 1074, 26), (943, 1074, 26), (943, 1700, 10)])
        self.assertEqual(await self.drive(self.raw_exchange(control, b'alive\n')), b'control:alive\n')

    async def test_complete_burst_recovers_after_three_lost_tls_receipts(self):
        await self.start(combat_enabled=True)
        burst_size = 47  # The recorded cockpit burst spans two protocol batches.
        self.assertLess(MAX_BATCH, burst_size)
        self.assertLessEqual(burst_size, 2 * MAX_BATCH)
        _, port = await self.link(max_combat_connections=1)
        grant = self.grant(1, 1073)
        binding = grant['generation'], _EPOCH, 1073
        ticket = derive_combat_ticket(grant['ticket'])
        closed_peers, delivery_attempts, received = [], [], []
        original_reply = self.combat._queue_reply
        original_exchange = CompanyCombatClient.exchange

        def drop_first_three_replies(peer, kind, **fields):
            self.assertEqual(kind, 'combat_receipts')
            receipts = tuple(row.copy() for row in fields['receipts'])
            delivery_attempts.append(receipts)
            if len(delivery_attempts) <= 3:
                # The real service settled the batch and formed its receipt.
                # Close this backend TCP stream before emitting any reply bytes.
                self.assertEqual(len(self.calls), MAX_BATCH)
                self.assertEqual(peer.binding, binding)
                peer.connection.shutdown(socket.SHUT_RDWR)
                self.combat._drop(peer)
                closed_peers.append(peer)
                return
            original_reply(peer, kind, **fields)

        def record_received(client, impacts, **kwargs):
            receipts = original_exchange(client, impacts, **kwargs)
            received.extend(receipts)
            return receipts

        with tempfile.TemporaryDirectory() as directory, ExitStack() as owned:
            owned.enter_context(patch.object(self.combat, '_queue_reply', drop_first_three_replies))
            owned.enter_context(patch.object(CompanyCombatClient, 'exchange', record_received))
            owned.enter_context(patch('authority.company_combat_source._INITIAL_RECONNECT_DELAY', .025))
            path = Path(directory) / 'engine.log'
            status = f'[=ERROR=] 1.0 [X4LAN] AUTH_COMPANY_GUN_STATUS armed|{_EPOCH}|1073\n'

            def contact(index):
                return f'[=ERROR=] 1.1 [X4LAN] AUTH_COMPANY_GUN {_EPOCH}|1073|1074|{index}\n'

            path.write_text(status + ''.join(contact(i) for i in range(1, burst_size + 1)))
            stat = path.stat()
            sender = CompanyCombatSender(path, port, grant, epoch=_EPOCH, index=1073,
                                         log_identity=(stat.st_dev, stat.st_ino))
            owned.callback(sender.close)
            await self.wait_for_sender(sender, burst_size)
            self.assertEqual(len(closed_peers), 3)
            self.assertEqual(len({id(peer) for peer in closed_peers}), 3)
            self.assertTrue(all(peer.connection.fileno() == -1 for peer in closed_peers))
            self.assertEqual(delivery_attempts, [tuple(received[:MAX_BATCH])] * 4 + [tuple(received[MAX_BATCH:])])
            self.assertEqual(self.motion.current_combat_grant(ticket), binding)

            with path.open('a') as log:
                log.write(contact(burst_size + 1))
            await self.wait_for_sender(sender, burst_size + 1)
            result = sender.close()

        total = burst_size + 1
        expected = [(hit_id, hit_id, max(0, 30 - 26 * hit_id), 3600 - max(0, 26 * hit_id - 30))
                    for hit_id in range(1, total + 1)]
        self.assertEqual([(row['id'], row['order'], row['shield'], row['hull']) for row in received], expected)
        self.assertEqual(self.calls, [(1073, 1074, 26)] * total)
        self.assertEqual(self.health[1074], expected[-1][2:])
        self.assertEqual((result['observed'], result['confirmed'], result['failure']), (total, total, None))
        self.assertEqual(result['observed_without_receipt'], 0)
        self.assertEqual(result['last_confirmed_receipt'], received[-1])
        self.assertEqual(self.motion.current_combat_grant(ticket), binding)

    async def test_archived_shooter_debits_cross_pinned_tls_once_after_lost_reply(self):
        # The local trace is native, but Lua receives a modeled close because the
        # recording has no terminal event. Server health writes use our model.
        self.combat.close()
        self.health = {1073: (2000, 3600), 1074: (2366, 3600), 1700: (80, 2000)}
        self.combat = CompanyCombatService(
            self.motion.current_combat_grant, self.apply,
            apply_impacts=lambda binding, hits: tuple(self.apply(binding, *hit) for hit in hits),
            pvp_burst_pair=self.motion.current_pvp_burst_pair,
        )
        self.addCleanup(self.combat.close)
        await self.start(combat_enabled=True)
        _, port = await self.link(max_combat_connections=1)
        self.motion.set_running(True)
        shooter = self.grant(1, 1073)
        victim = self.grant(2, 1074)
        other = self.grant(3, 1700)

        async def send_motion(reader, writer, message, reply_kind):
            writer.write(encode_frame(message))
            await writer.drain()

            async def reply():
                while raw := await reader.readline():
                    row = json.loads(raw)
                    if row['kind'] == reply_kind:
                        return row
                self.fail(f'motion stream ended without {reply_kind}')

            return await self.drive(reply())

        for grant in (shooter, victim, other):
            reader, writer = await asyncio.open_connection('127.0.0.1', self.motion.port)
            self.addAsyncCleanup(writer.wait_closed)
            self.addCleanup(writer.close)
            await send_motion(reader, writer, {'kind': 'bind_motion', 'ticket': grant['ticket']}, 'motion_bound')
            await send_motion(reader, writer, {'kind': 'motion_sample', 'window': self.motion.window, 'sample': {
                'version': 3, 'epoch': _EPOCH, 'generation': grant['generation'], 'index': grant['index'],
                'sequence': 1, 'source_time': 1., 'capture_time': 1., 'sector_macro': 'sector_a',
                'x': 10, 'y': 100, 'z': 0, 'real_velocity': None,
            }}, 'motion_sampled')

        original_reply = self.combat._queue_reply
        attempts = []

        def drop_first_inferred_receipt(peer, kind, **fields):
            receipts = tuple(row.copy() for row in fields['receipts'])
            if receipts[0].get('pvp_anchor') is not None:
                attempts.append(receipts)
                if len(attempts) == 1:
                    self.assertEqual(self.health[1074], (2132, 3600))
                    peer.connection.shutdown(socket.SHUT_RDWR)
                    self.combat._drop(peer)
                    return
            original_reply(peer, kind, **fields)

        rows = replay_gun_pvp(epoch=_EPOCH)
        log_rows = [f'[=ERROR=] 1.0 {row}\n' for row in rows]
        with tempfile.TemporaryDirectory() as directory, ExitStack() as owned:
            owned.enter_context(patch.object(self.combat, '_queue_reply', drop_first_inferred_receipt))
            owned.enter_context(patch('authority.company_combat_source._INITIAL_RECONNECT_DELAY', .025))
            path = Path(directory) / 'engine.log'
            path.write_text(''.join(log_rows[:2]), encoding='ascii')
            log_stat = path.stat()
            sender = CompanyCombatSender(path, port, shooter, epoch=_EPOCH, index=1073,
                                         log_identity=(log_stat.st_dev, log_stat.st_ino), pvp_shield_burst=True)
            owned.callback(sender.close)
            await self.wait_for_sender(sender, 1)
            self.assertEqual(self.health[1074], (2340, 3600))
            with path.open('a', encoding='ascii') as stream:
                stream.writelines(log_rows[2:])
            await self.wait_for_sender(sender, 9)
            result = sender.close()

        self.assertEqual(len(attempts), 2)
        self.assertEqual(attempts[0], attempts[1])
        self.assertEqual(
            [(row['id'], row['order'], row['pvp_anchor'], row['shield'], row['hull'], row['status'])
             for row in attempts[1]],
            [(index, index, 1, 2366 - 26 * index, 3600, 'confirmed') for index in range(2, 10)],
        )
        self.assertEqual(self.calls, [(1073, 1074, 26)] * 9)
        self.assertEqual(self.health, {1073: (2000, 3600), 1074: (2132, 3600), 1700: (80, 2000)})
        self.assertEqual((result['confirmed'], result['observed_without_receipt'], result['retries'], result['failure']),
                         (9, 0, 1, None))

    async def test_control_remains_available_when_combat_is_disabled(self):
        await self.start(combat_enabled=False)
        self.assertFalse(await menu_combat_available(dict(server_host='127.0.0.1',
            server_port=self.public_port, server_fingerprint=self.fingerprint, shared_key=_KEY)))
        control, combat = await self.link()
        client = CompanyCombatClient(combat, self.grant(1, 1073))
        self.addCleanup(client.close)
        with self.assertRaises(ConnectionError):
            await self.hit(client, 1)
        self.assertFalse(self.calls)
        self.assertEqual(await self.drive(self.raw_exchange(control, b'ordinary\n')), b'control:ordinary\n')

    async def test_victim_reads_fresh_health_before_and_after_reconnect(self):
        self.combat.close()
        reads = []

        def begin_read(binding):
            reads.append(binding[2])
            shield, hull = self.health[binding[2]]
            result = dict(shield=shield, maxshield=2366, hull=hull, maxhull=3600)
            return Mock(poll=Mock(side_effect=[None, result]))

        self.combat = CompanyCombatService(
            self.motion.current_combat_grant, self.apply, begin_health_read=begin_read,
            health_window=lambda binding: self.motion.window if self.motion.running else None)
        self.addCleanup(self.combat.close)
        await self.start(combat_enabled=True)
        _, attacker_port = await self.link()
        _, victim_port = await self.link()
        attacker = CompanyCombatClient(attacker_port, self.grant(1, 1073))
        victim_grant = self.grant(2, 1074)
        victim = CompanyCombatClient(victim_port, victim_grant)
        self.addCleanup(attacker.close)
        self.addCleanup(victim.close)
        self.motion.set_running(True)
        window = self.motion.window
        await self.hit(attacker, 1)
        first = await self.drive(asyncio.to_thread(victim.read_health, window, 1))
        self.assertEqual((first['shield'], first['hull'], first['revision']), (4, 3600, 1))
        self.assertIsNone(await self.drive(asyncio.to_thread(victim.read_health, window, 2, first['revision'])))
        await self.hit(attacker, 1)
        self.assertIsNone(await self.drive(asyncio.to_thread(victim.read_health, window, 3, first['revision'])))
        await self.hit(attacker, 2)
        hit_again = await self.drive(asyncio.to_thread(victim.read_health, window, 4, first['revision']))
        self.assertEqual((hit_again['shield'], hit_again['hull'], hit_again['revision']), (0, 3578, 2))

        victim.close()
        self.health[1074] = (120, 3550)  # Simulate regeneration and other game activity during a gap.
        resumed = await self.drive(asyncio.to_thread(victim.read_health, window, 5, hit_again['revision']))
        self.assertEqual(resumed, dict(shield=120, maxshield=2366, hull=3550, maxhull=3600, revision=2))
        self.motion.set_running(False)
        self.motion.set_running(True)
        self.assertIsNone(await self.drive(asyncio.to_thread(victim.read_health, window, 6)))
        current = self.motion.window
        second = await self.drive(asyncio.to_thread(victim.read_health, current, 7, resumed['revision']))
        self.assertEqual(second, resumed)
        self.motion.revoke(2)
        self.grant(3, 1074)
        with self.assertRaises(ConnectionError):
            await self.drive(asyncio.to_thread(victim.read_health, current, 8))
        self.assertEqual(reads, [1074] * 4)
        self.assertEqual(self.calls, [(1073, 1074, 26)] * 2)

    async def test_pinned_victim_displays_preview_while_shooter_waits_for_damage_receipt(self):
        baseline = dict(shield=100, maxshield=2366, hull=3600, maxhull=3600)
        confirmed = dict(baseline, shield=80)
        operation = Mock(poll=Mock(return_value=None), confirmed_health_by_target={1074: confirmed})
        final = dict(baseline, shield=31)
        burst = Mock(poll=Mock(return_value=None), confirmed_health_by_target={1074: final})
        self.combat.close()
        self.combat = CompanyCombatService(
            self.motion.current_combat_grant, lambda *_: operation, apply_impacts=lambda *_: burst,
            begin_health_read=lambda _: Mock(poll=Mock(return_value=baseline)),
            health_window=lambda _: 1, pvp_burst_pair=lambda *_: (1073, 1074),
            paired_shield_session=lambda: True, shield_preview_trial=True)
        self.addCleanup(self.combat.close)
        await self.start(combat_enabled=True)
        _, shooter_port = await self.link()
        _, victim_port = await self.link()
        shooter = CompanyCombatClient(shooter_port, self.grant(1, 1073))
        grant = self.grant(2, 1074)
        bridge = CompanyCockpitHealthBridge((grant['generation'], grant['epoch'], grant['index']),
                                           clock=time.monotonic, shield_preview_trial=True)
        victim = CompanyCombatClient(victim_port, grant, health_bridge=bridge)
        self.addCleanup(victim.close)
        self.addCleanup(shooter.close)
        bridge.on_clock(1, True)
        bridge.on_sample(dict(sequence=1, capture_time=time.monotonic()))
        request = bridge.take_request()
        reply = await self.drive(asyncio.to_thread(victim.read_health, *request))
        self.assertTrue(bridge.accept_reply(*request[:2], reply))
        frames = []
        bridge.deliver(lambda frame: frames.append(frame) is None)

        def native_receipt(frame):
            fields = frame.split('|')
            self.assertEqual(fields[0], 'HEALTH')
            bridge.native_result(['HEALTH_RESULT', *fields[2:7], 'confirmed', *fields[9:13]])

        native_receipt(frames[-1])
        frames.clear()
        shooter_task = asyncio.create_task(asyncio.to_thread(shooter.exchange, [
            dict(id=1, target_index=1074, amount=26)], timeout=2))

        async def next_cockpit_frame():
            while not frames:
                victim.poll_updates()
                bridge.deliver(lambda frame: frames.append(frame) is None)
                await asyncio.sleep(.003)
            return frames.pop(0)

        try:
            preview = await self.drive(next_cockpit_frame())
            self.assertEqual(preview.split('|')[0], 'SHIELD_PREVIEW')
            self.assertEqual(preview.split('|')[-2:], ['74', '2366'])
            self.assertFalse(shooter_task.done())
            self.assertEqual(bridge.stats()['last_confirmed_readback']['cockpit']['shield'], 100)
        finally:
            operation.poll.return_value = (80, 3600)
            receipts = await self.drive(shooter_task)
        self.assertEqual(receipts[0]['status'], 'confirmed')
        native_receipt(await self.drive(next_cockpit_frame()))
        self.assertEqual(bridge.stats()['last_confirmed_readback']['cockpit'], confirmed)

        # A follow-up group uses the actual 80 read back, never the estimate of 74.
        tail = [dict(id=i, target_index=1074, amount=26, pvp_anchor=1) for i in (2, 3)]
        shooter_task = asyncio.create_task(asyncio.to_thread(shooter.exchange, tail, timeout=2))
        try:
            preview = await self.drive(next_cockpit_frame())
            if preview.startswith('SHIELD_PREVIEW_CLEAR|'):
                preview = await self.drive(next_cockpit_frame())
            self.assertEqual(preview.split('|')[0], 'SHIELD_PREVIEW')
            self.assertEqual(preview.split('|')[-4:], ['28', '2366', '1', '2'])
            self.assertFalse(shooter_task.done())
            self.assertEqual(bridge.stats()['last_confirmed_readback']['cockpit'], confirmed)
        finally:
            burst.poll.return_value = ((54, 3600), (31, 3600))
            receipts = await self.drive(shooter_task)
        self.assertEqual([r['order'] for r in receipts], [2, 3])
        clear = await self.drive(next_cockpit_frame())
        self.assertTrue(clear.startswith('SHIELD_PREVIEW_CLEAR|'))
        native_receipt(await self.drive(next_cockpit_frame()))
        self.assertEqual(bridge.stats()['last_confirmed_readback']['cockpit'], final)

    async def test_connected_cockpit_refreshes_native_damage_without_a_player_hit(self):
        self.combat.close()
        native_health = dict(shield=100, maxshield=2366, hull=3600, maxhull=3600)
        native_operation = Mock()
        read = Mock(return_value=native_operation)
        self.combat = CompanyCombatService(self.motion.current_combat_grant, self.apply,
                                           begin_health_read=read, health_window=lambda binding: 1)
        self.addCleanup(self.combat.close)
        await self.start(combat_enabled=True)
        _, port = await self.link()
        grant = self.grant(1, 1074)
        client = CompanyCombatClient(port, grant)
        self.addCleanup(client.close)
        now = 100.0
        binding = grant['generation'], grant['epoch'], grant['index']
        bridge = CompanyCockpitHealthBridge(binding, clock=lambda: now)
        bridge.on_clock(1, True)

        for sequence in range(1, 13):
            now = 99.0 + sequence
            native_operation.poll.side_effect = (
                OSError('native read unavailable') if sequence == 6 else native_health.copy
            )
            if sequence == 2:
                native_health['shield'] = 74  # Damage in server X4 alone.
            if sequence == 8:
                native_health['shield'] = 88  # Native regeneration, still revision zero.
            bridge.on_sample(dict(sequence=sequence, capture_time=now))
            request = bridge.take_request()
            reply = await self.drive(asyncio.to_thread(client.read_health, *request))
            if sequence not in (1, 7, 12):
                self.assertIsNone(reply)
                bridge.accept_reply(1, sequence, reply)
                continue
            self.assertEqual(reply, dict(native_health, revision=0))
            self.assertTrue(bridge.accept_reply(1, sequence, reply))
            frames = []
            bridge.deliver(lambda frame: frames.append(frame) is None)
            fields = frames[-1].split('|')
            self.assertEqual(fields[0], 'HEALTH')
            bridge.native_result(['HEALTH_RESULT', *fields[2:7], 'confirmed', *fields[9:13]])
            confirmed = bridge.stats()['last_confirmed_readback']
            self.assertEqual((confirmed['sequence'], confirmed['cockpit']), (sequence, native_health))
        decrease = bridge.stats()['last_confirmed_decrease']
        self.assertEqual([(read['sequence'], read['revision'], read['server']['shield'], read['cockpit']['shield'])
                          for read in (decrease['before'], decrease['after'])], [(1, 0, 100, 100), (7, 0, 74, 74)])
        self.assertEqual(read.call_count, 4)
        self.assertEqual(self.combat.health_read_stats()['unavailable'], 1)
        self.assertEqual(self.calls, [])

    @patch('authority.company_cockpit_health._NATIVE_REFRESH_INTERVAL', 1)
    async def test_pinned_sender_can_fire_while_its_own_health_renewal_is_still_running(self):
        baseline = dict(shield=100, maxshield=2366, hull=3600, maxhull=3600)
        renewal = Mock(poll=Mock(return_value=None))
        read = Mock(side_effect=[Mock(poll=Mock(return_value=baseline)), renewal])
        self.combat.close()
        self.combat = CompanyCombatService(
            self.motion.current_combat_grant, self.apply, begin_health_read=read, health_window=lambda _: 1,
            pvp_burst_pair=lambda *_: (1073, 1074))
        self.addCleanup(self.combat.close)
        await self.start(combat_enabled=True)
        _, port = await self.link(max_combat_connections=1)
        grant = self.grant(1, 1073)
        self.grant(2, 1074)
        now = 10
        bridge = CompanyCockpitHealthBridge((grant['generation'], _EPOCH, 1073), clock=lambda: now)
        bridge.on_clock(1, True)
        bridge.on_sample(dict(sequence=1, capture_time=now))
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / 'engine.log'
            log.write_text(f'[=ERROR=] 1.0 [X4LAN] AUTH_COMPANY_GUN_STATUS armed|{_EPOCH}|1073\n')
            info = log.stat()
            sender = CompanyCombatSender(log, port, grant, epoch=_EPOCH, index=1073, pvp_shield_burst=True,
                                         log_identity=(info.st_dev, info.st_ino), health_bridge=bridge)
            try:
                frames = []
                async with asyncio.timeout(3):
                    while not bridge.awaiting_native_receipt():
                        self.combat.poll()
                        bridge.deliver(lambda frame: frames.append(frame) is None)
                        await asyncio.sleep(.003)
                    fields = frames[-1].split('|')
                    bridge.native_result(['HEALTH_RESULT', *fields[2:7], 'confirmed', *fields[9:13]])
                    now = 11
                    bridge.on_sample(dict(sequence=2, capture_time=now))
                    while not renewal.poll.called:
                        self.combat.poll()
                        await asyncio.sleep(.003)
                    with log.open('a') as stream:
                        stream.write(f'[=ERROR=] 2.0 [X4LAN] AUTH_COMPANY_GUN {_EPOCH}|1073|1074|1\n')
                    await self.wait_for_sender(sender, 1)
                    self.assertEqual(sender._client._damage_baseline[:2], (1, 1))
            finally:
                result = sender.close()
        renewal.cancel.assert_called_once_with()
        self.assertEqual(self.combat.health_read_stats()['preempted'], 1)
        self.assertEqual(result['deferred_health_reads'], 1)
        self.assertEqual(self.calls, [(1073, 1074, 26)])
        self.assertEqual((result['confirmed'], result['retries'], result['failure']), (1, 0, None))

    async def test_idle_victim_sender_delivers_own_health_through_the_combat_stream(self):
        self.combat.close()
        state = dict(shield=4, maxshield=2366, hull=3600, maxhull=3600)
        read = Mock(return_value=Mock(poll=Mock(return_value=state)))
        self.combat = CompanyCombatService(self.motion.current_combat_grant, self.apply,
                                           begin_health_read=read, health_window=lambda binding: 1)
        self.addCleanup(self.combat.close)
        await self.start(combat_enabled=True)
        _, port = await self.link()
        grant = self.grant(1, 1074)
        binding = grant['generation'], grant['epoch'], grant['index']
        bridge = CompanyCockpitHealthBridge(binding, clock=lambda: 100.0)
        bridge.on_clock(1, True)
        bridge.on_sample(dict(sequence=1, capture_time=100))
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / 'engine.log'
            log.touch()
            info = log.stat()
            sender = CompanyCombatSender(log, port, grant, epoch=_EPOCH, index=1074,
                                         log_identity=(info.st_dev, info.st_ino), health_bridge=bridge)
            sent = []
            try:
                async with asyncio.timeout(3):
                    while not any(frame.startswith('HEALTH|') for frame in sent):
                        self.combat.poll()
                        bridge.deliver(lambda frame: sent.append(frame) is None)
                        await asyncio.sleep(.005)
            finally:
                result = sender.close()
            self.assertIsNone(result['failure'])
            self.assertEqual(result['observed'], 0)
            read.assert_called_once_with(binding)
            self.assertTrue(sent[-1].endswith('|4|2366|3600|3600|0'))

    async def test_four_pending_health_links_yield_to_ring_hits_at_shipped_limits(self):
        self.combat.close()
        pilots = (1073, 1074, 1075, 1076)
        targets = dict(zip(pilots, pilots[1:] + pilots[:1]))
        self.health = {index: (2366, 3600) for index in pilots}
        first_application = None

        def apply(binding, target, amount):
            nonlocal first_application
            if first_application is None:
                first_application = time.monotonic()
            return self.apply(binding, target, amount)

        def begin_read(binding):
            def poll():
                if not self.calls:
                    return None  # The initial read cannot complete before a real service application.
                shield, hull = self.health[binding[2]]
                return dict(shield=shield, maxshield=2366, hull=hull, maxhull=3600)
            return Mock(poll=poll)

        self.combat = CompanyCombatService(self.motion.current_combat_grant, apply,
                                           begin_health_read=begin_read, health_window=lambda binding: 1)
        self.addCleanup(self.combat.close)
        await self.start(combat_enabled=True)  # The gateway defaults to four combat relays.

        with tempfile.TemporaryDirectory() as directory, ExitStack() as owned:
            senders, logs, bridges = {}, {}, {}
            for handle, index in enumerate(pilots, 1):
                _, port = await self.link(max_combat_connections=1)
                grant = self.grant(handle, index)
                binding = grant['generation'], grant['epoch'], index
                self.assertEqual(self.motion.current_combat_grant(derive_combat_ticket(grant['ticket'])), binding)
                bridges[index] = CompanyCockpitHealthBridge(binding)
                bridges[index].on_clock(1, True)
                log = logs[index] = Path(directory) / f'{index}.log'
                log.write_text(f'[=ERROR=] 1.0 [X4LAN] AUTH_COMPANY_GUN_STATUS armed|{_EPOCH}|{index}\n')
                info = log.stat()
                sender = CompanyCombatSender(log, port, grant, epoch=_EPOCH, index=index,
                                             log_identity=(info.st_dev, info.st_ino), health_bridge=bridges[index])
                senders[index] = sender
                owned.callback(sender.close)

            deadline = None
            sequence = 0
            async with asyncio.timeout(7):
                while True:
                    sequence += 1
                    for bridge in bridges.values():
                        bridge.on_sample(dict(sequence=sequence, capture_time=time.monotonic()))
                    self.motion.poll()
                    self.combat.poll()
                    health = self.combat._health_reads
                    if deadline is None and len(health) == len(pilots):
                        self.assertEqual({query.peer.binding[2] for query in health}, set(pilots))
                        self.assertTrue(all(query.sequence == 1 for query in health))
                        deadline = health[0].deadline
                        for index, target in targets.items():
                            with logs[index].open('ab') as stream:
                                stream.write(f'[=ERROR=] 1.1 [X4LAN] AUTH_COMPANY_GUN {_EPOCH}|{index}|{target}|1\n'.encode())
                    if first_application is not None:
                        self.assertLess(first_application, deadline,
                                        'hit transport waited for the abandoned health query deadline')
                    for bridge in bridges.values():
                        frames = []
                        bridge.deliver(lambda frame: frames.append(frame) is None)
                        for frame in frames:
                            if frame.startswith('HEALTH|'):
                                fields = frame.split('|')
                                bridge.native_result(['HEALTH_RESULT', *fields[2:7], 'confirmed', *fields[9:13]])
                    if (all(sender._counts['confirmed'] == 1 for sender in senders.values())
                            and all(bridge.stats().get('last_confirmed_readback', {}).get('server', {})
                                    .get('shield') == 2340 for bridge in bridges.values())):
                        break
                    await asyncio.sleep(.005)
            results = {index: sender.close() for index, sender in senders.items()}

        self.assertCountEqual(self.calls, [(index, target, 26) for index, target in targets.items()])
        self.assertEqual(self.health, {index: (2340, 3600) for index in pilots})
        orders = []
        for index, target in targets.items():
            row = results[index]
            self.assertEqual((row['observed'], row['confirmed'], row['failure']), (1, 1, None))
            receipt = row['last_confirmed_receipt'].copy()
            orders.append(receipt.pop('order'))
            self.assertEqual(receipt, dict(id=1, target_index=target, amount=26, status='confirmed',
                                           shield=2340, hull=3600))
            report = bridges[index].stats()['last_confirmed_readback']
            self.assertGreater(report['sequence'], 1)
            self.assertEqual(report['window'], 1)
            self.assertEqual(report['cockpit'], report['server'])
            self.assertEqual((report['server']['shield'], report['server']['hull']), (2340, 3600))
        self.assertCountEqual(orders, range(1, 5))


if __name__ == '__main__':
    unittest.main()
