import asyncio
from contextlib import ExitStack
import hashlib
from pathlib import Path
import socket
import ssl
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from authority import company_combat_source, menu_motion
from authority.company_cockpit_health import CompanyCockpitHealthBridge
from authority.company_motion_source import CompanyMotionSource
from authority.experimental_tls_tunnel import create_server_context, start_server
from authority.menu_motion import attach_menu_motion, menu_motion_available
from test_authority_tls_tunnel_integration import TEST_CERTIFICATE, TEST_PRIVATE_KEY


class MenuMotionTests(unittest.IsolatedAsyncioTestCase):
    def test_motion_timing_is_exported_once_per_admission_on_cleanup(self):
        result = {}
        sample = dict(index=2, sequence=1, generation='a' * 32, capture_time=1.0)
        with ExitStack() as session:
            self.assertEqual(menu_motion.menu_timing_options(False, session, result), {})
            trace = menu_motion.menu_timing_options(True, session, result)['transport_trace']
            trace.record('source_selected', sample, 1)
            self.assertEqual(result, {})
        self.assertEqual(result['motion_transport_trace'], {'rows': trace.rows(), 'overwritten': 0})

    async def test_capability_is_the_existing_authenticated_service(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cert, key = root / 'cert.pem', root / 'key.pem'
            cert.write_text(TEST_CERTIFICATE)
            key.write_text(TEST_PRIVATE_KEY)
            context = create_server_context(cert, key)
            fingerprint = hashlib.sha256(ssl.PEM_cert_to_DER_cert(TEST_CERTIFICATE)).hexdigest()
            received = asyncio.Queue()

            async def accept(reader, writer):
                try:
                    received.put_nowait(await reader.read())
                finally:
                    writer.close()
                    await writer.wait_closed()

            async with await asyncio.start_server(accept, '127.0.0.1', 0) as backend:
                motion_port = backend.sockets[0].getsockname()[1]
                for advertised in (None, motion_port):
                    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
                        listener.bind(('127.0.0.1', 0))
                        listener.listen(8)
                        port = listener.getsockname()[1]
                        server = await start_server(listener=listener, ssl_context=context,
                            shared_key=b'k' * 32, control_port=1 + motion_port % 65535,
                            file_port=1 + (motion_port + 1) % 65535, motion_port=advertised)
                        try:
                            settings = dict(server_host='127.0.0.1', server_port=port,
                                            server_fingerprint=fingerprint, shared_key=b'k' * 32)
                            self.assertIs(await menu_motion_available(**settings), advertised is not None)
                            if advertised is not None:
                                self.assertEqual(await asyncio.wait_for(received.get(), 3), b'')
                                for invalid in ({'server_fingerprint': '0' * 64}, {'shared_key': b'b' * 32}):
                                    self.assertFalse(await menu_motion_available(**{**settings, **invalid}))
                            self.assertTrue(received.empty())
                        finally:
                            await server.close()

    def test_only_cockpit_opt_in_uses_the_canonical_observer(self):
        for enabled in (False, True):
            with self.subTest(enabled=enabled):
                source = CompanyMotionSource(cockpit_radar_playback=enabled)
                self.addCleanup(source.close)
                registry, world = 'a' * 32, 'b' * 32
                config = source.configure(registry, 1, operational_bits='1')
                credential = dict(ticket='c' * 64, generation='d' * 32, epoch=registry, index=1, session_epoch=world)
                owner = SimpleNamespace(ship_motion_credential=credential, motion_port=24444)
                peer = lambda _peer: True
                with patch.object(menu_motion, 'ReconnectingCompanyMotionClient') as reconnect:
                    link = attach_menu_motion(owner, source, world_epoch=world, ship_index=1,
                                              validate_peer=peer)
                if enabled:
                    self.assertEqual(config['cockpit_max_pilots'], 3)
                    reconnect.observing.assert_called_once_with(24444, credential, source, peer)
                    self.assertIs(link, reconnect.observing.return_value)
                    reconnect.assert_not_called()
                else:
                    self.assertNotIn('cockpit_radar_playback', config)
                    reconnect.observing.assert_not_called()
                    reconnect.assert_called_once_with(24444, credential, source, peer)
                    self.assertIs(link, reconnect.return_value)

    def test_independent_ship_receipts_require_and_reach_the_cockpit_observer(self):
        for observing in (False, True):
            with self.subTest(observing=observing):
                source = CompanyMotionSource(cockpit_radar_playback=observing)
                self.addCleanup(source.close)
                registry, world = 'a' * 32, 'b' * 32
                source.configure(registry, 1, operational_bits='1')
                credential = dict(ticket='c' * 64, generation='d' * 32, epoch=registry, index=1, session_epoch=world)
                owner = SimpleNamespace(ship_motion_credential=credential, motion_port=24444)
                peer = lambda _peer: True
                kwargs = dict(world_epoch=world, ship_index=1, validate_peer=peer, snapshot_credit_trial=True)
                with patch.object(menu_motion, 'ReconnectingCompanyMotionClient') as reconnect:
                    if observing:
                        attach_menu_motion(owner, source, **kwargs)
                        reconnect.observing.assert_called_once_with(24444, credential, source, peer,
                                                                   snapshot_credit_trial=True)
                    else:
                        with self.assertRaisesRegex(ValueError, 'require a cockpit motion observer'):
                            attach_menu_motion(owner, source, **kwargs)
                        reconnect.observing.assert_not_called()
                    reconnect.assert_not_called()

    def test_attachment_checks_the_verified_seat_and_both_epochs(self):
        source = CompanyMotionSource()
        self.addCleanup(source.close)
        epoch, world_epoch = 'a' * 32, 'b' * 32
        source.configure(epoch, 19, operational_bits='1' * 19)
        credential = dict(ticket='c' * 64, generation='d' * 32, epoch=epoch, index=19, session_epoch=world_epoch)
        owner = SimpleNamespace(ship_motion_credential=credential, motion_port=24444)
        link = attach_menu_motion(owner, source, world_epoch=world_epoch, ship_index=19,
                                  validate_peer=lambda _peer: True)
        link.close()
        for bad in (dict(index=20), dict(epoch='e' * 32), dict(session_epoch='f' * 32)):
            owner.ship_motion_credential = {**credential, **bad}
            with self.assertRaises(ValueError):
                attach_menu_motion(owner, source, world_epoch=world_epoch, ship_index=19,
                                   validate_peer=lambda _peer: True)

    def test_health_attachment_is_scoped_to_the_current_cockpit_combat_grant(self):
        source = CompanyMotionSource(cockpit_radar_playback=True)
        sender = CompanyMotionSource()
        self.addCleanup(source.close)
        self.addCleanup(sender.close)
        epoch, world_epoch, generation = 'a' * 32, 'b' * 32, 'd' * 32
        source.enable_cockpit_health()
        for motion_source in (source, sender):
            motion_source.configure(epoch, 1, operational_bits='1')
        credential = dict(ticket='c' * 64, generation=generation, epoch=epoch, index=1, session_epoch=world_epoch)
        owner = SimpleNamespace(ship_motion_credential=credential, motion_port=24444, combat_port=24445)
        bridge = source.bind_cockpit_health(credential)
        peer = lambda _peer: True
        common = dict(world_epoch=world_epoch, ship_index=1)
        log_options = dict(log_identity=(2, 3), log_start_offset=4, registry_epoch=epoch, **common)
        with patch.object(menu_motion, 'ReconnectingCompanyMotionClient') as reconnect, \
                patch.object(company_combat_source, 'CompanyCombatSender') as combat:
            attach_menu_motion(owner, source, validate_peer=peer, health_bridge=bridge, **common)
            reconnect.observing.assert_called_once_with(24444, credential, source, peer, on_clock=bridge.on_clock)
            company_combat_source.attach_menu_combat(owner, 'log', health_bridge=bridge, **log_options)
            combat.assert_called_once_with('log', 24445, credential, epoch=epoch, index=1, log_identity=(2, 3),
                                           log_start_offset=4, pvp_shield_burst=True, health_bridge=bridge,
                                           npc_shield_target=None)

            reconnect.reset_mock()
            combat.reset_mock()
            invalid = [object(), CompanyCockpitHealthBridge(('e' * 32, epoch, 1)),
                       CompanyCockpitHealthBridge((generation, 'e' * 32, 1)),
                       CompanyCockpitHealthBridge((generation, epoch, 2))]
            for other in invalid:
                with self.assertRaises(ValueError):
                    attach_menu_motion(owner, source, validate_peer=peer, health_bridge=other, **common)
                with self.assertRaises(ValueError):
                    company_combat_source.attach_menu_combat(owner, 'log', health_bridge=other, **log_options)
            with self.assertRaises(ValueError):
                attach_menu_motion(owner, sender, validate_peer=peer, health_bridge=bridge, **common)
            for channel in ('motion_port', 'combat_port'):
                without_channel = SimpleNamespace(**(vars(owner) | {channel: None}))
                with self.assertRaises(ValueError):
                    attach_menu_motion(without_channel, source, validate_peer=peer, health_bridge=bridge, **common)
                with self.assertRaises(ValueError):
                    company_combat_source.attach_menu_combat(without_channel, 'log', health_bridge=bridge,
                                                             **log_options)
            reconnect.observing.assert_not_called()
            reconnect.assert_not_called()
            combat.assert_not_called()
