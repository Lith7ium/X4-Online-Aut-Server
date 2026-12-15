"""Replay a retained stock burst through the optional shooter observer."""
from pathlib import Path
import re
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
GUN_SOURCE = ROOT / 'src/authority/lua/company_gun_source.lua'
GUN_CUE = ROOT / 'src/authority/md/company_gun_source.xml'
TRACE = ROOT / 'tests/fixtures/company-gun-pvp-bolt-burst.log'
EPOCH = 'a' * 32
WINDOW_STATUS = '[X4LAN] AUTH_PVP_SHIELD_WINDOW '
BOLT_REPORT = '[X4LAN] AUTH_PVP_BOLT_FIRED '
NPC_AIM = f'[X4LAN] AUTH_NPC_AIM {EPOCH}|1073|943|'

_MOCK = """
bolt='weapon_gen_s_gatling_01_mk2_macro'
round='bullet_gen_s_gatling_01_mk2_macro'
lease, paused, modded, now = 11, false, false, 1
logs, listeners = {}, {}
X4LAN_CONFIG={authority_company_gun={epoch=epoch,index=1073,shield_burst=enable_trial,sync_npc_shooter=sync_shooter,
                                    allow_target_component=component_trial,pve_target_index=pve_target}}
selected_target, target_owner, target_radar, target_stored = '0x65', 'antigone', true, false
pve_roster_fresh = true
local C={
    IsGamePaused=function() return paused end,
    GetPlayerControlledShipID=function() return 100 end,
    GetPlayerOccupiedShipID=function() return 100 end,
    GetObjectIDCode=function(id) return id == 101 and 'MFQ-419' or 'ABC-123' end,
    GetNumUpgradeSlots=function() return 6 end,
    GetUpgradeSlotCurrentComponent=function(_,_,slot) return 199+slot end,
    GetInstalledWeaponMod=function(weapon) return modded or weapon == modded_mount end,
    GetWeaponLaunchedMacro=function() return round end,
}
package.loaded.ffi={C=C,cdef=function() end,new=function() return {} end,string=function(x) return x end}
function GetMacroData() return 'weapons' end
function GetCurRealTime() return now end
function GetLibraryEntry() return {hullshielddpshot=26} end
function GetPlayerTarget() return selected_target end
function GetComponentData(target, owner, known, radar, stored)
    assert(target == selected_target and owner == 'owner' and known == 'isknown'
        and radar == 'isradarvisible' and stored == 'isinternallystored')
    return target_owner, true, target_radar, target_stored
end
function AddUITriggeredEvent(_, control, args)
    if control == 'Arm' then arm_args = args end
    return true
end
function RegisterEvent(event, callback) listeners[event]=callback end
function DebugError(log) logs[#logs+1]=log end
ConvertIDTo64Bit=tonumber
seat={controlled_actor=function() return '0x64' end}
function active(index)
    if index == 1074 then return lease, true end
    if index == 943 then return pve_lease, pve_roster_fresh end
end
function fire(event, ...)
    local callback=listeners['X4AuthorityCompanyGunSource.' .. event]
    if callback then callback(nil, table.concat({...},'|')) end
end
"""


def armed_observer(*, enabled=True, epoch=EPOCH, component_trial=None, pve_target=None, sync_shooter=False):
    from lupa.luajit21 import LuaRuntime

    lua = LuaRuntime(unpack_returned_tuples=True)
    lua.globals().epoch = epoch
    lua.globals().enable_trial = enabled
    lua.globals().sync_shooter = sync_shooter
    lua.globals().component_trial = component_trial
    lua.globals().pve_target = pve_target
    lua.execute(_MOCK)
    lua.execute(GUN_SOURCE.read_text())
    lua.execute("X4LAN_COMPANY_GUN_SOURCE.tick(seat, active); fire('Ready',1,epoch,1073)")
    return lua


def replay_gun_pvp(modification=None, *, enabled=True, epoch=EPOCH):
    lua = armed_observer(enabled=enabled, epoch=epoch)
    emit = lua.globals().fire
    bolt, projectile_macro = lua.globals().bolt, lua.globals().round
    if modification == 'no_roster':
        lua.globals().lease = None
    debit = 0
    direct = None
    for line in TRACE.read_text().splitlines():
        if line.startswith('#'):
            continue
        kind, age, value, *hull = line.split('|')
        if kind == 'fired' and modification != 'no_projectiles':
            emit('BurstFired', 1, age, '0x64', hex(int(value)), bolt,
                 hex(1024 + int(age) * 6 + int(value)), projectile_macro)
        elif kind == 'direct':
            direct = (epoch, 1073, 1074, '0x64', hex(int(value)), bolt)
            emit('Contact', *direct)
            emit('BurstOpen', 1, 1074, '0x65', age, 2366, 3600, 7)
            if modification == 'stale_callbacks':
                emit('BurstOpen', 1, 1074, '0x65', age, 2366, 3600, 7)
                emit('BurstEnd', 1, 'collision', age, 0, 0, 0, 6)
                emit('BurstShield', 1, 50, age, 10, 100, 6)
            anchor_age = int(age)
        elif kind == 'shield':
            if modification == 'single_debit' and debit:
                continue
            debit += 1
            sequence = debit + (modification == 'gap' and debit == 2)
            shield = int(value) + (modification == 'unbalanced_debit' and debit == 2)
            if modification == 'collision' and debit == 3:
                emit('BurstEnd', 1, 'collision', age, debit - 1, 0, 0, 7)
            if modification == 'competing_attack' and debit == 3:
                emit('BurstEnd', 1, 'competing_attack', age, debit - 1, 0, 0, 7)
            if modification == 'invalid_native_debit' and debit == 3:
                emit('BurstEnd', 1, 'shield_invalid', age, debit, 0, 0, 7)
            if modification == 'second_direct' and debit == 3:
                emit('Contact', *direct)
            if modification == 'new_pilot_lease' and debit == 3:
                lua.globals().lease = 12
            emit('BurstShield', 1, sequence, age, shield, hull[0], 7)
    if modification == 'modded':
        lua.globals().modded = True
    if modification == 'stop_without_end':
        lua.execute('X4LAN_COMPANY_GUN_SOURCE.stop()')
    if modification in ('missing_end', 'late_callback'):
        lua.globals().now = 5
    if modification == 'missing_end':
        lua.execute('X4LAN_COMPANY_GUN_SOURCE.tick(seat, active)')
    if modification not in ('missing_end', 'stop_without_end'):
        # Exercise the close contract offline. The archived run ended
        # before X4 delivered this native acknowledgement.
        duration = 500 if modification == 'early_end' else 710
        end_shield = 2340 if modification == 'single_debit' else 2132
        if modification == 'wrong_end_health':
            end_shield += 1
        result = 'timer_late' if modification == 'late_timer' else 'complete'
        emit('BurstEnd', 1, result, anchor_age + duration, debit, end_shield, 3600, 7)
        if modification == 'stale_callbacks':
            emit('BurstEnd', 1, result, anchor_age + duration, debit, end_shield, 3600, 7)
    if modification == 'verify_shared_sequence':
        emit('Contact', *direct)
    return list(lua.globals().logs.values())


class CompanyGunPvpTest(unittest.TestCase):
    def test_npc_aim_requires_opt_in_and_fresh_visible_pinned_selection(self):
        for options in (dict(pve_target=943), dict(sync_shooter=True),
                        dict(sync_shooter=True, pve_target=944), dict(sync_shooter=True, pve_target=943, enabled=False)):
            with self.subTest(options=options):
                game = armed_observer(**options).globals()
                game.fire('BurstFired', 1, 1, '0x64', '0xc8', game.bolt, '0x300', game.round)
                self.assertFalse(any('AUTH_NPC_AIM' in line for line in game.logs.values()))

        for field, rejected in (('pve_roster_fresh', False), ('pve_lease', 11), ('target_radar', False),
                                ('target_owner', 'player'), ('target_stored', True), ('selected_target', '0x66'),
                                ('selected_target', None), ('paused', True), ('modded', True)):
            with self.subTest(field=field, rejected=rejected):
                game = armed_observer(pve_target=943, sync_shooter=True).globals()
                initial = game[field]
                game[field] = rejected
                game.fire('BurstFired', 1, 0, '0x64', '0xc8', game.bolt, '0x300', game.round)
                self.assertEqual(list(game.logs.values())[1:], [])
                game[field] = initial
                game.fire('BurstFired', 1, 50, '0x64', '0xc8', game.bolt, '0x301', game.round)
                self.assertEqual(list(game.logs.values())[1:], [NPC_AIM + '1'])

    def test_npc_aim_groups_misses_by_game_time_without_numbering_hits(self):
        game = armed_observer(pve_target=943, sync_shooter=True).globals()
        for ordinal, age in enumerate((0, 0, 350, 750, 1151, 1250)):
            game.now += 3
            game.fire('BurstFired', 1, age, '0x64', '0xc8', game.bolt, hex(0x300 + ordinal), game.round)
        self.assertEqual(list(game.logs.values())[1:], [NPC_AIM + '1', NPC_AIM + '2'])
        game.fire('Contact', EPOCH, 1073, 943, '0x64', '0xc8', game.bolt)
        self.assertEqual(list(game.logs.values())[-1], f'[X4LAN] AUTH_COMPANY_GUN {EPOCH}|1073|943|1')

    def test_npc_aim_serial_survives_rearm_and_resets_on_new_session(self):
        lua = armed_observer(pve_target=943, sync_shooter=True)
        lua.execute("""
            local gun = X4LAN_COMPANY_GUN_SOURCE
            fire('BurstFired', 1, 100, '0x64', '0xc8', bolt, '0x300', round)
            gun.stop()
            gun.tick(seat, active)
            fire('Ready', 2, epoch, 1073)
            fire('BurstFired', 1, 700, '0x64', '0xc8', bolt, '0x301', round)
            fire('BurstFired', 2, 0, '0x64', '0xc8', bolt, '0x302', round)
            gun.clear_session()
            local nonce = string.rep('b', 32)
            gun.bind_session(X4LAN_CONFIG.authority_company_gun, nonce)
            gun.tick(seat, active)
            fire('Ready', nonce .. ':3', epoch, 1073)
            fire('BurstFired', nonce .. ':3', 0, '0x64', '0xc8', bolt, '0x303', round)
        """)
        self.assertEqual([line for line in lua.globals().logs.values() if 'AUTH_NPC_AIM' in line],
                         [NPC_AIM + '1', NPC_AIM + '2', NPC_AIM + '1'])

    def test_isolated_shooter_does_not_number_out_of_scope_contacts(self):
        lua = armed_observer(pve_target=943, sync_shooter=True)
        game = lua.globals()
        def contact(target):
            game.fire('Contact', EPOCH, 1073, target, '0x64', '0xc8', game.bolt)

        contact(944)
        game.pve_roster_fresh = False
        contact(943)
        game.pve_roster_fresh = True
        game.target_radar = False
        contact(943)
        game.target_radar = True
        contact(943)
        self.assertEqual([line for line in game.logs.values() if 'AUTH_COMPANY_GUN ' in line],
                         [f'[X4LAN] AUTH_COMPANY_GUN {EPOCH}|1073|943|1'])

    def test_isolated_npc_burst_requires_pinned_visible_unoccupied_target(self):
        for scenario, expected_reason in (
            ('isolated', None),
            ('default_off', 'pilot_unavailable'),
            ('wrong_registry_index', 'target_changed'),
            ('wrong_selected_actor', 'target_changed'),
            ('wrong_owner', 'target_changed'),
            ('stored', 'target_changed'),
            ('reserved', 'target_changed'),
            ('lost_radar', 'target_changed'),
            ('expired_roster', 'target_changed'),
            ('foreign_attack', 'competing_attack'),
            ('hull_damage', 'hull_damage'),
        ):
            with self.subTest(scenario=scenario):
                pve_index = None if scenario == 'default_off' else 943
                lua = armed_observer(pve_target=pve_index, component_trial=True)
                self.assertEqual(lua.globals().arm_args.pve_target_index, pve_index)
                if pve_index is not None:
                    self.assertIsNone(lua.globals().arm_args.allow_target_component)
                emit = lua.globals().fire
                bolt, projectile = lua.globals().bolt, lua.globals().round

                # Timings and shield balances from native-pve-05. The close is modeled.
                firing_ages = (386, 386, 395, 395, 395, 395, 455, 455, 463, 463, 463, 463,
                               526, 526, 526, 526, 526, 535, 599, 599, 608, 608, 608, 608,
                               665, 673, 673, 673, 681, 681, 736, 743, 743, 743, 743, 752)
                for ordinal, age in enumerate(firing_ages):
                    emit('BurstFired', 1, age, '0x64', hex(200 + ordinal % 6), bolt,
                         hex(0x300 + ordinal), projectile)
                target = 944 if scenario == 'wrong_registry_index' else 943
                if scenario == 'wrong_selected_actor':
                    lua.globals().selected_target = '0x66'
                if scenario == 'wrong_owner':
                    lua.globals().target_owner = 'player'
                if scenario == 'stored':
                    lua.globals().target_stored = True
                if scenario == 'reserved':
                    lua.globals().pve_lease = 11
                emit('Contact', EPOCH, 1073, target, '0x64', '0xc8', bolt)
                ready = lua.globals().X4LAN_COMPANY_GUN_SOURCE.npc_shield_window
                self.assertFalse(ready(EPOCH, 943, '0x65', 1))
                emit('BurstOpen', 1, target, '0x65', 968, 5750, 6400, 1)

                debit_ages = (968, 968, 975, 975, 983, 1039, 1039, 1047, 1047, 1047, 1047,
                              1110, 1110, 1110, 1119, 1119, 1119)
                for ordinal, age in enumerate(debit_ages, 1):
                    if ordinal == 3:
                        if scenario == 'lost_radar':
                            lua.globals().target_radar = False
                            lua.execute('X4LAN_COMPANY_GUN_SOURCE.tick(seat, active)')
                            lua.globals().target_radar = True
                        if scenario == 'expired_roster':
                            lua.globals().pve_roster_fresh = False
                        if scenario in ('foreign_attack', 'hull_damage'):
                            reason = 'competing_attack' if scenario == 'foreign_attack' else 'hull_damage'
                            emit('BurstEnd', 1, reason, age, ordinal - 1, 0, 0, 1)
                    emit('BurstShield', 1, ordinal, age, 5750 - 26 * ordinal, 6400, 1)
                    self.assertFalse(ready(EPOCH, 943, '0x65', 1))
                emit('BurstEnd', 1, 'complete', 1678, 17, 5308, 6400, 1)
                self.assertFalse(ready(EPOCH, 943, '0x65', 1))
                self.assertFalse(ready(EPOCH, 943, '0x65', 16))
                self.assertFalse(ready(EPOCH, 943, '0x65', 18))
                self.assertFalse(ready(EPOCH, 943, '0x66', 17))
                self.assertEqual(ready(EPOCH, 943, '0x65', 17), 1 if expected_reason is None else None)
                logs = list(lua.globals().logs.values())
                direct = [line for line in logs if 'AUTH_COMPANY_GUN ' in line]
                bursts = [line for line in logs if 'AUTH_COMPANY_GUN_PVP_BURST ' in line]
                self.assertEqual(direct, [f'[X4LAN] AUTH_COMPANY_GUN {EPOCH}|1073|{target}|1'])
                if expected_reason is None:
                    self.assertEqual(bursts, [f'[X4LAN] AUTH_COMPANY_GUN_PVP_BURST {EPOCH}|1073|943|1|16'])
                else:
                    self.assertEqual(bursts, [])
                    self.assertTrue(any(f'declined|{expected_reason}|' in line for line in logs), logs)

    def test_native_competing_attack_diagnostics_leave_decline_and_scope_intact(self):
        source = ET.parse(GUN_CUE)
        victim = source.find(".//cue[@name='BurstAttacked']")
        attacker = source.find(".//cue[@name='BurstOtherWeapon']")
        victim_branch, accepted_component = victim.find('actions')
        self.assertEqual(victim_branch.tag, 'do_if')
        self.assertEqual(victim.find('conditions/event_object_attacked').attrib,
                         {'group': 'State.$burst_target'})
        self.assertEqual(victim.find('conditions/check_value').get('value'), 'State.$burst_open')
        self.assertEqual(attacker.find('conditions/check_value').get('value'),
                         'State.$burst_open and @event.param2 != killmethod.hitbybullet')
        self.assertEqual((accepted_component.tag, accepted_component.get('value')),
                         ('do_elseif', '@event.param3 != event.object'))
        witness, diagnostic = accepted_component
        self.assertEqual((witness.tag, witness.attrib),
                         ('set_value', {'name': 'State.$component_witness',
                                        'exact': '[State.$burst_window,player.age,event.param3]'}))
        self.assertEqual(diagnostic.tag, 'debug_text')
        self.assertIn('AUTH_PVP_SHIELD_TARGET_COMPONENT', diagnostic.get('text'))
        for cue, block in ((victim, victim_branch), (attacker, attacker.find('actions'))):
            with self.subTest(cue=cue.get('name')):
                diagnostic, decline, close = block
                self.assertEqual(diagnostic.tag, 'debug_text')
                self.assertIn(f'AUTH_PVP_SHIELD_COMPETING_ATTACK cue={cue.get("name")}', diagnostic.get('text'))
                for field in ('attacker_is_local=', 'method_is_bullet=', 'payload_matches_victim=',
                              'payload_first_matches_victim='):
                    self.assertIn(field, diagnostic.get('text'))
                for secret in ('$nonce', '$request', '$epoch', '$ticket'):
                    self.assertNotIn(secret, diagnostic.get('text'))
                self.assertEqual((decline.tag, decline.attrib),
                                 ('set_value', {'name': '$burst_result', 'exact': "'competing_attack'"}))
                self.assertEqual((close.tag, close.attrib), ('include_actions', {'ref': 'EndBurst'}))

    def test_attacker_notification_consumes_a_component_witness_once_without_emitting_a_contact(self):
        source = ET.parse(GUN_CUE)
        overlap = source.find(".//cue[@name='Contact']/actions/do_if[@value='$interrupted']")
        trial = overlap.find("do_if[@value='@State.$allow_target_component']")
        witness = trial.find("set_value[@name='$same_component']").get('exact')
        for check in ('@State.$component_witness.{1} == State.$burst_window',
                      '@State.$component_witness.{2} == player.age', '@State.$component_witness.{3} == $component'):
            self.assertIn(check, witness)
        condition = trial.find("set_value[@name='$paired']").get('exact')
        self.assertEqual(set(' '.join(condition.split()).split(' and ')),
                         {'$valid_target', 'event.object == $ship', 'event.param == $target', '$same_component',
                          '$component != $target', '@$component.parent == $target', '@$component.object == $target',
                          '@$gun.object == $ship', "@$gun.macro.id == 'weapon_gen_s_gatling_01_mk2_macro'",
                          'State.$paired_components lt 64'})
        reset, count, signal = overlap.find("do_if[@value='$paired']")
        self.assertEqual(reset.attrib, {'name': 'State.$component_witness', 'exact': 'null'})
        self.assertEqual(count.attrib, {'name': 'State.$paired_components', 'operation': 'add', 'exact': '1'})
        self.assertEqual(signal.get('name'), "'X4AuthorityCompanyGunSource.BurstComponent'")
        self.assertEqual(overlap.find('do_else/set_value').get('exact'), "'direct_overlap'")

    def test_target_component_acceptance_requires_explicit_shield_burst_opt_in(self):
        source = ET.parse(GUN_CUE)
        flag = "actions/set_value[@name='State.$allow_target_component']"
        initial = source.find(f".//cue[@name='State']/{flag}")
        arm = source.find(f".//cue[@name='Arm']/{flag}")
        self.assertEqual(initial.get('exact'), 'false')
        self.assertEqual(arm.get('exact'), 'State.$burst_enabled and @$args.$allow_target_component == true')

        for enabled, opt_in, expected in (
            (True, None, None),
            (True, False, None),
            (True, 'true', None),
            (False, True, None),
            (True, True, True),
        ):
            with self.subTest(shield_burst=enabled, component_trial=opt_in):
                lua = armed_observer(enabled=enabled, component_trial=opt_in)
                self.assertIs(lua.globals().arm_args.allow_target_component, expected)

    def test_native_competing_attack_requires_both_component_ownership_checks(self):
        source = ET.parse(GUN_CUE)
        guard = source.find(".//cue[@name='BurstAttacked']/actions/do_if")
        predicate = ' '.join(guard.get('value').split())
        # Substitute only MD comparisons and evaluate the guard's actual boolean logic.
        for comparison, value in (
            ('event.param != player.controlled', 'not local_attacker'),
            ('@event.param2 != killmethod.hitbybullet', 'not bullet'),
            ('@event.param3 != event.object', 'not direct'),
            ('State.$allow_target_component', 'trial_enabled'),
            ('event.object == State.$burst_victim', 'burst_victim'),
            ('@event.param3.parent == event.object', 'parent_matches'),
            ('@event.param3.object == event.object', 'object_matches'),
        ):
            predicate = predicate.replace(comparison, value)
        self.assertRegex(predicate, r'^[a-z_() ]+$')
        predicate = compile(predicate, str(GUN_CUE), 'eval')

        component = dict(local_attacker=True, bullet=True, direct=False, trial_enabled=True,
                         burst_victim=True, parent_matches=True, object_matches=True)
        for case, changes, declines in (
            ('attributed component', {}, False),
            ('disabled trial', {'trial_enabled': False}, True),
            ('wrong victim', {'burst_victim': False}, True),
            ('other attacker', {'local_attacker': False}, True),
            ('other method', {'bullet': False}, True),
            ('wrong parent', {'parent_matches': False}, True),
            ('wrong object', {'object_matches': False}, True),
            ('unattributed payload', {'parent_matches': False, 'object_matches': False}, True),
            ('direct hit with trial disabled',
             {'direct': True, 'trial_enabled': False, 'parent_matches': False, 'object_matches': False}, False),
        ):
            with self.subTest(case=case):
                self.assertIs(eval(predicate, {'__builtins__': {}}, component | changes), declines)

    def test_firing_without_contact_reports_only_accepted_notifications_and_flushes(self):
        for enabled in (False, True):
            with self.subTest(enabled=enabled):
                lua = armed_observer(enabled=enabled)
                lua.execute("""
                    gun = X4LAN_COMPANY_GUN_SOURCE
                    fire('BurstFired', 1, 1, '0x64', '0xc8', bolt, '0x300', round)
                    fire('BurstFired', 1, 2, '0x64', '0xc8', bolt, '0x301', round)
                    gun.tick(seat, active)
                    now = 2
                    fire('BurstFired', 1, 3, '0x64', '0xc8', bolt, '0x302', round)
                    fire('BurstFired', 1, 4, '0x64', '0xc8', bolt, '0x302', round)
                    gun.tick(seat, active)
                """)
                reports = [BOLT_REPORT + '2'] if enabled else []
                self.assertEqual(list(lua.globals().logs.values())[1:], reports)
                lua.execute('gun.stop(); gun.stop()')
                if enabled:
                    reports.append(BOLT_REPORT + '1')
                self.assertEqual(list(lua.globals().logs.values())[1:], reports)

    def test_many_fired_projectiles_do_not_add_damage_to_one_witnessed_hit(self):
        # Keep every fired round in the recording but model only the first shield debit.
        logs = replay_gun_pvp('single_debit')
        self.assertEqual(logs[1:], [
            f'[X4LAN] AUTH_COMPANY_GUN {EPOCH}|1073|1074|1',
            WINDOW_STATUS + 'declined|no_extra_debits|1|0',
        ])

    def test_partial_salvo_with_a_firing_pause_does_not_fund_the_next_window(self):
        lua = armed_observer()
        emit = lua.globals().fire
        bolt, projectile = lua.globals().bolt, lua.globals().round

        def fire_round(age, projectile_id):
            emit('BurstFired', 1, age, '0x64', '0xc8', bolt, hex(projectile_id), projectile)

        def open_window(window, age, shield):
            emit('Contact', EPOCH, 1073, 1074, '0x64', '0xc8', bolt)
            emit('BurstOpen', 1, 1074, '0x65', age, shield, 3600, window)

        for projectile_id, age in enumerate((910, 920, 930, 940), start=0x300):
            fire_round(age, projectile_id)
        open_window(7, 1000, 2366)
        emit('BurstShield', 1, 1, 1000, 2340, 3600, 7)
        fire_round(1320, 0x304)
        fire_round(1330, 0x305)
        emit('BurstShield', 1, 2, 1410, 2314, 3600, 7)
        emit('BurstShield', 1, 3, 1420, 2288, 3600, 7)
        emit('BurstEnd', 1, 'complete', 1710, 3, 2288, 3600, 7)

        # Only one fresh round can support the next window, even though
        # three rounds in the first window never caused an observed debit.
        fire_round(1720, 0x306)
        open_window(8, 1740, 2288)
        emit('BurstShield', 1, 1, 1740, 2262, 3600, 8)
        emit('BurstShield', 1, 2, 1750, 2236, 3600, 8)
        emit('BurstEnd', 1, 'complete', 2450, 2, 2236, 3600, 8)
        self.assertEqual(list(lua.globals().logs.values())[1:], [
            f'[X4LAN] AUTH_COMPANY_GUN {EPOCH}|1073|1074|1',
            f'[X4LAN] AUTH_COMPANY_GUN_PVP_BURST {EPOCH}|1073|1074|1|2',
            WINDOW_STATUS + 'closed|validated|3|2',
            f'[X4LAN] AUTH_COMPANY_GUN {EPOCH}|1073|1074|4',
            WINDOW_STATUS + 'declined|projectile_budget|2|0',
        ])

    def test_retained_debit_series_excludes_direct_and_uses_shared_sequence(self):
        logs = replay_gun_pvp('verify_shared_sequence')
        self.assertEqual(logs[1:], [
            f'[X4LAN] AUTH_COMPANY_GUN {EPOCH}|1073|1074|1',
            f'[X4LAN] AUTH_COMPANY_GUN_PVP_BURST {EPOCH}|1073|1074|1|8',
            WINDOW_STATUS + 'closed|validated|9|8',
            f'[X4LAN] AUTH_COMPANY_GUN {EPOCH}|1073|1074|10',
        ])

    def test_close_at_final_debit_requires_all_callbacks_and_matching_health(self):
        for end_age, debit_first, end_shield, expected in (
            (1710, True, 2314, 'closed|validated|2|1'),
            (1709, True, 2314, 'declined|close_timing|2|0'),
            (1710, False, 2314, 'declined|debit_sequence|2|0'),
            (1710, True, 2315, 'declined|health_mismatch|2|0'),
        ):
            with self.subTest(end_age=end_age, debit_first=debit_first, end_shield=end_shield):
                lua = armed_observer()
                emit = lua.globals().fire
                bolt, projectile = lua.globals().bolt, lua.globals().round
                emit('BurstFired', 1, 950, '0x64', '0xc8', bolt, '0x300', projectile)
                emit('BurstFired', 1, 960, '0x64', '0xc8', bolt, '0x301', projectile)
                emit('Contact', EPOCH, 1073, 1074, '0x64', '0xc8', bolt)
                emit('BurstOpen', 1, 1074, '0x65', 1000, 2366, 3600, 7)
                emit('BurstShield', 1, 1, 1000, 2340, 3600, 7)
                final_debit = ('BurstShield', 1, 2, 1710, 2314, 3600, 7)
                if debit_first:
                    emit(*final_debit)
                emit('BurstEnd', 1, 'complete', end_age, 2, end_shield, 3600, 7)
                if not debit_first:
                    emit(*final_debit)
                logs = list(lua.globals().logs.values())
                self.assertEqual(logs[-1], WINDOW_STATUS + expected)
                self.assertEqual(sum('GUN_PVP_BURST' in line for line in logs),
                                 int(expected.startswith('closed|')))

    def test_matched_component_notices_require_complete_sequence_and_stock_mounts(self):
        mount = '0xc9'
        match = (1, 7, 1, mount)
        for case, matches, close, count, reason in (
            ('second stock mount', [match], 'BurstComponentEnd', 1, 'validated'),
            ('two pairs from the same mount', [match, (1, 7, 2, mount)], 'BurstComponentEnd', 2, 'validated'),
            ('stale request ignored', [(2, 7, 1, mount), match], 'BurstComponentEnd', 1, 'validated'),
            ('missing pair', [], 'BurstComponentEnd', 1, 'component_sequence'),
            ('incomplete pairs', [match], 'BurstComponentEnd', 2, 'component_sequence'),
            ('duplicate pair', [match, match], 'BurstComponentEnd', 1, 'component_sequence'),
            ('out-of-order pair', [(1, 7, 2, mount)], 'BurstComponentEnd', 1, 'component_sequence'),
            ('pair count above bound', [(1, 7, i, mount) for i in range(1, 66)],
             'BurstComponentEnd', 65, 'component_sequence'),
            ('foreign window', [(1, 8, 1, mount)], 'BurstComponentEnd', 1, 'component_sequence'),
            ('malformed ordinal', [(1, 7, '0x1', mount)], 'BurstComponentEnd', 1, 'component_sequence'),
            ('malformed pair', [(1, 7, 1)], 'BurstComponentEnd', 1, 'invalid_callback'),
            ('malformed terminal count', [match], 'BurstComponentEnd', 'nan', 'component_sequence'),
            ('empty terminal count', [], 'BurstComponentEnd', 0, 'component_sequence'),
            ('mixed close protocol', [match], 'BurstEnd', None, 'component_sequence'),
            ('ordinary failed close preserves native reason', [match], 'BurstEnd', None, 'collision'),
            ('missing close', [match], None, None, 'end_missing'),
            ('unknown mount', [(1, 7, 1, '0xf0')], 'BurstComponentEnd', 1, 'weapon_changed'),
            ('second mount was modded', [match], 'BurstComponentEnd', 1, 'weapon_changed'),
            ('second mount changed before close', [match], 'BurstComponentEnd', 1, 'weapon_changed'),
            ('matched pair is not a projectile', [match], 'BurstComponentEnd', 1, 'projectile_budget'),
            ('opt-out ignores new callbacks', [match], 'BurstEnd', None, 'validated'),
        ):
            with self.subTest(case=case):
                lua = armed_observer(component_trial=case != 'opt-out ignores new callbacks')
                emit = lua.globals().fire
                bolt, projectile = lua.globals().bolt, lua.globals().round
                emit('BurstFired', 1, 950, '0x64', '0xc8', bolt, '0x300', projectile)
                if case != 'matched pair is not a projectile':
                    emit('BurstFired', 1, 960, '0x64', '0xc8', bolt, '0x301', projectile)
                emit('Contact', EPOCH, 1073, 1074, '0x64', '0xc8', bolt)
                emit('BurstOpen', 1, 1074, '0x65', 1000, 2366, 3600, 7)
                emit('BurstShield', 1, 1, 1000, 2340, 3600, 7)
                if case == 'second mount was modded':
                    lua.globals().modded_mount = int(mount, 16)
                for fields in matches:
                    emit('BurstComponent', *fields)
                self.assertEqual(list(lua.globals().logs.values())[1:], [
                    f'[X4LAN] AUTH_COMPANY_GUN {EPOCH}|1073|1074|1',
                ])
                emit('BurstShield', 1, 2, 1710, 2314, 3600, 7)
                if case == 'second mount changed before close':
                    lua.globals().modded_mount = int(mount, 16)
                if close:
                    result = 'collision' if reason == 'collision' else 'complete'
                    fields = (1, result, 1710, 2, 2314, 3600, 7)
                    if count is not None:
                        fields += (count,)
                    emit(close, *fields)
                    emit(close, *fields)
                else:
                    lua.execute('now=5; X4LAN_COMPANY_GUN_SOURCE.tick(seat, active)')
                logs = list(lua.globals().logs.values())
                paired_status = '[X4LAN] AUTH_PVP_SHIELD_COMPONENT_CONFIRMED '
                accepted_pair = reason == 'validated' and close == 'BurstComponentEnd'
                self.assertEqual([line for line in logs if line.startswith(paired_status)],
                                 [paired_status + f'window=7 pairs={count} debits=2'] if accepted_pair else [])
                self.assertEqual([line for line in logs if line.startswith(WINDOW_STATUS)], [
                    WINDOW_STATUS + ('closed|validated|2|1' if reason == 'validated' else f'declined|{reason}|2|0'),
                ])
                self.assertEqual([line for line in logs if 'AUTH_COMPANY_GUN_PVP_BURST' in line], [
                    f'[X4LAN] AUTH_COMPANY_GUN_PVP_BURST {EPOCH}|1073|1074|1|1',
                ] if reason == 'validated' else [])

    def test_default_off_has_no_diagnostic_or_inferred_records(self):
        self.assertFalse(any('GUN_PVP' in line or line.startswith(WINDOW_STATUS)
                             for line in replay_gun_pvp(enabled=False)))

    def test_declined_windows_give_one_reason_without_emitting_inferred_records(self):
        for modification, reason, debits in (
            ('no_roster', 'pilot_unavailable', 9),
            ('no_projectiles', 'projectile_budget', 9),
            ('early_end', 'close_timing', 9),
            ('gap', 'debit_sequence', 9),
            ('unbalanced_debit', 'health_mismatch', 9),
            ('collision', 'collision', 2),
            ('competing_attack', 'competing_attack', 2),
            ('invalid_native_debit', 'shield_invalid', 3),
            ('second_direct', 'direct_overlap', 9),
            ('new_pilot_lease', 'pilot_changed', 9),
            ('modded', 'weapon_changed', 9),
            ('wrong_end_health', 'health_mismatch', 9),
            ('late_timer', 'timer_late', 9),
            ('late_callback', 'close_timing', 9),
            ('missing_end', 'end_missing', 9),
            ('stop_without_end', 'shooter_changed', 9),
        ):
            with self.subTest(modification=modification):
                logs = replay_gun_pvp(modification)
                self.assertFalse(any('GUN_PVP' in line for line in logs))
                self.assertEqual([line for line in logs if line.startswith(WINDOW_STATUS)],
                                 [WINDOW_STATUS + f'declined|{reason}|{debits}|0'])

    def test_stale_native_callbacks_cannot_interrupt_or_duplicate_a_window(self):
        logs = replay_gun_pvp('stale_callbacks')
        self.assertEqual(sum('GUN_PVP' in line for line in logs), 1)
        self.assertEqual([line for line in logs if line.startswith(WINDOW_STATUS)],
                         [WINDOW_STATUS + 'closed|validated|9|8'])
