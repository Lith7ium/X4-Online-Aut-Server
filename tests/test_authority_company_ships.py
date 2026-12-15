from pathlib import Path
from functools import partial
import gzip
import hashlib
import tempfile
import unittest

from authority.checkpoints import Checkpoint
from authority.company_ships import (CompanyShip, CompanyShipCatalogue, CompanyShipScan, SavedStationBerth,
                                     read_company_ship_catalogue, read_company_ships)
from authority.registry_availability_evidence import RegistryAvailabilityEvidenceError, verify_join_snapshot
from test_authority_registry_availability_evidence import EPOCH, RUN, build_xml

read_with_captains = partial(read_company_ship_catalogue, include_captains=True)


def sector(components, macro='cluster_14_sector001_macro'):
    return (f'<component class="sector" macro="{macro}" id="[0x801]">'
            '<connections><connection connection="zones">'
            f'{components}</connection></connections></component>')


def ship(contents='', component='101'):
    return f'<component id="[0x{component}]" class="ship_s" owner="player">{contents}</component>'


def connections(contents):
    return f'<connections><connection>{contents}</connection></connections>'


def station_with_bays(*bays):
    return (
        '<component id="[0x601]" class="station" code="UPV-940">'
        '<connections><connection connection="modules">'
        '<component id="[0x602]" class="dockarea" macro="dock_area">'
        f'<connections>{"".join(bays)}</connections></component>'
        '</connection></connections></component>'
    )


def npc(component='501', owner='player', post='aipilot', seed='2211373338772438693'):
    return (f'<component id="[0x{component}]" class="npc" owner="{owner}">'
            f'<entity post="{post}"/><npcseed seed="{seed}"/></component>')


PILOT_POST = '<post id="aipilot" component="[0x501]"/>'


def control(posts=PILOT_POST):
    return f'<control>{posts}</control>'


def occupied_bay(seed=None, *, slot='slot_a', bay_id='603', ship_id='101', code='EST-929', captain='501'):
    seed_attr = '' if seed is None else f' seed="{seed}"'
    post = f'<post id="aipilot" component="[0x{captain}]"/>'
    return (
        f'<connection connection="{slot}">'
        f'<component id="[0x{bay_id}]" class="dockingbay" macro="external_bay"{seed_attr}>'
        '<connections><connection connection="dock">'
        f'<component id="[0x{ship_id}]" class="ship_s" connection="dock" owner="player" code="{code}">'
        f'{control(post)}{connections(npc(captain))}</component>'
        '</connection></connections></component></connection>'
    )


class CompanyShipTests(unittest.TestCase):
    def read(self, data, *, marker=RUN, digest=None, reader=read_company_ships):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'checkpoint.gz'
            compressed = gzip.compress(data)
            path.write_bytes(compressed)
            checkpoint = Checkpoint('checkpoint-' + 'a' * 32, path,
                                    digest or hashlib.sha256(compressed).hexdigest(), len(compressed), marker)
            return reader(checkpoint)

    def test_only_verified_operational_company_ships_are_listed(self):
        components = (
            '<component id="[0x104]" class="ship_m" owner="player" code="XYZ-246"/>'
            '<component id="[0x101]" class="ship_s" owner="player" name="Survey Ship" code="ABC-123"/>'
            '<component id="[0x102]" class="ship_s" owner="argon" knownto="player"/>'
            '<component id="[0x103]" class="ship_s" owner="player"/>'
            '<component id="[0x900]" class="ship_s" owner="player"/>'
            '<component id="[0x901]" class="computer" owner="player"/>')
        xml = build_xml((1, 1, 1, 1, 0), operational=(1, 1, 0, 1, 0), definitions=sector(components))
        self.assertEqual(self.read(xml), (
            CompanyShip(1, '[0x101]', 'cluster_14_sector001_macro', 'Survey Ship', 'ABC-123'),
            CompanyShip(4, '[0x104]', 'cluster_14_sector001_macro', None, 'XYZ-246'),
        ))

    def test_catalogue_reads_verified_epoch_and_ships_from_same_snapshot(self):
        xml = build_xml((1,), definitions=sector(
            '<component id="[0x101]" class="ship_s" owner="player" code="ABC-123"/>'))
        self.assertEqual(self.read(xml, reader=read_company_ship_catalogue), CompanyShipCatalogue(
            EPOCH, (CompanyShip(1, '[0x101]', 'cluster_14_sector001_macro', None, 'ABC-123'),)))

    def test_scan_matches_catalogue_and_finishes_last_captain(self):
        crew = connections(npc(seed='18446744073709551615')) + control()
        xml = build_xml((1, 1), definitions=sector(ship(component='102') + ship(crew, component='00101')))
        for include in (False, True):
            with self.subTest(include_captains=include):
                scan = CompanyShipScan(include_captains=include)
                snapshot = self.read(xml, reader=partial(verify_join_snapshot, observe_universe=scan.observe))
                catalogue = scan.catalogue(snapshot['epoch'])
                self.assertEqual(catalogue, self.read(xml, reader=partial(
                    read_company_ship_catalogue, include_captains=include)))
                self.assertEqual(catalogue, CompanyShipCatalogue(EPOCH, (
                    CompanyShip(1, '[0x101]', 'cluster_14_sector001_macro', None, None, '-1' if include else None),
                    CompanyShip(2, '[0x102]', 'cluster_14_sector001_macro', None, None),
                )))

    def test_scan_defers_catalogue_error_without_masking_failed_verification(self):
        for include in (False, True):
            with self.subTest(include_captains=include):
                xml = build_xml((1,), definitions=sector(ship(), macro='invalid sector'))
                scan = CompanyShipScan(include_captains=include)
                snapshot = self.read(xml, reader=partial(verify_join_snapshot, observe_universe=scan.observe))
                self.assertEqual(snapshot['epoch'], EPOCH)
                with self.assertRaisesRegex(RegistryAvailabilityEvidenceError, 'unambiguous sector macro'):
                    scan.catalogue(snapshot['epoch'])

                duplicate = build_xml((1,), definitions=sector(ship() + ship(), macro='invalid sector'))
                with self.assertRaisesRegex(RegistryAvailabilityEvidenceError, 'duplicate saved component'):
                    self.read(duplicate, reader=partial(read_company_ship_catalogue, include_captains=include))

    def test_scan_defers_missing_component_reference(self):
        scan = CompanyShipScan()
        scan.observe('component', 2, {'class': 'sector', 'macro': 'valid'}, None)
        scan.observe('component', 3, {'class': 'ship_s', 'owner': 'player'}, 1)
        with self.assertRaisesRegex(RegistryAvailabilityEvidenceError, 'component reference'):
            scan.catalogue(EPOCH)

    def test_operational_npc_crewed_company_ship_remains_a_catalogue_candidate(self):
        xml = build_xml((1,), definitions=sector(
            '<component id="[0x101]" class="ship_s" owner="player" code="ABC-123">'
            '<connections><connection connection="controlentity">'
            '<component id="[0x501]" class="npc" owner="player"/>'
            '</connection></connections></component>'))
        self.assertEqual(self.read(xml), (CompanyShip(1, '[0x101]', 'cluster_14_sector001_macro', None, 'ABC-123'),))

    def test_opt_in_reads_only_the_assigned_captain_on_a_nested_docked_ship(self):
        docked = ('<component class="dockingbay"><connections><connection connection="dock">'
                  + ship(connections(npc('502') + npc()) + control()) + ship(component='102')
                  + '</connection></connections></component>')
        xml = build_xml((1, 1), definitions=sector(f'<component class="station">{connections(docked)}</component>'))
        result = self.read(xml, reader=read_with_captains)
        self.assertEqual([row.captain_seed for row in result.ships], ['2211373338772438693', None])
        self.assertEqual(self.read(xml, reader=read_company_ship_catalogue).ships, (
            CompanyShip(1, '[0x101]', 'cluster_14_sector001_macro', None, None),
            CompanyShip(2, '[0x102]', 'cluster_14_sector001_macro', None, None),
        ))

    def test_saved_berth_is_optional_and_preserves_a_missing_seed(self):
        for seed in (None, '0', '-77', '18446744073709551615'):
            with self.subTest(seed=seed):
                station = station_with_bays(occupied_bay(seed))
                xml = build_xml((1, 1), definitions=sector(station + ship(component='102')))
                self.assertIsNone(self.read(xml, reader=read_with_captains).ships[0].saved_berth)
                docked, flying = self.read(xml, reader=partial(read_with_captains, include_berths=True)).ships
                self.assertEqual(docked.captain_seed, '2211373338772438693')
                self.assertEqual(docked.saved_berth,
                                 SavedStationBerth('UPV-940', 'dock_area', 'external_bay', 'slot_a', seed,
                                                   '[0x603]'))
                self.assertIsNone(flying.saved_berth)

    def test_adjacent_identical_bays_keep_their_own_ship_and_local_reference(self):
        second = occupied_bay(slot='slot_b', bay_id='604', ship_id='102', code='BBS-493', captain='502')
        xml = build_xml((1, 1), definitions=sector(station_with_bays(occupied_bay(), second)))
        reader = partial(read_company_ship_catalogue, include_berths=True)
        ships = self.read(xml, reader=reader).ships
        self.assertEqual([(ship.code, ship.saved_berth.bay_connection, ship.saved_berth.bay_ref)
                          for ship in ships],
                         [('EST-929', 'slot_a', '[0x603]'), ('BBS-493', 'slot_b', '[0x604]')])

    def test_incomplete_or_nonstation_ancestry_never_supplies_a_berth(self):
        for original, replacement in (
                ('class="station"', 'class="ship_xl"'),
                ('code="UPV-940"', 'code="unknown"'),
                ('connection="modules"', 'connection="storage"'),
                ('class="dockarea"', 'class="storage"'),
                ('connection="slot_a"', ''),
                ('id="[0x603]"', ''),
                ('macro="external_bay"', ''),
                ('connection="dock"', 'connection="storage"'),
                ('connection="dock" owner', 'connection="space" owner'),
                ('seed="0"', 'seed="00"'),
                ('seed="0"', 'seed="18446744073709551616"')):
            with self.subTest(original=original, replacement=replacement):
                structure = station_with_bays(occupied_bay('0')).replace(original, replacement, 1)
                xml = build_xml((1,), definitions=sector(structure))
                reader = partial(read_company_ship_catalogue, include_berths=True)
                self.assertIsNone(self.read(xml, reader=reader).ships[0].saved_berth)

    def test_null_bay_reference_still_fails_full_registry_verification(self):
        xml = build_xml((1,), definitions=sector(station_with_bays(occupied_bay(bay_id='0'))))
        reader = partial(read_company_ship_catalogue, include_berths=True)
        with self.assertRaisesRegex(RegistryAvailabilityEvidenceError, 'null component reference'):
            self.read(xml, reader=reader)

    def test_ambiguous_foreign_or_out_of_scope_captain_is_not_inferred(self):
        cases = {
            'duplicate controls': control() + control('') + connections(npc()),
            'duplicate posts': control(PILOT_POST * 2) + connections(npc()),
            'duplicate component ID': control() + connections(npc() + npc('0501', owner='argon')),
            'foreign assignment': control() + connections(npc(owner='argon') + npc('502')),
            'matching NPC is not a pilot': control() + connections(npc(post='service')),
            'duplicate NPC seeds': control() + connections(npc().replace(
                '</component>', '<npcseed seed="1"/></component>')),
            'indirect control': connections(control() + npc()),
            'nested ship boundary': control() + connections(ship(connections(npc()), component='102')),
            'nested station boundary': control() + connections(
                f'<component class="station">{connections(npc())}</component>'),
        }
        for condition, contents in cases.items():
            with self.subTest(condition=condition):
                xml = build_xml((1,), definitions=sector(ship(contents)))
                result = self.read(xml, reader=read_with_captains)
                self.assertIsNone(result.ships[0].captain_seed)

    def test_saved_captain_seed_uses_signed_native_text_without_rounding(self):
        for saved, expected in (
            ('9223372036854775807', '9223372036854775807'),
            ('9223372036854775808', '-9223372036854775808'),
            ('18446744073709551615', '-1'),
            ('-9223372036854775808', '-9223372036854775808'),
            ('-9223372036854775809', None),
            ('18446744073709551616', None),
            ('2.211373338772438693e18', None),
        ):
            with self.subTest(saved=saved):
                xml = build_xml((1,), definitions=sector(ship(control() + connections(npc(seed=saved)))))
                self.assertEqual(self.read(xml, reader=read_with_captains).ships[0].captain_seed, expected)

    def test_unusable_labels_are_omitted(self):
        xml = build_xml((1,), definitions=sector(
            '<component id="[0x101]" class="ship_s" owner="player" name="{123,456}" code="invalid"/>'))
        self.assertEqual(self.read(xml), (
            CompanyShip(1, '[0x101]', 'cluster_14_sector001_macro', None, None),
        ))

    def test_sector_must_be_an_unambiguous_ancestor(self):
        ship = '<component id="[0x101]" class="ship_s" owner="player"/>'
        for definitions in (sector('') + '<connections><connection>' + ship + '</connection></connections>',
                            sector(sector(ship)), sector(ship, macro='')):
            with self.subTest(definitions=definitions), self.assertRaisesRegex(
                    RegistryAvailabilityEvidenceError, 'unambiguous sector macro'):
                self.read(build_xml((1,), definitions=definitions))

    def test_unverified_bytes_and_ambiguous_bindings_are_rejected(self):
        ship = '<component id="[0x101]" class="ship_s" owner="player"/>'
        good = build_xml((1,), definitions=sector(ship))
        for xml, options in ((good, {'marker': 'd' * 32}), (good, {'digest': '0' * 64}),
                             (build_xml((1,), definitions=sector(ship + ship)), {})):
            with self.subTest(options=options), self.assertRaises(RegistryAvailabilityEvidenceError):
                self.read(xml, **options)


if __name__ == '__main__':
    unittest.main()
