"""Private local contact placement with scripted MD replies and stock stream fencing."""
from pathlib import Path
import unittest

try:
    from lupa import luajit21
except ImportError:
    luajit21 = None

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = """
local module = dofile(ROOT .. '/src/authority/lua/company_radar_placement.lua')
local epoch, generation = ('a'):rep(32), ('b'):rep(32)
local time, actor, scope, roster, visible, available = 1, 17, 9, 11, false, true
local issue, report, handler, dispatch_ok, read_fault = {}, {}, nil, true, nil
local radar_available, radar_range, scope_requested_at = true, 1000, nil
local arrivals = {}
local retired, consumed
local consumer = module.new({
    retired_transit = function(index) if index == 2 then return retired end end,
    consume_transit = function(index, proof)
        if index ~= 2 or proof ~= retired or consumed then return false end
        retired, consumed = nil, proof
        return true
    end,
    on_arrival = function(index) arrivals[#arrivals + 1] = index end,
    epoch = epoch, lease = ('c'):rep(32), count = 8, own_index = 1,
    early_verify_trial = EARLY_VERIFY,
    clock = function() return time end,
    available = function() return available end,
    scope = function()
        return {own_actor = actor, own_index = 1, sector_macro = 'sector_a',
                revision = scope, requested_at = scope_requested_at or time - .03, radar_range_m = radar_range}
    end,
    roster = function(index, revision) return index == 2 and revision == roster end,
    visible = function() return visible end,
    parse_actor = function(s) return tonumber(s) end,
    radar_check = function(own, target, destination_sector, position, radius)
        assert(own == actor and target == 40 and destination_sector == 49)
        return radar_available and position.x^2 + position.y^2 + position.z^2 <= radius^2
    end,
    register = function(callback) handler = callback; return true end,
    issue = function(control, args)
        issue[#issue + 1] = {control, args}
        if control == 'Read' and read_fault == 'error' then error('untrusted native error') end
        if control == 'Read' and read_fault == 'failed' then return false end
        return control ~= 'Dispatch' or dispatch_ok
    end,
    report = function(status, request) report[#report + 1] = {status, request} end,
})
local function offer(sector_visit, roster_override)
    return {'RADAR_CONTACT',epoch,'2','HVC-420',generation,'sector_a', tostring(sector_visit or 4),'23',
            '120','0','0',tostring(scope),tostring(time + .4),tostring(roster_override or roster)}
end
local function reply(control, status, position, target, age, target_ref, target_sector, destination_ref)
    local id = issue[#issue][2].request_id
    local values = {id,control,status,generation,4}
    if position then
        for _,v in ipairs({epoch,1,('0x%x'):format(actor),destination_ref or '0x31','sector_a',0,0,0,1000,
                2,target or '0x28','HVC-420',target_ref or '0x31',target_sector or 'sector_a',position,0,0,age or 90}) do
            values[#values + 1] = v
        end
    end
    handler(nil,table.concat(values,'|'))
end

local function begin_placement(cross_sector)
    assert(consumer:offer(offer()))
    consumer:tick(true)
    if cross_sector then
        reply('Read','CANDIDATE',10,'0x28',90,'0x32','sector_b')
    else
        reply('Read','CANDIDATE',1200,'0x28',90)
    end
    consumer:tick(true)
    assert(#issue == 2 and issue[2][1] == 'Dispatch')
end

local function verify_placement(cross_sector)
    begin_placement(cross_sector)
    reply('Dispatch','DISPATCHED')
    time = 1.71
    consumer:tick(true)
    reply('Verify','VERIFIED',120,'0x28',91)
    assert(report[1][1] == 'verified')
    visible = true
end

local function arrival_binding()
    return {epoch=epoch,index=2,actor='0x28',code='HVC-420',sector_macro='sector_a',generation=generation}
end

local function arrival_sample(sequence)
    return {epoch=epoch,index=2,generation=generation,sector_macro='sector_a',
            sequence=sequence or 24,x=300,y=0,z=0,real_velocity={x=1200,y=0,z=0}}
end

local function returning_pilot()
    retired = {actor='0x28', zone='0x44062', slot='cockpit', index=2, code='HVC-420',
               generation=generation, epoch=epoch, sector_macro='sector_a', sequence=345, lease=1, game_time=87}
    local row = offer(4)
    row[8], row[15] = '1448', '1444'
    return row
end

local function transit_reply(change)
    local fields = {issue[1][2].request_id,'Read','TRANSIT_CANDIDATE',generation,4,epoch,1,
                    '0x11','0x31','sector_a',0,0,0,1000,2,'0x28','HVC-420','0x44062',1,90}
    if change then fields[change[1]] = change[2] end
    handler(nil, table.concat(fields,'|'))
end

"""


@unittest.skipIf(luajit21 is None, 'LuaJIT available through lupa')
class CompanyRadarPlacementTests(unittest.TestCase):
    def execute(self, scenario, *, early_verify=None, witness=False):
        lua = luajit21.LuaRuntime()
        lua.globals().ROOT = str(ROOT)
        lua.globals().EARLY_VERIFY = early_verify
        fixture = FIXTURE
        if witness:
            fixture = fixture.replace('local consumer = module.new({', """
                local rows, sink_failed = {}, false
                local consumer = module.new({
                    witness_sink = function(row)
                        if sink_failed then error('diagnostics unavailable') end
                        rows[#rows + 1] = row
                    end,
            """)
        lua.execute(fixture + scenario)

    def test_return_needs_a_later_sector_visit_and_the_original_retirement(self):
        self.execute("""
            for _, edit in ipairs({{15,nil},{15,'0'},{15,'345'},{15,'1449'},
                                   {7,'0'},{7,'1'},{5,('e'):rep(32)},{4,'KHI-630'}}) do
                local row = returning_pilot()
                row[edit[1]] = edit[2]
                consumer:offer(row)
                consumer:tick(true)
                assert(#issue == 0 and not consumed)
            end
            local outgoing = returning_pilot()
            outgoing[7], outgoing[8], outgoing[15] = '0', '307', nil
            consumer:offer(outgoing)
            consumer:tick(true)
            assert(#issue == 0)
            consumer:offer(returning_pilot())
            consumer:tick(true)
            assert(#issue == 1 and issue[1][2].visit_start == 1444 and issue[1][2].retired_sequence == 345)
            transit_reply()
            returning_pilot() -- identical fields, but a new lease object
            consumer:tick(true)
            assert(#issue == 1 and not consumed)
        """)

    def test_reject_foreign_highway_and_invalid_or_stale_proofs(self):
        for field, value in ((3, 'CANDIDATE'), (8, '0x12'), (16, '0x29'), (18, '0xbeef'),
                             (19, '2'), (20, '86'), (21, 'extra')):
            with self.subTest(field=field):
                self.execute(f"""
                    consumer:offer(returning_pilot())
                    consumer:tick(true)
                    transit_reply({{{field},'{value}'}})
                    consumer:tick(true)
                    assert(#issue == 1 and not consumed)
                """)

    def test_transit_requires_a_normal_readback_before_motion_resumes(self):
        self.execute("""
            local row = returning_pilot()
            consumer:offer(row)
            consumer:tick(true)
            transit_reply()
            consumer:tick(true)
            assert(issue[2][1] == 'Dispatch' and consumed and not retired)
            reply('Dispatch','DISPATCHED')
            time = 1.08
            consumer:tick(true)
            assert(issue[3][1] == 'Verify' and #arrivals == 0)
            reply('Verify','UNCONFIRMED')
            time = 1.71
            consumer:tick(true)
            reply('Verify','VERIFIED',120,'0x28',91)
            assert(#arrivals == 1 and report[1][1] == 'verified')
            visible = true
            assert(consumer:arrival(arrival_binding(), arrival_sample(1449), time))
            visible = false
            row[13] = tostring(time + .4)
            consumer:offer(row)
            consumer:tick(true)
            assert(#issue == 4)
        """, early_verify=True)

    def test_visible_alignment_requires_a_free_contact_without_pending_arrival(self):
        self.execute("""
            local binding = arrival_binding()
            assert(not consumer:allows_visible_alignment(binding))
            verify_placement(false)
            assert(consumer:allows_visible_alignment(binding))
            visible = false
            assert(not consumer:allows_visible_alignment(binding))
        """)
        self.execute("""
            verify_placement(true)
            local binding = arrival_binding()
            assert(not consumer:allows_visible_alignment(binding))
            local proof = assert(consumer:arrival(binding, arrival_sample(), time))
            assert(not consumer:allows_visible_alignment(binding))
            assert(consumer:consume_arrival(proof))
            assert(consumer:allows_visible_alignment(binding))
        """)

    def test_only_verified_cross_sector_arrivals_request_a_radar_refresh(self):
        self.execute("""
            verify_placement(true)
            assert(#arrivals == 1 and arrivals[1] == 2)
            reply('Verify','VERIFIED',120,'0x28',91)
            assert(#arrivals == 1)
        """)
        self.execute("verify_placement(false); assert(#arrivals == 0)")
        self.execute("""
            begin_placement(true)
            reply('Dispatch','DISPATCHED')
            time = 1.71
            consumer:tick(true)
            reply('Verify','VERIFIED',120,'0x29',91)
            assert(#arrivals == 0)
        """)

    def test_trial_witness_correlates_accepted_offers_and_preserves_the_native_report(self):
        self.execute("""
            local expired = offer()
            expired[13] = tostring(time)
            assert(not consumer:offer(expired))
            verify_placement(true)
            assert(table.concat(rows, '\\n') == table.concat({
                'lua_offer|expired|1|-|2|23|4',
                'lua_offer|eligible|1|-|2|23|4',
                'md_read_issue|submitted|1|1|2|23|4',
                'md_read_receipt|candidate|1|1|2|23|4',
                'md_read_gate|eligible|1|1|2|23|4',
                'md_dispatch_issue|submitted|1|1|2|23|4',
            }, '\\n'))
            assert(#report == 1 and #issue == 3)
        """, witness=True)

    def test_trial_witness_separates_read_faults_from_an_expired_or_changed_guard(self):
        for action, expected in (
                ("reply('Read','REFUSED')", 'md_read_receipt|native_refused'),
                ("reply('Read','DUPLICATE')", 'md_read_receipt|native_duplicate'),
                ("reply('Read','sensitive_text')", 'md_read_receipt|invalid_receipt'),
                ("reply('Read','CANDIDATE')", 'md_read_receipt|invalid_candidate'),
                ("reply('Read','CANDIDATE',900)", 'md_read_receipt|already_in_range'),
                ("radar_range=100; reply('Read','CANDIDATE',1200)", 'md_read_receipt|destination_out_of_range'),
                ("time=1.41; reply('Read','CANDIDATE',1200)", 'md_read_receipt|expired'),
                ('time=1.41; consumer:tick(true)', 'md_read_wait|expired'),
                ("reply('Read','CANDIDATE',1200); roster=12", 'md_read_gate|roster_changed'),
                ("reply('Read','CANDIDATE',1200); time=1.41", 'md_read_gate|expired'),
                ("reply('Read','CANDIDATE',1200); scope_requested_at=.5", 'md_read_gate|scope_stale'),
        ):
            with self.subTest(expected=expected):
                self.execute(f"""
                    assert(consumer:offer(offer()))
                    consumer:tick(true)
                    {action}
                    consumer:tick(true)
                    assert(rows[#rows]:find('{expected}|',1,true) == 1)
                    assert(not table.concat(rows):find('sensitive_text',1,true))
                    assert(#report == 0 and #issue == 1)
                """, witness=True)

    def test_only_the_private_x4_adapter_writes_the_stage_log(self):
        self.execute("""
            local lines = {}
            DebugError = function(row) lines[#lines + 1] = row end
            assert(not consumer:offer(offer(4, 10)) and #lines == 0)
            X4LAN_RESOLVE_STRING = {parse_hex=tonumber}
            RegisterEvent = function() return true end
            local trial = module.new_x4({
                epoch=epoch, lease=('c'):rep(32), count=8, own_index=1,
                clock=function() return time end, available=function() return false end,
            })
            assert(not trial:offer(offer()))
            assert(#lines == 1 and lines[1] == '[X4LAN] PRIVATE_GATE_RADAR_STAGE lua_offer|unavailable|1|-|2|23|4')
        """)

    def test_trial_witness_caps_rejections_and_preserves_read_drain_on_failure(self):
        self.execute("""
            for i = 1, 200 do assert(not consumer:offer(offer(4, 10))) end
            assert(#rows == 16 and rows[1] == 'lua_offer|roster_changed|1|-|2|23|4')
            for i = 1, 40 do
                assert(consumer:offer(offer()))
                consumer:tick(true)
                reply('Read','REFUSED')
            end
            assert(#rows == 64 and #issue == 40 and #report == 0)
        """, witness=True)
        self.execute("""
            sink_failed = true
            verify_placement(true)
            assert(#rows == 0 and #report == 1 and #issue == 3)
        """, witness=True)
        self.execute("""
            for _, fault in ipairs({'failed','error'}) do
                read_fault = fault
                assert(consumer:offer(offer()))
                consumer:tick(true)
                assert(rows[#rows]:find('md_read_issue|issue_' .. fault .. '|',1,true) == 1)
                assert(not consumer:offer(offer()))
                assert(rows[#rows]:find('lua_offer|draining_read|',1,true) == 1)
                reply('Read','REFUSED')
            end
            assert(#issue == 2 and #report == 0)
        """, witness=True)

    def test_early_inter_sector_verify_uses_elapsed_time_since_dispatch_receipt(self):
        self.execute("""
            begin_placement(true)
            time = 1.110
            consumer:tick(true)
            reply('Dispatch','DISPATCHED')
            time = 1.159
            consumer:tick(true)
            assert(#issue == 2)
            time = 1.161
            consumer:tick(true)
            assert(#issue == 3 and issue[3][1] == 'Verify' and issue[3][2] == issue[2][2])
            reply('Verify','VERIFIED',120,'0x28',91)
            assert(#report == 1 and report[1][1] == 'verified')
            time = 1.71
            consumer:tick(true)
            assert(#issue == 3 and not consumer:offer(offer()))
        """, early_verify=True)

    def test_bound_early_unconfirmed_allows_one_scheduled_read_and_no_warp_retry(self):
        for terminal_status in ('VERIFIED', 'UNCONFIRMED'):
            with self.subTest(terminal_status=terminal_status):
                self.execute(f"""
                    begin_placement(true)
                    reply('Dispatch','DISPATCHED')
                    time = 1.06
                    consumer:tick(true)
                    assert(#issue == 3 and issue[3][1] == 'Verify')
                    reply('Verify','UNCONFIRMED')
                    time = 1.69
                    consumer:tick(true)
                    assert(#report == 0 and #issue == 3 and consumer:holds(2))
                    time = 1.71
                    consumer:tick(true)
                    assert(#issue == 4 and issue[4][1] == 'Verify' and issue[4][2] == issue[2][2])
                    if '{terminal_status}' == 'VERIFIED' then
                        reply('Verify','VERIFIED',120,'0x28',91)
                        assert(#report == 1 and report[1][1] == 'verified')
                    else
                        reply('Verify','UNCONFIRMED')
                        assert(#report == 1 and report[1][1] == 'uncertain')
                    end
                    time = 2
                    consumer:tick(true)
                    assert(#issue == 4)
                """, early_verify=True)

    def test_early_verify_does_not_retry_lost_or_malformed_native_replies(self):
        for response, initial_issue_count in (
            ("", 2),
            ("reply('Dispatch','DISPATCHED')", 3),
            ("reply('Verify','UNCONFIRMED',120,'0x28',91)", 3),
            ("handler(nil, '4|Verify|UNCONFIRMED|' .. generation .. '|4')", 3),
        ):
            with self.subTest(response=response):
                self.execute(f"""
                    begin_placement(true)
                    if {initial_issue_count} == 3 then reply('Dispatch','DISPATCHED') end
                    time = 1.06
                    consumer:tick(true)
                    {response}
                    time = 1.71
                    consumer:tick(true)
                    assert(#issue == {initial_issue_count})
                    time = 3.01
                    consumer:tick(true)
                    assert(#issue == {initial_issue_count} and #report == 1 and report[1][1] == 'uncertain')
                """, early_verify=True)

    def test_scheduled_verify_reply_past_dispatch_deadline_is_fenced_before_tick(self):
        self.execute("""
            begin_placement(true)
            reply('Dispatch','DISPATCHED')
            time = 1.71
            consumer:tick(true)
            assert(#issue == 3 and issue[3][1] == 'Verify')
            time = 3.01
            reply('Verify','VERIFIED',120,'0x28',91)
            assert(#report == 1 and report[1][1] == 'uncertain')
            consumer:tick(true)
            assert(#issue == 3 and not consumer:offer(offer(5)))
        """)

    def test_early_trial_fences_a_late_native_reply_before_next_tick(self):
        for fallback, response in (
            (False, "reply('Verify','VERIFIED',120,'0x28',91)"),
            (False, "reply('Verify','UNCONFIRMED')"),
            (True, "reply('Verify','VERIFIED',120,'0x28',91)"),
        ):
            with self.subTest(fallback=fallback, response=response):
                self.execute(f"""
                    begin_placement(true)
                    reply('Dispatch','DISPATCHED')
                    time = 1.06
                    consumer:tick(true)
                    assert(#issue == 3 and issue[3][1] == 'Verify')
                    if {str(fallback).lower()} then
                        reply('Verify','UNCONFIRMED')
                        time = 1.71
                        consumer:tick(true)
                        assert(#issue == 4 and issue[4][1] == 'Verify')
                    end
                    local expected_issues = #issue
                    time = 3.01
                    -- Lua event arrives first with a still-current scope.
                    {response}
                    assert(#report == 1 and report[1][1] == 'uncertain')
                    consumer:tick(true)
                    assert(#issue == expected_issues and not consumer:offer(offer(5)))
                """, early_verify=True)

    def test_early_verify_fences_on_scope_loss_or_mismatched_target(self):
        for change in (
            "scope = 10; reply('Verify','UNCONFIRMED')",
            "reply('Verify','VERIFIED',120,'0x29',91)",
        ):
            with self.subTest(change=change):
                self.execute(f"""
                    begin_placement(true)
                    reply('Dispatch','DISPATCHED')
                    time = 1.06
                    consumer:tick(true)
                    assert(#issue == 3 and issue[3][1] == 'Verify')
                    {change}
                    time = 1.71
                    consumer:tick(true)
                    assert(#issue == 3 and #report == 1 and report[1][1] == 'uncertain')
                """, early_verify=True)

    def test_default_and_same_sector_keep_scheduled_verify(self):
        for early_verify, cross_sector in ((None, True), (False, True), (True, False)):
            with self.subTest(early_verify=early_verify, cross_sector=cross_sector):
                self.execute(f"""
                    begin_placement({str(cross_sector).lower()})
                    reply('Dispatch','DISPATCHED')
                    time = 1.06
                    consumer:tick(true)
                    assert(#issue == 2)
                    time = 1.71
                    consumer:tick(true)
                    assert(#issue == 3 and issue[3][1] == 'Verify')
                    reply('Verify','VERIFIED',120,'0x28',91)
                    assert(#report == 1 and report[1][1] == 'verified')
                """, early_verify=early_verify)

    def test_early_option_does_not_replace_an_already_due_verify(self):
        self.execute("""
            begin_placement(true)
            reply('Dispatch','DISPATCHED')
            time = 1.71
            consumer:tick(true)
            assert(#issue == 3 and issue[3][1] == 'Verify')
            reply('Verify','UNCONFIRMED')
            time = 1.8
            consumer:tick(true)
            assert(#issue == 3 and #report == 1 and report[1][1] == 'uncertain')
        """, early_verify=True)

    def test_native_velocity_claims_fence_only_the_same_pilot(self):
        lua = luajit21.LuaRuntime()
        lua.globals().ROOT = str(ROOT)
        lua.execute((ROOT / 'tests/authority_radar_placement_velocity_claims.lua').read_text())

    def test_read_dispatch_and_later_readback_are_bound_and_single_use(self):
        self.execute("""
            assert(not consumer:offer(offer(4, 10)))
            visible = true
            assert(not consumer:offer(offer()))
            visible = false
            assert(consumer:offer(offer()) and not consumer:offer(offer()))
            consumer:tick(true)
            assert(#issue == 1 and issue[1][1] == 'Read')
            reply('Read','CANDIDATE',1200)
            assert(#issue == 1 and not consumer:holds(2))
            consumer:tick(true)
            assert(#issue == 2 and issue[2][1] == 'Dispatch' and issue[2][2] == issue[1][2])
            assert(consumer:holds(2) and not consumer:holds(3))
            reply('Dispatch','DISPATCHED')
            consumer:tick(true)
            assert(#issue == 2)
            time = 1.71
            consumer:tick(true)
            assert(#issue == 3 and issue[3][1] == 'Verify' and issue[3][2] == issue[1][2])
            reply('Verify','VERIFIED',122,'0x28',91)
            assert(#report == 1 and report[1][1] == 'verified' and report[1][2].measured.x == 122)
            assert(not consumer:holds(2) and not consumer:offer(offer()) and not consumer:offer(offer(3)))
            assert(consumer:offer(offer(5)))
        """)

    def test_scope_roster_helm_and_expiry_recheck_before_dispatch(self):
        for loss in ('scope = 10', 'roster = 12', 'actor = 18', 'available = false', 'time = 1.41',
                     'visible = true', 'consumer:gap()'):
            with self.subTest(loss=loss):
                self.execute("""
                    assert(consumer:offer(offer()))
                    consumer:tick(true)
                    reply('Read','CANDIDATE',1200)
                """ + loss + """
                    consumer:tick(true)
                    assert(#issue == 1 and #report == 0 and not consumer:holds(2))
                """)

    def test_uncertain_dispatch_or_inconsistent_native_readback_is_fenced(self):
        for failed_send in (False, True):
            with self.subTest(failed_send=failed_send):
                self.execute(f"""
                    assert(consumer:offer(offer()))
                    consumer:tick(true)
                    reply('Read','CANDIDATE',1200)
                    dispatch_ok = {str(not failed_send).lower()}
                    consumer:tick(true)
                    if dispatch_ok then
                        reply('Dispatch','DISPATCHED')
                        time = 1.71
                        consumer:tick(true)
                        reply('Verify','VERIFIED',120,'0x29',91)
                    end
                    assert(#report == 1 and report[1][1] == 'uncertain')
                    assert(not consumer:holds(2) and not consumer:offer(offer(5)))
                """)

    def test_initial_sector_visit_is_valid_but_a_native_in_range_hull_is_not_moved(self):
        self.execute("""
            local valid = offer(0)
            valid[13] = '1.501'
            assert(not consumer:offer(valid))
            assert(consumer:offer(offer(0)))
            consumer:tick(true)
            assert(issue[1][2].sector_revision == 0)
        """)
        self.execute("""
            assert(consumer:offer(offer()))
            consumer:tick(true)
            reply('Read','CANDIDATE',900)
            consumer:tick(true)
            assert(#issue == 1 and not consumer:holds(2))
        """)

    def test_stale_hull_can_move_from_another_frame_but_must_verify_in_destination(self):
        for fields, expected in (
            ("120, '0x28', 91, '0x31', 'sector_a'", "verified"),
            ("120, '0x28', 91, '0x32', 'sector_b'", "uncertain"),
            ("120, '0x28', 91, '0x32', 'sector_a', '0x32'", "uncertain"),
        ):
            with self.subTest(fields=fields):
                self.execute(f"""
                    assert(consumer:offer(offer()))
                    consumer:tick(true)
                    -- Old coordinates look close only when wrongly compared across frames.
                    reply('Read','CANDIDATE',10,'0x28',90,'0x32','sector_b')
                    consumer:tick(true)
                    assert(#issue==2 and issue[2][1]=='Dispatch')
                    assert(issue[1][2].source==nil and issue[1][2]==issue[2][2])
                    reply('Dispatch','DISPATCHED')
                    time=1.71
                    consumer:tick(true)
                    assert(#issue==3 and issue[3][1]=='Verify' and issue[1][2]==issue[3][2])
                    reply('Verify','VERIFIED',{fields})
                    assert(#report==1 and report[1][1]=='{expected}')
                """)

    def test_cross_sector_arrival_claim_waits_for_a_new_sample_with_velocity(self):
        self.execute("""
            verify_placement(true)
            local binding = arrival_binding()
            time = 1.75
            assert(not consumer:arrival(binding, arrival_sample(23), time))
            assert(not consumer:arrival(binding, arrival_sample(), 1.70))
            assert(not consumer:arrival(binding, arrival_sample(), time + .01))
            local sample = arrival_sample()
            sample.real_velocity = nil
            local waiting = assert(consumer:arrival(binding, sample, time))
            assert(not consumer:consume_arrival(waiting))
            sample.real_velocity = {x=1200,y=0,z=0}
            assert(not consumer:arrival(binding, sample, time))
            time = 2.30
            sample.sequence = 25
            local token = assert(consumer:arrival(binding, sample, time))
            assert(token == consumer:arrival(binding, sample, time))
            assert(not consumer:consume_arrival(waiting) and not consumer:consume_arrival({}))
            assert(consumer:consume_arrival(token))
            assert(not consumer:consume_arrival(token) and not consumer:arrival(binding, arrival_sample(26), time))
        """)

    def test_same_sector_verification_never_authorizes_cross_sector_arrival(self):
        self.execute("""
            verify_placement(false)
            assert(not consumer:arrival(arrival_binding(), arrival_sample(), time))
        """)

    def test_arrival_disallows_replacement_invalid_radar_and_stale_receipt(self):
        for loss in (
            "binding.actor = '0x29'", "binding.code = 'TGT-999'", "binding.sector_macro = 'sector_b'",
            "sample.generation = ('e'):rep(32)", "scope = scope + 1", "roster = roster + 1",
            "radar_range = 299", "radar_available = false", "visible = false", "time = 3.72",
            "received_at = time - .26",
        ):
            with self.subTest(loss=loss):
                self.execute("""
                    verify_placement(true)
                    time = 2
                    local binding, sample, received_at = arrival_binding(), arrival_sample(), time
                """ + loss + """
                    assert(not consumer:arrival(binding, sample, received_at))
                """)

    def test_arrival_rechecks_loss_at_the_one_time_claim(self):
        for loss in (
            'consumer:gap()', 'consumer:tick(false)', 'scope = scope + 1', 'roster = roster + 1',
            'available = false', 'actor = 18', 'radar_available = false', 'visible = false',
            'time = time + .251', 'time = time - .01', 'scope_requested_at = 0/0',
            'scope_requested_at = time - .251',
            'assert(consumer:withdraw_arrival(2, generation))',
            'visible = false; assert(consumer:offer(offer(5)))',
        ):
            with self.subTest(loss=loss):
                self.execute("""
                    verify_placement(true)
                    local token = assert(consumer:arrival(arrival_binding(), arrival_sample(), time))
                    assert(not consumer:withdraw_arrival(2, ('f'):rep(32)))
                """ + loss + """
                    assert(not consumer:consume_arrival(token))
                """)

    def test_newer_arrival_invalidates_older_proof_and_rejects_mutated_sample(self):
        self.execute("""
            verify_placement(true)
            local binding, sample = arrival_binding(), arrival_sample()
            local initial = assert(consumer:arrival(binding, sample, time))
            sample.real_velocity.x = 800
            assert(not consumer:arrival(binding, sample, time))
            time = 1.82
            sample.sequence = 25
            sample.real_velocity = nil
            local waiting = assert(consumer:arrival(binding, sample, time))
            assert(not consumer:consume_arrival(initial) and not consumer:consume_arrival(waiting))
            time = 1.90
            assert(consumer:consume_arrival(assert(consumer:arrival(binding, arrival_sample(26), time))))
        """)

    def test_cancelled_read_must_drain_before_a_new_native_request(self):
        self.execute("""
            assert(consumer:offer(offer()))
            consumer:tick(true)
            consumer:gap()
            assert(not consumer:offer(offer(5)))
            reply('Read','CANDIDATE',1200)
            assert(#issue==1 and #report==0)
            assert(consumer:offer(offer(5)))
            consumer:tick(true)
            assert(#issue==2 and issue[2][1]=='Read')
        """)

    def test_stream_accepts_only_its_private_prefix_and_holds_only_target_playback(self):
        self.execute("""
            local stream = dofile(ROOT .. '/src/authority/lua/company_observer_stream.lua')
            local bound = {epoch=epoch,index=2,sector_macro='sector_a',actor='0x28',code='HVC-420'}
            local second = {epoch=epoch,index=3,sector_macro='sector_a',actor='0x29',code='ABC-123'}
            local function reader(b)
                return {tick=function() return b end,current=function() return b end,
                        is_active_pilot=function(_,i) return i==2 end,close=function() end}
            end
            local readers = {cockpit=reader(bound), cockpit2=reader(second), map=reader()}
            local sent, accepted, viewed, holding = {}, 0, {}, true
            local contact = table.concat(offer(), '|')
            local packets = {'other|' .. contact, 'C|p|' .. contact}
            local net = {send=function(_,p) sent[#sent+1]=p; return true end,
                         receive=function() return table.remove(packets,1) end}
            local roster = {current_contact_scope=function() end, clear_contact_scope=function() end}
            local playback = {view=function(_,b,_,slot) viewed[slot]=b end,tick=function() end}
            local function construct(_, _, is_visible)
                assert(is_visible(2) and not is_visible(1))
                return {offer=function(_,row) assert(#row==14); accepted=accepted+1 end,
                        holds=function(_,i,actor)
                            assert(actor == (i == 2 and bound.actor or second.actor))
                            return holding and i==2
                        end, tick=function() end}
            end
            local original=stream.new(readers,epoch,net,'C|p|',function() return time end,playback,roster,
                nil,nil,nil,nil,{nonce=('c'):rep(32),index=1})
            original:tick(true,true)
            assert(accepted==0 and viewed.cockpit==bound)
            packets={'other|' .. contact,'C|p|' .. contact}
            local trial=stream.new(readers,epoch,net,'C|p|',function() return time end,playback,roster,
                nil,nil,nil,nil,{nonce=('c'):rep(32),index=1,placement=construct})
            trial:tick(true,true)
            assert(accepted==1 and viewed.cockpit==nil and viewed.cockpit2==second)
            holding=false
            trial:tick(true,true)
            assert(viewed.cockpit==bound and viewed.cockpit2==second)
        """)
