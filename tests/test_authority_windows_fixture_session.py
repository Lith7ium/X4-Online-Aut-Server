"""Lifecycle composition with test doubles; no Windows, X4 or network run."""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from authority import experimental_windows_fixture_overlay as overlay
from authority import windows_fixture_session as subject
from authority.load_messages import Offer
from authority.load_observations import BoundReceiptStream, CheckpointLoadRefused
from authority.trusted_marker_load_session import MarkerBoundOffer


class FixtureSessionTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.stop_confirmed = True
        self.start_error = self.poll_error = self.registration_error = self.close_error = None
        self.controller_error = self.redact_error = self.workspace_close_error = None
        self.construct_error = None
        self.inspection_error = self.keepalive_error = None
        self.inspection_hook = lambda: None
        self.registry_status = ('ready', '8'*32, 2, '9'*64)
        self.registry_nonce = '7'*32
        self.registry_log = ('[X4LAN] AUTH_RECOVERY_REGISTRY ' + self.registry_nonce +
                             '|startup|' + self.registry_status[1] + '|2\n').encode('ascii')
        self.poll_hook = lambda: None
        self.poll_result = True
        self.final_log_extra = b''
        self.company_seat_phase = 'controlled'
        self.offer = Offer(world_epoch='a'*32, connection_handle=1, baseline_id=2, load_generation=3,
            checkpoint_id='checkpoint-'+'b'*32, sha256='c'*64, attempt_id='d'*32, size=10, name='j1.xml.gz')
        self.bound = MarkerBoundOffer(self.offer, 'e'*32)
        fields = '|'.join(str(v) for v in ('a'*32, 1, 2, 3, self.offer.checkpoint_id, self.offer.sha256,
                                           self.offer.attempt_id, 'save_009')).encode('ascii')
        self.log = (b'[X4LAN] AUTH_DOWNLOAD_LOAD load_requested|' + fields + b'\n'
                    b'[X4LAN] AUTH_MARKER load INSPECTED ' + b'e'*32 + b'\n' + self.registry_log +
                    b'[X4LAN] AUTH_DOWNLOAD_LOAD pause_observed|' + fields + b'\n')
        test = self

        class Workspace:
            view = Path('/private/view')
            save_dir = Path('/private/45841/save')
            download_dir = Path('/private/download')
            def prepare(self): test.calls.append('workspace_prepare')
            def guard(self): test.calls.append('workspace_guard'); return True
            def register_overlay(self, hashes):
                test.calls.append(('register_overlay', hashes))
                if test.registration_error: raise test.registration_error
            def read_log(self): test.calls.append('read_log'); return test.log + test.final_log_extra
            def redact_config(self):
                test.calls.append('redact')
                if test.redact_error: raise test.redact_error
            def close(self):
                test.calls.append('workspace_close')
                if test.workspace_close_error: raise test.workspace_close_error
        self.workspace = Workspace()

        class Owner:
            def request_offer(self): test.calls.append('offer'); return test.bound
            def download(self, directory):
                test.calls.append(('download', directory)); return Path('/private/download/input')
            def copy_to_new_slot(self, source, target):
                test.calls.append(('stage', source, target)); return target
            def poll(self):
                test.calls.append('load_keepalive')
                if test.keepalive_error: raise test.keepalive_error
        self.owner = Owner()

        def inspect_registry(checkpoint, *, pump):
            test.calls.append(('inspect_registry', checkpoint))
            test.assertEqual(checkpoint.path, test.workspace.save_dir / 'save_009.xml.gz')
            test.assertEqual((checkpoint.checkpoint_id, checkpoint.sha256, checkpoint.size, checkpoint.marker),
                             (test.offer.checkpoint_id, test.offer.sha256, test.offer.size, test.bound.marker))
            pump()
            test.inspection_hook()
            if test.inspection_error: raise test.inspection_error
            return test.registry_status
        self.inspect_registry = inspect_registry

        @contextmanager
        def connection(**options):
            test.connection_options = options
            test.calls.append('tls_enter')
            try: yield test.owner
            finally: test.calls.append('tls_exit')
        self.connection = connection

        class Controller:
            def __init__(self, *, enabled, timeout):
                test.calls.append(('controller_create', enabled, timeout))
                self.lease = 'f'*32
                self.sock = SimpleNamespace(getsockname=lambda: ('127.0.0.1', 12345))
            def close(self):
                test.calls.append('controller_close')
                if test.controller_error: raise test.controller_error
        self.controller = Controller

        class Process:
            def __init__(self, *, enabled):
                test.calls.append(('process_create', enabled))
                if test.construct_error: raise test.construct_error
                self.cleanup_confirmed = False
            def start(self, view, *, profile_id, guard):
                test.calls.append(('process_start', view, profile_id, guard()))
                if test.start_error: raise test.start_error
            def is_running(self): test.calls.append('process_running'); return True
            def exit_code(self): return None
            def close(self):
                test.calls.append('process_close')
                if test.close_error: raise test.close_error
                self.cleanup_confirmed = test.stop_confirmed
                return test.stop_confirmed
        self.process = Process

        class Session:
            @property
            def company_seat_at_admission(self): return test.company_seat_phase
            @property
            def company_seat_status(self): return test.company_seat_phase
            def __init__(self, owner, bound, controller, *, slot, read_log, guard, deadline,
                         registry_status, registry_nonce, require_full_inspection, apply_motion, motion_control, seat_index=None, on_stage=None):
                test.assertEqual(seat_index, test.installed_seat)
                test.assertEqual(require_full_inspection, test.installed_registry_snapshot is not None)
                test.assertIsNone(apply_motion)
                test.assertIsNone(motion_control)
                test.assertEqual(registry_status, test.registry_status)
                test.assertEqual(registry_nonce, test.registry_nonce)
                test.calls.append(('session_create', owner is test.owner, bound == test.bound, slot, guard()))
                self.records = BoundReceiptStream(bound, slot=slot, registry_status=registry_status,
                    registry_nonce=registry_nonce, require_full_inspection=require_full_inspection,
                    seat_index=seat_index)
            def start(self): test.calls.append('session_start'); return True
            def poll(self, timeout):
                test.calls.append(('session_poll', timeout))
                if test.poll_error: raise test.poll_error
                test.poll_hook()
                return test.poll_result
            def close(self): test.calls.append('session_close')
            def verify_final_log(self, snapshot): return self.records.feed(snapshot)
        self.session = Session

        def install(view, **options):
            test.assertEqual(options['registry_status'], test.registry_status)
            test.assertEqual(options['registry_nonce'], test.registry_nonce)
            test.installed_company_source = options.get('company_motion')
            test.installed_seat = options.get('seat_index')
            test.installed_profile_id = options['profile_id']
            test.installed_save_path = options['save_path']
            test.installed_registry_snapshot = options.get('registry_snapshot')
            test.installed_combat_capture = options.get('combat_capture')
            test.calls.append(('install', view, options['bound_offer'] == test.bound,
                               options['participant_port'], options['participant_lease']))
            return {'ui/config.lua':'0'*64}
        self.install = install

    def run_session(self, **changes):
        stops = iter((False, True))
        options = dict(enabled=True, workspace=self.workspace, server_host='example.test', server_port=443,
            server_fingerprint='1'*64, shared_key=b'2'*32, file_token='3'*32, file_slot=1,
            windows_dll=Path('/private/net.dll'), dll_sha256='4'*64, deadline=time.monotonic()+10,
            keepalive_interval=1, stop_requested=lambda: next(stops))
        options.update(changes)
        with patch.object(subject, 'client_connection', self.connection), \
             patch.object(subject, 'LocalParticipantControl', self.controller), \
             patch.object(subject, 'WindowsX4Process', self.process), \
             patch.object(subject, 'ObservedClientSession', self.session), \
             patch.object(subject, 'saved_status', self.inspect_registry), \
             patch.object(subject, 'secrets', SimpleNamespace(token_hex=lambda _: self.registry_nonce)), \
             patch.object(subject, 'install_fixture_overlay', self.install):
            return subject.run_fixture_session(**options)


    def test_fake_process_matches_the_real_owner_interface(self):
        from authority import windows_x4_process as real
        for name in [name for name in vars(self.process) if not name.startswith('_')]:
            self.assertTrue(callable(getattr(real.WindowsX4Process, name, None)), name)
    def test_snapshot_join_passes_verified_staged_observations_to_load_gate(self):
        inspection = f'[X4LAN] AUTH_REGISTRY_FULL_INSPECT {self.bound.marker} 2\n'.encode('ascii')
        self.log = self.log.replace(self.registry_log, inspection + self.registry_log)
        snapshot = {'epoch': self.registry_status[1], 'issued_count': 2,
                    'mapping_sha256': self.registry_status[3], 'operational_bits': '10'}
        def inspect(checkpoint, *, pump):
            self.assertEqual(checkpoint.path, self.workspace.save_dir / 'save_009.xml.gz')
            self.assertEqual(checkpoint.marker, self.bound.marker)
            pump()
            return snapshot
        with patch.object(subject, 'verify_join_snapshot', side_effect=inspect) as reader:
            result = self.run_session(require_registry_snapshot=True)
        self.assertTrue(result['client_admitted'])
        reader.assert_called_once()
        self.assertIs(self.installed_registry_snapshot, snapshot)

    def prepare_company_seat(self):
        ship = {'ship_index': 2, 'sector_macro': 'sector_b', 'code': 'ABC-123', 'name': None}
        snapshot = {'epoch': self.registry_status[1], 'issued_count': 2,
                    'mapping_sha256': self.registry_status[3], 'operational_bits': '11'}
        inspection = f'[X4LAN] AUTH_REGISTRY_FULL_INSPECT {self.bound.marker} 2\n'.encode()
        seat = f'[X4LAN] AUTH_CLIENT_SEAT {self.registry_nonce}|{snapshot["epoch"]}|2|controlled\n'.encode()
        self.log = self.log.replace(self.registry_log, inspection + self.registry_log + seat)
        self.owner.list_company_ships = lambda: (ship,)
        self.owner.choose_company_ship = lambda index: ship
        return snapshot

    def test_company_join_passes_selected_profile_to_overlay_process_and_result(self):
        snapshot = self.prepare_company_seat()
        self.workspace.fresh_company_profile = True
        self.workspace.profile_id = 45850
        self.workspace.save_dir = Path('/private/45850/save')
        with patch.object(subject, 'verify_join_snapshot', return_value=snapshot):
            result = self.run_session(require_registry_snapshot=True,
                                      select_ship=lambda ships, keepalive: 2)
        self.assertEqual(self.installed_profile_id, 45850)
        self.assertEqual(self.installed_save_path, str(self.workspace.save_dir))
        self.assertIn(('process_start', self.workspace.view, 45850, True), self.calls)
        self.assertEqual(result['profile_id'], 45850)

    def test_alternate_profile_requires_fresh_company_opt_in(self):
        self.workspace.profile_id = 45850
        with self.assertRaisesRegex(ValueError, 'invalid Windows fixture workspace profile'):
            self.run_session()
        self.assertNotIn('tls_enter', self.calls)

    def test_fresh_company_profile_requires_a_seat_before_workspace_preparation(self):
        self.workspace.fresh_company_profile = True
        with self.assertRaisesRegex(ValueError, 'Company seat join'):
            self.run_session()
        self.assertNotIn('workspace_prepare', self.calls)

    def test_radar_placement_cannot_bypass_fresh_automatic_cockpit_prerequisites(self):
        for fresh, automatic, index in ((False, True, None), (True, False, None), (True, True, 7)):
            self.workspace.fresh_company_profile = fresh
            with self.subTest(fresh=fresh, automatic=automatic, index=index):
                with self.assertRaisesRegex(ValueError, 'radar placement'):
                    self.run_session(require_registry_snapshot=True, select_ship=lambda *_: 2,
                                     private_radar_placement=True, company_motion=True,
                                     cockpit_radar_playback=automatic, company_hull_playback_index=index)
        self.assertNotIn('workspace_prepare', self.calls)

    def test_private_cockpit_native_velocity_requires_fresh_automatic_cockpit(self):
        for fresh, automatic, index, velocity in (
            (False, True, None, True), (True, False, None, True),
            (True, True, 7, True), (True, True, None, 1),
        ):
            self.workspace.fresh_company_profile = fresh
            with self.subTest(fresh=fresh, automatic=automatic, index=index, velocity=velocity), \
                    self.assertRaisesRegex(ValueError, 'cockpit native velocity'):
                self.run_session(require_registry_snapshot=True, select_ship=lambda *_: 2,
                                 company_motion=True, cockpit_radar_playback=automatic,
                                 company_hull_playback_index=index, cockpit_native_velocity=velocity)
        self.assertNotIn('workspace_prepare', self.calls)

    def test_private_cockpit_native_velocity_and_radar_placement_reach_installed_overlay(self):
        snapshot = self.prepare_company_seat()
        snapshot.update(format=3, source_registry_checked=True, run_id=self.bound.marker,
                        evidence_scope='saved checkpoint bytes only', availability_bits='11',
                        available_count=2, unavailable_count=0, operational_count=2)
        self.workspace.fresh_company_profile = True
        self.owner.request_ship_motion = Mock()
        self.owner.motion_port = 4567
        self.owner.ship_motion_credential = {}

        motion_link = Mock(failure=None, stats=Mock(return_value={}),
                           close=Mock(side_effect=lambda: self.calls.append('motion_close')))

        def observe(_port, _credential, source, validate_peer):
            source.observe(validate_peer)
            return motion_link

        with tempfile.TemporaryDirectory() as temporary:
            self.workspace.view = Path(temporary)
            (self.workspace.view / 'extensions').mkdir()
            (self.workspace.view / '.x4ls-view').touch()
            dll = self.workspace.view / 'synthetic.dll'
            dll.write_bytes(b'MZ synthetic')
            fake_install = self.install
            def install(view, **options):
                fake_install(view, **options)
                return overlay.install_fixture_overlay(view, **options)

            self.install = install
            with patch.object(subject, 'verify_join_snapshot', return_value=snapshot), \
                 patch.object(overlay, '_windows_save_path', return_value=r'C:\private\45841\save'), \
                 patch.object(subject, 'WindowsMotionPeer'), \
                 patch('authority.company_motion_reconnect.ReconnectingCompanyMotionClient.observing',
                       side_effect=observe):
                result = self.run_session(require_registry_snapshot=True, select_ship=lambda *_: 2,
                    company_motion=True, cockpit_radar_playback=True, cockpit_native_velocity=True,
                    private_radar_placement=True, windows_dll=dll, dll_sha256=hashlib.sha256(dll.read_bytes()).hexdigest())
            self.assertTrue(result['owned_cleanup_confirmed'])
            target = self.workspace.view / 'extensions/x4_lan_lab'
            config = (target / 'ui/config.lua').read_text()
            self.assertIn('cockpit_native_velocity=true', config)
            self.assertIn('private_radar_placement=true', config)
            self.assertNotIn('trial_cockpit_speed_limit', config)
            self.assertNotIn('flight_trail_trial', config)
            motion_link.close.assert_called_once()
            self.assertLess(self.calls.index('motion_close'), self.calls.index('process_close'))
            self.assertLess(self.calls.index('process_close'), self.calls.index('tls_exit'))

    def test_open_ended_pilot_stays_after_join_deadline_until_clean_x4_exit(self):
        snapshot = self.prepare_company_seat()
        clock = [100.0]
        game_running = [True]
        def stop():
            if clock[0] > 101:
                game_running[0] = False
            clock[0] = 7200.0
            return False
        with patch.object(subject, 'verify_join_snapshot', return_value=snapshot), \
             patch.object(subject.time, 'monotonic', side_effect=lambda: clock[0]), \
             patch.object(self.process, 'is_running', side_effect=lambda: game_running[0]), \
             patch.object(self.process, 'exit_code', return_value=0), \
             patch.object(self.session, 'continue_until_exit', create=True) as admitted:
            result = self.run_session(require_registry_snapshot=True, select_ship=lambda ships, pump: 2,
                                      play_until_exit=True, deadline=101, stop_requested=stop)
        admitted.assert_called_once()
        self.assertTrue(result['owned_cleanup_confirmed'])
        self.assertIn(('session_poll', .1), self.calls)

    def test_selected_ship_reaches_overlay_live_gate_and_final_audit(self):
        snapshot = self.prepare_company_seat()
        with patch.object(subject, 'verify_join_snapshot', return_value=snapshot):
            result = self.run_session(require_registry_snapshot=True, select_ship=lambda ships, pump: 2)
        self.assertEqual(result['controlled_company_ship_index'], 2)
        self.assertEqual(self.installed_seat, 2)
        self.assertIsNone(self.installed_combat_capture)
        self.assertNotIn('combat_capture', result)

    def test_combat_capture_binds_offer_registry_and_admitted_seat(self):
        with self.assertRaisesRegex(ValueError, 'combat capture requires a verified selected seat'):
            self.run_session(combat_capture=True)
        self.assertNotIn('workspace_prepare', self.calls)
        snapshot = self.prepare_company_seat()
        # The old marker without an offer binding must not publish a receipt.
        self.final_log_extra = (f'[X4LAN] AUTH_COMBAT_CAPTURE capturing epoch={snapshot["epoch"]} '
                                'index=2 code=ABC-123 owner=player\n').encode('ascii')
        with tempfile.TemporaryDirectory() as directory:
            self.workspace.run_directory = Path(directory)
            with patch.object(subject, 'verify_join_snapshot', return_value=snapshot):
                result = self.run_session(require_registry_snapshot=True, select_ship=lambda ships, pump: 2,
                                          combat_capture=True)
            self.assertFalse((self.workspace.run_directory / 'combat-capture-receipt.json').exists())
        self.assertIs(self.installed_combat_capture, True)
        self.assertEqual(result['controlled_company_ship_index'], 2)
        self.assertEqual(result['combat_capture'], {
            'format': 1, 'checkpoint_id': self.offer.checkpoint_id, 'checkpoint_sha256': self.offer.sha256,
            'registry_epoch': snapshot['epoch'], 'piloted_ship_index': 2, 'receipt_error': 'ValueError'})
        self.assertTrue(result['owned_cleanup_confirmed'])  # a receipt failure never fails the pilot

    def test_combat_capture_writes_the_receipt_from_the_final_pilot_log(self):
        from test_authority_combat_observation import _sample_event_line
        snapshot = self.prepare_company_seat()
        hit = _sample_event_line(4, 'shield_damaged', 9.5, victim='0x7a1', v_code='ABC-123', v_owner='player',
                                 v_reg=2, v_ctrl=1, v_occ=1)
        other = _sample_event_line(5, 'hull_damaged', 9.6, v_reg=1)
        marker = (f'[X4LAN] AUTH_COMBAT_CAPTURE capturing epoch={snapshot["epoch"]} index=2 '
                  f'checkpoint={self.offer.checkpoint_id} sha256={self.offer.sha256} code=ABC-123 owner=player\n')
        native = ''.join(f'[Scripts] 9.5 *** Context:md.X4AuthorityClientCombatCapture.Observe: '
                         f'[X4AuthorityClientCombatCapture] [X4LAN] AUTH_COMBAT_OBS {payload}|{snapshot["epoch"]}\n'
                         for payload in (hit, other))
        generic = (f'[Scripts] 9.5 *** Context:md.X4AuthorityCombatObserver.Observe: '
                   f'[X4LAN] AUTH_COMBAT_OBS {hit}|{snapshot["epoch"]}\n')
        self.final_log_extra = (marker + native + generic).encode('ascii')
        with tempfile.TemporaryDirectory() as directory:
            self.workspace.run_directory = Path(directory)
            with patch.object(subject, 'verify_join_snapshot', return_value=snapshot):
                result = self.run_session(require_registry_snapshot=True, select_ship=lambda ships, pump: 2,
                                          combat_capture=True)
            receipt_path = Path(directory) / 'combat-capture-receipt.json'
            self.assertEqual(result['combat_capture']['receipt'], str(receipt_path))
            self.assertEqual(result['combat_capture']['sequences'], [4])
            receipt = json.loads(receipt_path.read_text(encoding='utf-8'))
        self.assertEqual((receipt['checkpoint_id'], receipt['checkpoint_sha256'], receipt['registry_epoch'],
                          receipt['piloted_ship_index']),
                         (self.offer.checkpoint_id, self.offer.sha256, snapshot['epoch'], 2))
        self.assertEqual([entry['sequence'] for entry in receipt['hits']], [4])
        self.assertTrue(result['owned_cleanup_confirmed'])

    def test_passenger_audit_keeps_the_reservation_without_claiming_control(self):
        snapshot = self.prepare_company_seat()
        self.company_seat_phase = 'aboard'
        self.log = self.log.replace(b'|2|controlled\n', b'|2|aboard\n')
        with patch.object(subject, 'verify_join_snapshot', return_value=snapshot):
            result = self.run_session(require_registry_snapshot=True, select_ship=lambda ships, pump: 2)
        self.assertEqual(result['reserved_company_ship_index'], 2)
        self.assertEqual(result['company_seat_at_admission'], 'aboard')
        self.assertNotIn('controlled_company_ship_index', result)

    def test_company_sales_negotiated_and_bound_to_selected_pilot_source(self):
        from authority.company_purchase_source import CompanyPurchaseSource

        snapshot = self.prepare_company_seat()
        negotiation = self.owner.enable_company_purchases = Mock(return_value=snapshot['epoch'])
        self.owner._company_sales = True
        self.owner._company_trade_view_version = 1
        bound_callbacks = {}
        original_session = self.session

        def session(*args, company_purchase_exchange, company_trade_view_exchange, company_sale_exchange, **kwargs):
            bound_callbacks['purchase'] = company_purchase_exchange
            bound_callbacks['market'] = company_trade_view_exchange
            bound_callbacks['sale'] = company_sale_exchange
            return original_session(*args, **kwargs)

        self.session = session
        original_install = self.install

        def install(view, **kwargs):
            kwargs['company_purchase'].configure(snapshot['epoch'], kwargs['seat_index'])
            return original_install(view, **kwargs)

        self.install = install
        state = tempfile.TemporaryDirectory()
        self.addCleanup(state.cleanup)
        def make_source(**kwargs):
            return CompanyPurchaseSource(**kwargs, state_dir=state.name)

        validator = Mock(return_value=True)
        with patch.object(subject, 'verify_join_snapshot', return_value=snapshot), \
             patch.object(subject, 'WindowsMotionPeer', return_value=validator) as peer, \
             patch('authority.company_purchase_source.CompanyPurchaseSource', side_effect=make_source) as factory:
            result = self.run_session(require_registry_snapshot=True, select_ship=lambda ships, pump: 2,
                                      company_purchases=True, company_trade_view=True, company_sales=True)
        self.assertTrue(result['client_admitted'])
        negotiation.assert_called_once_with(trade_view=True, sales=True)
        self.assertIs(factory.call_args.kwargs['sales'], True)
        source = bound_callbacks['purchase'].__self__
        self.assertEqual(bound_callbacks['market'], source.market_exchange)
        self.assertEqual(bound_callbacks['sale'], source.sale_exchange)
        self.assertIs(peer.call_args.args[1], source.socket)

    def test_company_motion_starts_only_after_admission_and_cleans_up_before_x4(self):
        ship = {'ship_index': 2, 'sector_macro': 'sector_b', 'code': 'ABC-123', 'name': None}
        snapshot = {'epoch': self.registry_status[1], 'issued_count': 2,
                    'mapping_sha256': self.registry_status[3], 'operational_bits': '11'}
        inspection = f'[X4LAN] AUTH_REGISTRY_FULL_INSPECT {self.bound.marker} 2\n'.encode()
        seat = f'[X4LAN] AUTH_CLIENT_SEAT {self.registry_nonce}|{snapshot["epoch"]}|2|controlled\n'.encode()
        self.log = self.log.replace(self.registry_log, inspection + self.registry_log + seat)
        self.owner.list_company_ships = lambda: (ship,)
        self.owner.choose_company_ship = lambda index: ship
        self.owner.request_ship_motion = lambda: self.calls.append('request_ship_motion')
        self.owner.motion_port = 4567
        self.owner.ship_motion_credential = {'ticket': 'synthetic in-memory token'}
        observation = {'samples_confirmed': 1}
        source = SimpleNamespace(socket=object(), close=lambda: self.calls.append('source_close'),
                                 observer_stats=lambda: observation)
        validate_peer = object()
        counts = dict(samples_acknowledged=0, velocity_samples_acknowledged=0,
                      snapshots_received=0, visibility_ends=0)
        progress = []
        def poll():
            self.calls.append('motion_poll')
            n = self.calls.count('motion_poll')
            if n == 2:
                counts['samples_acknowledged'] = 1
            if n == 3:
                counts['snapshots_received'] = 1

        def note_stage(*event):
            progress.append((self.calls.count('motion_poll'), event))

        def start_motion(port, credential, source_for_client, validator):
            self.assertIn('session_start', self.calls)
            self.assertEqual(port, self.owner.motion_port)
            self.assertIs(credential, self.owner.ship_motion_credential)
            self.assertIs(source_for_client, source)
            self.assertIs(validator, validate_peer)
            self.calls.append('motion_start')
            return SimpleNamespace(poll=poll, close=lambda: self.calls.append('motion_close'),
                                   stats=counts.copy, failure=None)

        motion_module = SimpleNamespace(ReconnectingCompanyMotionClient=SimpleNamespace(observing=start_motion))
        with patch.object(subject, 'verify_join_snapshot', return_value=snapshot), \
             patch.object(subject, 'WindowsMotionPeer', return_value=validate_peer) as peer_factory, \
             patch('authority.company_motion_source.CompanyMotionSource', return_value=source) as source_factory, \
             patch.dict(sys.modules, {'authority.company_motion_reconnect': motion_module}):
            result = self.run_session(require_registry_snapshot=True,
                                      select_ship=lambda ships, pump: 2, company_motion=True, private_map_marker=True,
                                      stop_requested=lambda: self.calls.count('motion_poll') == 4,
                                      on_stage=note_stage)
        self.assertEqual(progress, [
            (0, ('company_ship_reserved', 2)), (2, ('first_own_sample_acknowledged',)),
            (3, ('first_remote_pose_received',)),
        ])
        source_factory.assert_called_once_with(playback_index=None, observed_npc=None, observe_npc_health=False,
                                               registered_npc_local_measurement=False,
                                               cockpit_radar_playback=False, cockpit_continuous_playback=False,
                                               private_map_marker=True, private_radar_placement=False,
                                               cockpit_native_velocity=False, flight_trail_trial=False,
                                               on_stage=note_stage)
        self.assertTrue(self.connection_options['motion_enabled'])
        self.assertIs(self.installed_company_source, source)
        self.assertEqual(result['company_motion'], counts)
        self.assertEqual(result['company_observer'], observation)
        self.assertNotIn(self.owner.ship_motion_credential['ticket'], str(result))
        self.assertIs(peer_factory.call_args.args[1], source.socket)
        first_download = self.calls.index(('download', self.workspace.download_dir))
        self.assertLess(self.calls.index('request_ship_motion'), first_download)
        order = (['session_start', 'motion_start'] + [('session_poll', .1), 'motion_poll'] * 4 +
                 ['motion_close', 'source_close', 'process_close', 'tls_exit'])
        self.assertEqual([call for call in self.calls if call in order], order)

    def prepare_company_reports(self):
        snapshot = self.prepare_company_seat()
        self.owner.request_ship_motion = Mock()
        self.owner.motion_port, self.owner.combat_port = 4567, 4568
        self.owner.ship_motion_credential = {'ticket': 'private credential'}
        self.workspace.log_path, self.workspace.log_identity = Path('/private/log'), object()
        self.enterContext(patch.object(subject, 'verify_join_snapshot', return_value=snapshot))
        self.enterContext(patch.object(subject, 'WindowsMotionPeer'))
        self.enterContext(patch.object(self.session, 'continue_until_exit', create=True))
        self.source = self.enterContext(patch('authority.company_motion_source.CompanyMotionSource')).return_value
        self.motion = self.enterContext(patch(
            'authority.company_motion_reconnect.ReconnectingCompanyMotionClient.observing')).return_value
        self.combat = self.enterContext(patch('authority.company_combat_source.CompanyCombatSender')).return_value
        self.health = self.source.bind_cockpit_health.return_value
        self.motion.failure = 'private failure detail'
        self.reports = dict(company_motion={'snapshots_received': 7}, company_observer={'samples_confirmed': 5},
                            company_combat={'confirmed': 3}, company_cockpit_health={'updates': 2})
        self.motion.stats.return_value = self.reports['company_motion']
        self.source.observer_stats.return_value = self.reports['company_observer']
        self.combat.close.return_value = self.reports['company_combat']
        self.health.stats.return_value = self.reports['company_cockpit_health']
        for resource in (self.source, self.motion, self.combat):
            self.addCleanup(resource.close.assert_called_once_with)
        self.failure_stats = {}
        return dict(require_registry_snapshot=True, select_ship=lambda *_: 2, company_motion=True,
                    company_combat=True, play_until_exit=True, failure_stats=self.failure_stats)

    def test_interruption_retains_only_company_reports_and_the_original_exception(self):
        options = self.prepare_company_reports()
        self.poll_error = KeyboardInterrupt('private interruption detail')
        with self.assertRaises(KeyboardInterrupt) as caught:
            self.run_session(**options)
        self.assertIs(caught.exception, self.poll_error)
        self.assertEqual(self.failure_stats, self.reports)
        self.assertIn('redact', self.calls)

    def test_nonzero_exit_survives_broken_stats_and_unconfirmed_process_cleanup(self):
        options = self.prepare_company_reports()
        self.health.stats.side_effect = ValueError('private health details')
        self.motion.stats.side_effect = RuntimeError('private motion details')
        self.stop_confirmed = False
        with (patch.object(self.process, 'is_running', return_value=True) as running,
              patch.object(self.process, 'exit_code', return_value=7),
              self.assertRaisesRegex(RuntimeError, 'fixture process or workspace changed') as caught):
            def stop():
                running.return_value = False
                return False
            self.run_session(**options, stop_requested=stop)
        self.assertIsInstance(caught.exception.fixture_cleanup, subject.FixtureCleanupError)
        self.assertNotIn('redact', self.calls)
        self.assertEqual(self.failure_stats, {'company_combat': {'confirmed': 3},
                                              'company_observer': {'samples_confirmed': 5}})

    def test_workspace_cleanup_failure_keeps_completed_reports(self):
        options = self.prepare_company_reports()
        self.workspace_close_error = OSError('private workspace detail')
        with self.assertRaisesRegex(subject.FixtureCleanupError, 'fixture workspace cleanup failed'):
            self.run_session(**options, stop_requested=lambda: True)
        self.assertEqual(self.failure_stats, self.reports)

    def test_success_reports_stay_in_the_regular_result(self):
        options = self.prepare_company_reports()
        result = self.run_session(**options, stop_requested=lambda: True)
        self.assertEqual(self.failure_stats, {})
        self.assertEqual({key: result[key] for key in self.reports}, self.reports)
        self.assertEqual(result['company_motion_failure'], self.motion.failure)

    def test_race_refreshes_available_company_ships_without_choosing_for_the_player(self):
        first = {'ship_index': 1}
        second = {'ship_index': 2}
        catalogues = iter(((first, second), (second,)))
        self.owner.list_company_ships = lambda: next(catalogues)
        def choose(index):
            if index == 1:
                raise subject.CompanyShipChoiceDenied('company_ship_unavailable')
            return second
        self.owner.choose_company_ship = choose
        prompts = []
        def select(choices, keepalive):
            prompts.append(choices)
            keepalive()
            return choices[0]['ship_index']
        self.assertEqual(subject.reserve_company_ship(self.owner, select), 2)
        self.assertEqual(prompts, [(first, second), (second,)])

    def test_snapshot_refusal_or_ineligible_motion_prevents_launch(self):
        snapshot = {'epoch': self.registry_status[1], 'issued_count': 2,
                    'mapping_sha256': self.registry_status[3], 'operational_bits': '10'}
        for error, index in ((ValueError('corrupt snapshot'), 1), (None, 2), (None, 3)):
            with self.subTest(error=error, index=index), patch.object(
                    subject, 'verify_join_snapshot', side_effect=error, return_value=snapshot):
                self.calls.clear()
                motion = {'generation': '1' * 32, 'indices': [index], 'timeout': 1}
                with self.assertRaisesRegex(ValueError, 'corrupt snapshot|unavailable for motion'):
                    self.run_session(require_registry_snapshot=True, motion_request=motion)
                self.assertFalse(any(isinstance(call, tuple) and call[0] == 'install' for call in self.calls))
                self.assertIn('workspace_close', self.calls)

    def test_stages_starts_polls_then_stops_before_tls_and_redaction(self):
        result = self.run_session()
        self.assertEqual(result, {'client_admitted':True, 'participant_receipts':1,
                                  'profile_id': 45841,
                                  'owned_cleanup_confirmed':True, 'configuration_redacted':True})
        self.assertIn(('stage', Path('/private/download/input'), Path('/private/45841/save/save_009.xml.gz')), self.calls)
        self.assertIn(('controller_create', True, 30), self.calls)
        self.assertIn(('install', self.workspace.view, True, 12345, 'f'*32), self.calls)
        self.assertIn(('process_start', self.workspace.view, 45841, True), self.calls)
        self.assertLess(self.calls.index('load_keepalive'), self.calls.index(('controller_create', True, 30)))
        self.assertLess(self.calls.index('session_start'), self.calls.index(('session_poll', .1)))
        for before, after in (('process_close', 'read_log'), ('read_log', 'session_close'),
                              ('session_close', 'redact'), ('redact', 'tls_exit'),
                              ('tls_exit', 'workspace_close')):
            self.assertLess(self.calls.index(before), self.calls.index(after))

    def test_registry_or_keepalive_failure_prevents_installation_and_launch(self):
        for field in ('inspection_error', 'keepalive_error'):
            with self.subTest(field=field):
                self.calls.clear()
                setattr(self, field, RuntimeError('registry inspection aborted'))
                try:
                    with self.assertRaisesRegex(RuntimeError, 'registry inspection aborted'):
                        self.run_session()
                    self.assertFalse(any(isinstance(call, tuple) and call[0] in
                        ('install', 'controller_create', 'process_create', 'session_create') for call in self.calls))
                    self.assertIn('tls_exit', self.calls)
                    self.assertIn('workspace_close', self.calls)
                finally:
                    setattr(self, field, None)

    def test_inspection_cannot_outlive_deadline_and_then_launch(self):
        clock = [100.0]
        self.inspection_hook = lambda: clock.__setitem__(0, 102.0)
        with patch.object(subject.time, 'monotonic', side_effect=lambda: clock[0]):
            with self.assertRaisesRegex(RuntimeError, 'after registry inspection'):
                self.run_session(deadline=101.0)
        self.assertFalse(any(isinstance(call, tuple) and call[0] == 'install' for call in self.calls))

    def test_uncertain_stop_retains_process_and_never_redacts(self):
        self.stop_confirmed = False
        with self.assertRaises(subject.FixtureCleanupError) as caught:
            self.run_session()
        self.assertIsInstance(caught.exception.process_owner, self.process)
        self.assertIs(caught.exception.workspace, self.workspace)
        self.assertNotIn('redact', self.calls)
        self.assertLess(self.calls.index('process_close'), self.calls.index('tls_exit'))
        self.assertIn('workspace_close', self.calls)

    def test_launch_error_preserved_and_uncertain_owner_available(self):
        self.start_error = RuntimeError('launch failed')
        self.stop_confirmed = False
        with self.assertRaisesRegex(RuntimeError, 'launch failed') as caught:
            self.run_session()
        self.assertIsInstance(caught.exception.fixture_cleanup.process_owner, self.process)
        self.assertNotIn('redact', self.calls)
        self.assertIn('controller_close', self.calls)

    def test_checkpoint_refusal_remains_the_primary_error_through_cleanup(self):
        refusal = CheckpointLoadRefused('checkpoint_game_incompatible')
        self.workspace_close_error = OSError('private cleanup detail')
        with patch.object(self.session, 'start', side_effect=refusal):
            with self.assertRaises(CheckpointLoadRefused) as caught:
                self.run_session()
        self.assertIs(refusal, caught.exception)
        self.assertIn('process_close', self.calls)
        self.assertIn('workspace_close', self.calls)

    def test_failed_registration_leaves_unregistered_files_untouched(self):
        self.registration_error = ValueError('register failed')
        with self.assertRaisesRegex(ValueError, 'register failed'):
            self.run_session()
        self.assertNotIn('redact', self.calls)
        self.assertNotIn('process_close', self.calls)
        self.assertIn('controller_close', self.calls)

    def test_constructor_failure_before_launch_allows_owned_redaction(self):
        self.construct_error = RuntimeError('process unavailable')
        with self.assertRaisesRegex(RuntimeError, 'process unavailable'):
            self.run_session()
        self.assertIn('redact', self.calls)
        self.assertNotIn('process_close', self.calls)

    def test_final_duplicate_prevents_success_but_still_redacts(self):
        self.final_log_extra = b'[X4LAN] AUTH_MARKER load INSPECTED ' + b'e'*32 + b'\n'
        with self.assertRaisesRegex(subject.FixtureCleanupError, 'observations unconfirmed'):
            self.run_session()
        self.assertIn('redact', self.calls)
        self.assertLess(self.calls.index('process_close'), self.calls.index('read_log'))

    def test_final_registry_missing_changed_or_duplicated_prevents_success(self):
        original_log = self.log
        for replacement in (b'', self.registry_log.replace(b'|2\n', b'|3\n'), self.registry_log*2):
            with self.subTest(replacement=replacement):
                self.calls.clear()
                self.log = original_log.replace(self.registry_log, replacement)
                with self.assertRaisesRegex(subject.FixtureCleanupError, 'observations unconfirmed'):
                    self.run_session()
                self.assertIn('redact', self.calls)

    def test_primary_error_is_not_masked_by_workspace_cleanup(self):
        self.poll_error = ValueError('poll failed')
        self.workspace_close_error = OSError('workspace failed')
        with self.assertRaisesRegex(ValueError, 'poll failed') as caught:
            self.run_session()
        self.assertTrue(any('fixture workspace cleanup failed' in note for note in caught.exception.__notes__))
        self.assertIn('redact', self.calls)
        self.assertLess(self.calls.index('process_close'), self.calls.index('tls_exit'))

    def test_stop_callback_after_deadline_never_reports_success(self):
        clock = [100.0]
        def late_stop():
            clock[0] = 102.0
            return True
        with patch.object(subject.time, 'monotonic', side_effect=lambda: clock[0]):
            with self.assertRaises(TimeoutError):
                self.run_session(deadline=101.0, stop_requested=late_stop)
        self.assertIn('process_close', self.calls)
        self.assertIn('redact', self.calls)

    def test_fast_polls_are_paced_but_slow_polls_are_not(self):
        for poll_duration, expected_sleep in ((0, .05), (.06, 0)):
            with self.subTest(poll_duration=poll_duration):
                clock = [100.0]
                sleeps = []
                self.poll_result = False
                self.poll_hook = lambda: clock.__setitem__(0, clock[0] + poll_duration)
                def sleep(duration):
                    sleeps.append(duration)
                    clock[0] += duration
                with patch.object(subject.time, 'monotonic', side_effect=lambda: clock[0]), \
                     patch.object(subject.time, 'sleep', side_effect=sleep):
                    result = self.run_session(deadline=101.0)
                self.assertEqual(result['participant_receipts'], 0)
                if expected_sleep:
                    self.assertEqual(len(sleeps), 1)
                    self.assertAlmostEqual(sleeps[0], expected_sleep)
                else:
                    self.assertEqual(sleeps, [])

    def test_idle_sleep_cannot_extend_deadline_into_success(self):
        clock = [100.0]
        sleeps = []
        self.poll_result = False
        def sleep(duration):
            sleeps.append(duration)
            clock[0] += duration
        with patch.object(subject.time, 'monotonic', side_effect=lambda: clock[0]), \
             patch.object(subject.time, 'sleep', side_effect=sleep):
            with self.assertRaises(TimeoutError):
                self.run_session(deadline=100.03)
        self.assertEqual(len(sleeps), 1)
        self.assertAlmostEqual(sleeps[0], .03)
        self.assertIn('process_close', self.calls)
        self.assertIn('redact', self.calls)

    def test_versioned_invitation_reaches_common_tls_owner(self):
        result = self.run_session(file_token=None, file_slot=None)
        self.assertTrue(result['client_admitted'])
        self.assertIsNone(self.connection_options['file_token'])
        self.assertIsNone(self.connection_options['file_slot'])

    def test_invalid_credentials_do_not_prepare(self):
        cases = ({'shared_key':'2'*32}, {'shared_key':b'short'},
                 {'server_fingerprint':'A'*64}, {'file_token':'3'*31},
                 {'file_token':None}, {'file_slot':None})
        for changes in cases:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.run_session(**changes)
        self.assertEqual(self.calls, [])

    def test_no_opt_in_does_not_prepare(self):
        with self.assertRaises(ValueError):
            self.run_session(enabled=False)
        self.assertEqual(self.calls, [])


if __name__ == '__main__':
    unittest.main()
