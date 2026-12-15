"""Offline tests for the isolated HVC-420 observer and its MFQ-419 shield offers."""
from pathlib import Path
import unittest
from unittest.mock import Mock, patch
from xml.etree import ElementTree

from authority.client_seat_overlay import company_motion_md, company_motion_ui
from authority.company_motion_observer import CompanyMotionObserver
from authority.company_motion_source import CompanyMotionSource
from authority.company_npc_measurement import REGISTRY_EPOCH as EPOCH, SECTOR


ROOT = Path(__file__).resolve().parents[1]
OPTIONS = dict(sync_npc_shield=True, observe_npc_health=True, observed_npc=(943, 'MFQ-419'))
REGISTRY = (EPOCH, 1073)
BITS = '1' * 1073
GENERATION = 'b' * 32
SERVER = dict(shield=5724, shieldmax=5750, hull=6400, hullmax=6400)
LOCAL = dict(SERVER, shield=5750)


class ShieldSourceTests(unittest.TestCase):
    def test_requires_exclusive_health_observation_and_two_operational_ships(self):
        for change in (dict(observe_npc_health=False), dict(observed_npc=(943, 'MFQ-420')),
                       dict(registered_npc_hold_trial=True), dict(registered_npc_local_measurement=True)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                CompanyMotionSource(**(OPTIONS | change))
        source = CompanyMotionSource(**OPTIONS)
        self.addCleanup(source.close)
        with self.assertRaises(ValueError):
            source.enable_cockpit_health()
        for epoch, pilot, bits in (('a' * 32, 1073, BITS), (EPOCH, 1072, BITS),
                                   (EPOCH, 1073, BITS[:942] + '0' + BITS[943:]),
                                   (EPOCH, 1073, BITS[:-1] + '0')):
            with self.subTest(epoch=epoch, pilot=pilot, target=bits[942]), self.assertRaises(ValueError):
                source.configure(epoch, pilot, operational_bits=bits)
            self.assertIsNone(source.registry)

    def test_only_opted_in_overlay_binds_the_md_lease_to_the_verified_source(self):
        readonly = CompanyMotionSource(observe_npc_health=True, observed_npc=(943, 'MFQ-419'))
        source = CompanyMotionSource(**OPTIONS)
        self.addCleanup(readonly.close)
        self.addCleanup(source.close)
        self.assertNotIn('npc_shield_sync.lua', company_motion_ui(readonly))
        self.assertNotIn('npc_shield_sync.xml', company_motion_md(readonly))
        self.assertNotIn('sync_npc_shield', readonly.configure(*REGISTRY, operational_bits=BITS))
        scripts = list(company_motion_ui(source))
        self.assertLess(scripts.index('npc_shield_sync.lua'), scripts.index('npc_cockpit_observer.lua'))
        template = (ROOT / company_motion_md(source)['npc_shield_sync.xml']).read_bytes()
        for unbound in (readonly, source):
            with self.assertRaises(ValueError):
                unbound.npc_shield_md(template)
        config = source.configure(*REGISTRY, operational_bits=BITS)
        self.assertIs(config['sync_npc_shield'], True)
        bound = source.npc_shield_md(template)
        ElementTree.fromstring(bound)
        self.assertNotIn(b'X4AuthorityCompanyGunSource', bound)
        self.assertNotIn(b'__NPC_SHIELD_LEASE__', bound)
        self.assertEqual(bound.count(config['nonce'].encode()), 1)
        for invalid in (bound, template + template):
            with self.assertRaises(ValueError):
                source.npc_shield_md(invalid)

    def test_pilot_checks_are_bound_to_the_actual_operational_seat(self):
        for index, code in ((1073, 'HVC-420'), (1074, 'KHI-630')):
            with self.subTest(index=index):
                source = CompanyMotionSource(**OPTIONS)
                self.addCleanup(source.close)
                with self.assertRaises(ValueError):
                    source.configure(EPOCH, index, operational_bits='1' * (index - 1) + '0')
                source.configure(EPOCH, index, operational_bits='1' * index)
                template = (ROOT / company_motion_md(source)['npc_shield_sync.xml']).read_bytes()
                rendered = source.npc_shield_md(template)
                self.assertNotIn(b'__NPC_SHIELD_', rendered)
                actions = ElementTree.fromstring(rendered).find('.//library[@name="ResolveNpc"]/actions')
                self.assertEqual(actions.find('set_value[@name="$pilot_index"]').get('exact'), str(index))
                self.assertIn(f"$own.idcode == '{code}'", actions.find('do_if/do_if').get('value'))
                CompanyMotionObserver((EPOCH, index), Mock(), trial_index=943, sync_npc_shield=True)

    def test_only_a_shooter_rechecks_the_closed_gun_window_at_both_md_stages(self):
        with self.assertRaises(ValueError):
            CompanyMotionSource(**OPTIONS, sync_npc_shooter=True)
        source = CompanyMotionSource(**(OPTIONS | dict(sync_npc_shield=False, sync_npc_shooter=True)))
        self.addCleanup(source.close)
        config = source.configure(*REGISTRY, operational_bits=BITS)
        self.assertTrue(config['sync_npc_shooter'] and config['sync_npc_shield'])
        template = (ROOT / company_motion_md(source)['npc_shield_sync.xml']).read_bytes()
        with self.assertRaises(ValueError):
            source.npc_shield_md(template.replace(b'END_NPC_SHOOTER_ONLY', b''))
        root = ElementTree.fromstring(source.npc_shield_md(template))
        self.assertEqual(len(root.findall('.//include_actions[@ref="ResolveNpc"]')), 2)
        actions = root.find('.//library[@name="ResolveNpc"]/actions')
        guard = actions[-1]
        self.assertEqual(guard.get('name'), '$matched')
        for condition in ('$epoch == $proposal.$epoch', '$index == $pilot_index', '$pve_target_index == $proposal.$index',
                          '$burst_enabled', '$burst_window == $proposal.$gun_window'):
            self.assertIn('md.X4AuthorityCompanyGunSource.State.' + condition, guard.get('exact'))
        self.assertIn('not md.X4AuthorityCompanyGunSource.State.$burst_open', guard.get('exact'))


class ShieldOfferTests(unittest.TestCase):
    def setUp(self):
        self.clock = self.enterContext(patch('authority.company_motion_observer.time.monotonic'))

    def pending(self, *, slot='cockpit', server=SERVER, local=LOCAL, age=0., superseded=False):
        self.clock.return_value = 10.
        send = Mock(return_value=True)
        observer = CompanyMotionObserver(REGISTRY, send, trial_index=943, sync_npc_shield=True)
        observer.bind_views(lambda views: None)
        observer.receive(['VIEW', slot, '2', EPOCH, SECTOR, '943', '0xabc', 'MFQ-419'])
        sample = dict(version=3, epoch=EPOCH, generation=GENERATION, index=943, sequence=7,
                      sector_macro=SECTOR, source_time=1., capture_time=9., x=10, y=11, z=-3, real_velocity=None)
        observer.snapshot(sample)
        observer.correlate_npc_health(sample, 'MFQ-419', server)
        remote = send.call_args.args[0].split('|')
        self.assertEqual(remote[0], 'REMOTE')
        if superseded:
            observer.snapshot(dict(sample, sequence=8, capture_time=9.1))
        self.clock.return_value += age
        send.reset_mock()
        receipt = ['SEENHP', *remote[1:8], '0xabc', 'MFQ-419', *remote[8:16],
                   *(str(local[key]) for key in ('shield', 'shieldmax', 'hull', 'hullmax'))]
        return observer, send, receipt

    def test_fresh_cockpit_receipt_offers_the_server_shield_once(self):
        observer, send, receipt = self.pending(age=.249)
        observer.receive(receipt)
        observer.receive(receipt)
        send.assert_called_once_with(f'NPC_SHIELD|cockpit|2|{EPOCH}|943|{GENERATION}|7|{SECTOR}|5724|5750|6400|6400')
        self.assertIsNone(observer.resume_route())
        self.assertEqual(observer.resume_routes(), [])

    def test_native_percentage_roundoff_does_not_repeat_the_same_correction(self):
        for actual, expected_offers in ((5724.000148773193, 0), (5724.002, 1)):
            with self.subTest(actual=actual):
                observer, send, receipt = self.pending(local=dict(LOCAL, shield=actual))
                observer.receive(receipt)
                self.assertEqual(send.call_count, expected_offers)

    def test_map_clock_rollback_expired_and_incompatible_health_are_comparison_only(self):
        for change in (dict(slot='map'), dict(age=-.01), dict(age=.25), dict(age=.5), dict(superseded=True),
                       dict(server=dict(SERVER, shield=0)), dict(local=dict(LOCAL, shield=0)),
                       dict(local=SERVER), dict(local=dict(LOCAL, hull=6399)),
                       dict(local=dict(LOCAL, hullmax=6500)), dict(local=dict(LOCAL, shieldmax=5800))):
            with self.subTest(change=change):
                observer, send, receipt = self.pending(**change)
                observer.receive(receipt)
                self.assertEqual(observer.stats()['npc_comparisons'], 1)
                send.assert_not_called()

    def test_observer_rejects_another_pilot_target_or_playback_slot(self):
        for registry, index, slots in (((EPOCH, 1072), 943, 0), (REGISTRY, 944, 0), (REGISTRY, 943, 1)):
            with self.subTest(registry=registry, index=index, slots=slots), self.assertRaises(ValueError):
                CompanyMotionObserver(registry, Mock(), trial_index=index, cockpit_playback_slots=slots,
                                      sync_npc_shield=True)

    def test_route_reset_pause_world_reset_and_transport_loss_revoke_pending_receipts(self):
        for method, args in (('reset_route', (943, GENERATION)), ('reset_window', ()),
                             ('reset_world', ()), ('transport_lost', (943, GENERATION))):
            with self.subTest(method=method):
                observer, send, receipt = self.pending()
                getattr(observer, method)(*args)
                observer.receive(receipt)
                self.assertEqual(observer.stats()['samples_confirmed'], 0)
                send.assert_called_once_with(f'END|cockpit|2|{EPOCH}|943|{GENERATION}|{SECTOR}')
