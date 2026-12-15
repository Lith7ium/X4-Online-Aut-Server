"""Apply and independently observe admitted cockpit motion in a verified Company ship."""
import math
import re
import secrets
import select
import socket
import time

from authority_tcp_job_client_live import socket_owner

from authority.company_ships import read_company_ship_catalogue
from authority.experimental_tcp_motion import ORIENTATION_AXES

_SHIP_CODE = re.compile(r'[A-Z0-9]{3}-[A-Z0-9]{3}')
_INSPECT_UNAVAILABLE = frozenset({
    'SHIP_NOT_COMPANY_OPERATIONAL', 'PLAYER_CONTEXT', 'PILOT_PRESENT',
    'DOCKING_OR_STORED', 'FRAME_INVALID',
})


class ShipUnavailable(ValueError):
    """The native bridge confirmed the ship unavailable before writing."""


class DrainedInspection(ValueError):
    """A late origin inspection completed with no authorization to write."""


class TransferNotVisible(ValueError):
    """The verifier still sees the ship outside the expected destination sector."""


class VerificationDisagreement(ValueError):
    """The expected ship answered, but its two position reads disagree."""

    def __init__(self, index, md, ui):
        super().__init__(f'independent pose readers disagree for ship {index}: {md}, {ui}')
        self.md = md
        self.ui = ui


_SUCCESS = {'inspect': 'INSPECTED', 'locate': 'LOCATED', 'apply': 'DISPATCHED',
            'transfer': 'DISPATCHED', 'verify': 'OBSERVED'}
_READ_ACTIONS = {'inspect', 'locate', 'verify'}
_WRITE_ACTIONS = {'apply', 'transfer'}
_MOVEMENT_PROOF_VERSION = 2
# Compare sector-space metres. Native UI coordinates use single precision.
READBACK_METRES = 1.0
ATTITUDE_TOLERANCE = math.radians(.1)
VERIFY_TIMEOUT_SECONDS = 4.0
INSPECT_TIMEOUT_SECONDS = 10.0
_ACTOR = re.compile(r'0[xX][0-9a-fA-F]{1,16}')
_TOKEN = re.compile(r'[0-9a-f]{32}')
_SECTOR = re.compile(r'[A-Za-z0-9_]{1,128}')


def _xyz(values):
    xyz = tuple(float(v) for v in values)
    if len(xyz) != 3 or not all(math.isfinite(n) and abs(n) <= 1e7 for n in xyz):
        raise ValueError('invalid company ship coordinates')
    return xyz


def _pilot_angles(sample):
    attitude = sample.get('orientation')
    if (sample.get('version') != 4 or type(attitude) is not dict or set(attitude) != set(ORIENTATION_AXES)
            or any(type(v) not in (int, float) or not -math.tau <= v <= math.tau for v in attitude.values())):
        raise ValueError('company attitude trial requires a v4 pilot orientation in radians')
    return tuple(attitude[axis] for axis in ORIENTATION_AXES)


def _rotation_quaternion(angles):
    """Use X4's Ry(yaw) * Rx(-pitch) * Rz(-roll) sector basis, as in motion_buffer.lua."""
    yaw, pitch, roll = (angle / 2 for angle in angles)
    cy, sy = math.cos(yaw), math.sin(yaw)
    cp, sp = math.cos(pitch), math.sin(pitch)
    cr, sr = math.cos(roll), math.sin(roll)
    return (-cy*sp*cr - sy*cp*sr, sy*cp*cr - cy*sp*sr,
            sy*sp*cr - cy*cp*sr, cy*cp*cr + sy*sp*sr)


def _angular_distance(first, second):
    expected = _rotation_quaternion(first)
    actual = _rotation_quaternion(second)
    # q and -q represent the same rotation. The shorter chord remains
    # accurate for nearly equal poses where the dot product rounds to one.
    chord = min(math.dist(expected, actual), math.dist(expected, tuple(-v for v in actual)))
    return 4 * math.asin(chord / 2)


def _attitude_matches(sample, reply):
    return _angular_distance(_pilot_angles(sample), reply['attitude_rad']) <= ATTITUDE_TOLERANCE


def _report_xyz(values):
    if type(values) not in (list, tuple) or any(type(value) not in (int, float) for value in values):
        raise ValueError('invalid reported company ship coordinates')
    return _xyz(values)


def _readback_error(target, md, ui):
    return max(math.dist(target, md), math.dist(target, ui))


def _observed_move(before, target, md, ui, *, changed_sector=False):
    # Positions in different sectors use different origins. Arrival in the
    # verified destination frame establishes movement even at identical xyz.
    return ((changed_sector or min(math.dist(before, point) for point in (target, md, ui)) > READBACK_METRES)
            and _readback_error(target, md, ui) <= READBACK_METRES
            and math.dist(md, ui) <= READBACK_METRES)


class GamePoseChannel:
    """A single in-flight command to the owned game. Never replay an uncertain write."""

    def __init__(self, epoch, *, read_radar_range=False, inspect_timing=False, trial_company_attitude=False):
        if type(trial_company_attitude) is not bool:
            raise ValueError('invalid company attitude setting')
        self.trial_company_attitude = trial_company_attitude
        if type(read_radar_range) is not bool:
            raise ValueError('invalid native radar reading setting')
        if type(inspect_timing) is not bool:
            raise ValueError('invalid native pose timing setting')
        self.read_radar_range = read_radar_range
        self._timing_left = 12 if inspect_timing else 0
        self._inspect_timing = None
        self._native_read_dispatch_at = None
        if not _TOKEN.fullmatch(epoch):
            raise ValueError('invalid source registry epoch')
        self.ship_codes = {}
        self.ship_sectors = {}
        self.captain_seeds = {}
        self.epoch, self.lease = epoch, secrets.token_hex(16)
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.socket.bind(('127.0.0.1', 0))
            self.socket.setblocking(False)
        except BaseException:
            self.socket.close()
            raise
        self.port = self.socket.getsockname()[1]
        self.peer = self.process = self.guard = self.pending = None

    def read_company_catalogue(self, checkpoint, *, snapshot_reader=None):
        """Refresh eligible indices from the same verified snapshot used for seat selection."""
        self.ship_codes.clear()
        self.ship_sectors.clear()
        self.captain_seeds.clear()
        if snapshot_reader is None:
            catalogue = read_company_ship_catalogue(checkpoint, include_captains=True)
        else:
            catalogue = snapshot_reader(checkpoint)
        if catalogue.registry_epoch != self.epoch:
            raise ValueError('company ship catalogue belongs to another registry')
        self.ship_codes = {ship.ship_index: ship.code for ship in catalogue.ships}
        self.ship_sectors = {ship.ship_index: ship.sector_macro for ship in catalogue.ships}
        self.captain_seeds = {ship.ship_index: ship.captain_seed for ship in catalogue.ships
                              if ship.captain_seed is not None}
        return catalogue

    def bind(self, process, guard):
        self.process, self.guard = process, guard
        deadline = time.monotonic() + 15
        hello = f'P|{self.lease}|HELLO'.encode('ascii')
        while time.monotonic() < deadline:
            guard()
            if select.select([self.socket], [], [], .1)[0]:
                data, peer = self.socket.recvfrom(1025)
                if data == hello and socket_owner(peer, self.socket.getsockname(), process):
                    self.peer = peer
                    return
        raise TimeoutError('registered X4 pose channel did not bind')

    def begin(self, action, sample, actor='0', *, verify_deadline=None):
        if self.pending is not None:
            raise RuntimeError('previous company pose command is still pending')
        if action not in _SUCCESS:
            raise ValueError('invalid company pose action')
        needs_actor = action not in ('inspect', 'locate')
        if (needs_actor and not _ACTOR.fullmatch(actor)) or (not needs_actor and actor != '0'):
            raise ValueError('invalid company pose action or actor')
        self.guard()
        if not socket_owner(self.peer, self.socket.getsockname(), self.process):
            raise RuntimeError('owned X4 pose socket changed')
        request_id = secrets.token_hex(16)
        sector = sample['sector_macro']
        if (sample['epoch'] != self.epoch or sample['index'] not in self.ship_codes or
                not _TOKEN.fullmatch(sample['generation']) or not _SECTOR.fullmatch(sector)):
            raise ValueError('foreign pose identity or frame')
        identity = (request_id, self.epoch, str(sample['index']), sample['generation'])
        coordinates = _xyz(sample[key] for key in 'xyz')
        fields = ('P', self.lease, action, *identity, sector, actor, *(format(n, '.17g') for n in coordinates))
        captain_seed = self.captain_seeds.get(sample['index'])
        if captain_seed is not None:
            fields += (captain_seed,)
        read_radar = self.read_radar_range and action in _READ_ACTIONS
        if read_radar:
            fields += ('radar',)
        if self.trial_company_attitude and (action in _WRITE_ACTIONS or action == 'locate'):
            fields += ('attitude', *(format(n, '.17g') for n in _pilot_angles(sample)))
        packet = '|'.join(fields).encode('ascii')
        now = time.monotonic()
        if verify_deadline is not None:
            if action != 'verify' or not math.isfinite(verify_deadline):
                raise ValueError('invalid X4 pose verification deadline')
            if now >= verify_deadline:
                raise TimeoutError('X4 company pose verification window expired')
        response_timeout = INSPECT_TIMEOUT_SECONDS if action == 'inspect' else 7
        deadline = verify_deadline if verify_deadline is not None else now + response_timeout
        if self.socket.sendto(packet, self.peer) != len(packet):
            raise ConnectionError('could not send X4 pose command')
        self._inspect_timing = None
        if self._timing_left and action == 'inspect':
            self._inspect_timing = dict(request_id=request_id, index=sample['index'],
                                        sequence=sample['sequence'], sent_monotonic_s=time.monotonic())
        self._native_read_dispatch_at = now if read_radar and action in ('inspect', 'verify') else None
        self.pending = (identity, action, sector, actor, deadline, read_radar)

    def poll(self):
        if self.pending is None:
            return None
        identity, action, sector, actor, deadline, read_radar = self.pending
        if time.monotonic() >= deadline:
            raise TimeoutError(f'X4 company pose {action} receipt expired')
        native_dispatch_at = self._native_read_dispatch_at
        layouts = (15, 16) if read_radar else (15,)
        if native_dispatch_at is not None:
            layouts += (18,)
        for _ in range(64):
            try:
                packet, peer = self.socket.recvfrom(1025)
                received_at = time.monotonic() if self._inspect_timing or native_dispatch_at is not None else None
            except BlockingIOError:
                break
            if peer != self.peer or not packet.startswith(f'P|{self.lease}|RESULT|'.encode('ascii')):
                continue
            fields = packet.decode('ascii').split('|')[3:]
            attitude = None
            if (self.trial_company_attitude and action in _READ_ACTIONS
                    and len(fields) >= 6 and fields[5] == _SUCCESS[action]):
                if fields[-4] != 'attitude':
                    raise ValueError('native pose reply is missing the pilot attitude')
                attitude = tuple(map(float, fields[-3:]))
                if any(not -math.tau <= value <= math.tau for value in attitude):
                    raise ValueError('invalid native pilot attitude')
                fields = fields[:-4]
            if len(fields) not in layouts or len(packet) > 1024:
                raise ValueError('invalid pose response size')
            if tuple(fields[:4]) != identity or fields[4] != action:
                raise ValueError('pose receipt does not match the pending command')
            status, actual_actor, frame = fields[5:8]
            if status != _SUCCESS[action]:
                if len(fields) != 15:
                    raise ValueError('failed pose response must use the original layout')
                if status == 'BRIDGE_INSPECT_DRAINED':
                    if action != 'inspect' or actual_actor != '0' or frame != sector or fields[8:] != ['0'] * 6 + ['-']:
                        raise ValueError('invalid drained inspection receipt')
                    self.guard()
                    if not socket_owner(peer, self.socket.getsockname(), self.process):
                        raise RuntimeError('owned X4 pose socket changed during inspection drain')
                    self.pending = None
                    raise DrainedInspection(f'X4 refused inspect for ship {identity[2]}: BRIDGE_INSPECT_DRAINED')
                if action == 'verify' and status == 'FRAME_INVALID':
                    self.pending = None
                    raise TransferNotVisible('X4 has not verified the destination sector')
                if action in ('inspect', 'locate') and status in _INSPECT_UNAVAILABLE:
                    self.pending = None
                    raise ShipUnavailable(status)
                if action in _WRITE_ACTIONS and status in ('DOCKING_OR_STORED', 'PILOT_PRESENT'):
                    if actual_actor != actor or frame != sector or fields[8:] != ['0'] * 6 + ['-']:
                        raise ValueError('invalid pre-write ship availability receipt')
                    self.pending = None
                    raise ShipUnavailable(status)
                detail = status if re.fullmatch(r'[A-Z_]{1,64}', status) else 'INVALID_STATUS'
                raise ValueError(f'X4 refused {action} for ship {identity[2]}: {detail}')
            if (not _SECTOR.fullmatch(frame) or (action != 'locate' and frame != sector) or not _ACTOR.fullmatch(actual_actor)
                    or (actor != '0' and actual_actor != actor)):
                raise ValueError('X4 pose receipt changed actor or sector')
            md, ui = _xyz(fields[8:11]), _xyz(fields[11:14])
            native_read_at = None
            if len(fields) == 18:
                read_start, read_end = map(float, fields[16:18])
                if not (math.isfinite(read_start) and math.isfinite(read_end)
                        and native_dispatch_at <= read_start <= read_end <= received_at and read_end < deadline):
                    raise ValueError('invalid native radar read clock bracket')
                # Use the earlier bound so time spent inside the getter never makes the proof look younger.
                native_read_at = read_start
            if action in _READ_ACTIONS:
                index = int(identity[2])
                code = fields[14]
                if (not _SHIP_CODE.fullmatch(code) or index not in self.ship_codes
                        or self.ship_codes[index] not in (None, code)):
                    raise ValueError(f'independent pose readers disagree on the code for ship {index}')
                if math.dist(md, ui) > READBACK_METRES:
                    if action != 'verify' or self.ship_codes[index] != code:
                        raise ValueError(f'independent pose readers disagree for ship {index}: {md}, {ui}')
                    self.pending = None
                    raise VerificationDisagreement(index, md, ui)
                self.ship_codes[index] = code
            self.pending = None
            result = {'actor': actual_actor, 'md': md, 'ui': ui, 'code': fields[14], 'sector_macro': frame}
            if attitude is not None:
                result['attitude_rad'] = attitude
            if self._inspect_timing is not None:
                self._timing_left -= 1
                result['inspect_timing'] = dict(self._inspect_timing, received_monotonic_s=received_at)
                self._inspect_timing = None
            if read_radar:
                radius = None
                if len(fields) >= 16 and fields[15] != '-':
                    try:
                        radius = float(fields[15])
                    except ValueError:
                        pass
                result['radar_range_m'] = radius if radius is not None and 0 < radius < math.inf else None
            if native_read_at is not None:
                result['native_read_at'] = native_read_at
            return result
        return None

    def wait(self):
        while True:
            reply = self.poll()
            if reply is not None:
                return reply
            self.guard()
            select.select([self.socket], [], [], .04)

    def close(self):
        self.socket.close()


class CompanyPoseTrial:
    """Inspect, apply, then read on a later game update. Control keeps its own channel."""

    def __init__(self, channel, report, *, stationary_successor=False):
        self.stationary_successor = stationary_successor
        self.trial_attitude = getattr(channel, 'trial_company_attitude', False) is True
        if self.trial_attitude:
            report['turns_verified'] = 0
        self.channel = channel
        self.report = report
        self.active = None
        self.last = {}
        self.window_moves = {}
        self.baselines = {}
        self.preparing_pause = False
        report.update(unavailable_before_write=0, unavailable_reasons={}, unavailable_at_pause={},
                      sector_transfers_verified=0, drained_obsolete_inspections=0, stationary_successors_used=0,
                      split_verification_retries=0)
        report.update(movement_proof_version=_MOVEMENT_PROOF_VERSION, writes_verified=0, within_tolerance=0, expired_before_write=0,
                      max_verified_step_metres=0.0, max_source_travel_metres=0.0,
                      max_source_speed_mps=None, last_verified={}, paused={})

    def _start(self, record, service):
        if not service.is_application_current(record, after_inspect=False):
            self.report['expired_before_write'] += 1
            return
        sample = record.sample
        index = sample['index']
        if self.trial_attitude and sample.get('version') != 4:
            self._skip_unavailable(sample, 'catalogue', 'ATTITUDE_REQUIRED')
            return
        if index not in self.channel.ship_codes:
            if getattr(service, 'radar_contact_enabled', False):
                service.invalidate_radar_pose(record)
            self._skip_unavailable(sample, 'catalogue', 'SHIP_NOT_IN_CATALOGUE')
            return
        target = _xyz(sample[key] for key in 'xyz')
        sector = sample['sector_macro']
        changed_sector = sector != self.channel.ship_sectors[index]
        if changed_sector and record.sector_revision == 0:
            # A first sample in a different frame cannot prove a gate crossing.
            self._skip_unavailable(sample, 'sector', 'INITIAL_SECTOR_MISMATCH')
            return
        # A pilot can revisit the same sector between two consumed samples.
        flight = (sample['generation'], sector, record.sector_revision)
        baseline = self.baselines.get(index)
        if baseline is None or baseline[0] != flight:
            baseline = self.baselines[index] = (flight, target)
        distance_from_start = math.dist(target, baseline[1])
        self.report['max_source_travel_metres'] = max(self.report['max_source_travel_metres'], distance_from_start)
        if sample['real_velocity'] is not None:
            speed = math.hypot(*(sample['real_velocity'][key] for key in 'xyz'))
            peak = self.report['max_source_speed_mps']
            if peak is None or speed > peak:
                self.report['max_source_speed_mps'] = speed
        self.report['last_attempt'] = {'index': index, 'sequence': sample['sequence'],
                                       'sector_macro': sample['sector_macro'], 'target': target}
        action = 'locate' if changed_sector else 'inspect'
        inspect_started = time.monotonic()
        self.channel.begin(action, sample)
        self.active = dict(record=record, sample=sample, target=target, stage=action,
                           inspect_started=inspect_started, inspect_dispatched=time.monotonic(),
                           started_during_pause_preparation=self.preparing_pause)

    def _advance(self, service, reply):
        active = self.active
        stage, sample, target = active['stage'], active['sample'], active['target']
        if stage in ('inspect', 'locate'):
            active['before'], active['actor'] = reply['ui'], reply['actor']
            if self.stationary_successor and stage == 'inspect' and not self.preparing_pause:
                successor = service.promote_stationary_successor(active['record'])
                if successor is not None:
                    if self.trial_attitude and successor.sample.get('version') != 4:
                        self._skip_unavailable(successor.sample, stage, 'ATTITUDE_REQUIRED')
                        return
                    # The inspected actor and target XYZ still apply to this newer sample.
                    self.report['last_stationary_successor'] = {
                        'index': sample['index'], 'inspected_sequence': sample['sequence'],
                        'successor_sequence': successor.sample['sequence'],
                        'age_at_selection_seconds': time.monotonic() - successor.accepted_at,
                    }
                    self.report['stationary_successors_used'] += 1
                    active['record'] = successor
                    sample = active['sample'] = successor.sample
            current = service.is_application_current(active['record'], after_inspect=True)
            timing = reply.get('inspect_timing')
            if timing is not None:
                self.report.setdefault('inspect_timing', []).append(dict(
                    timing, rechecked_monotonic_s=time.monotonic(), current_at_recheck=current))
            if not current:
                # Match this row to the service's drop reason and total age by ship and sequence.
                # The second interval includes the engine, the provider loop and its receipt checks.
                self.report['last_rejected_inspection'] = {
                    'index': sample['index'], 'sequence': sample['sequence'], 'action': stage,
                    'accept_to_inspection_seconds': active['inspect_started'] - active['record'].accepted_at,
                    'dispatch_seconds': active['inspect_dispatched'] - active['inspect_started'],
                    'dispatch_to_recheck_seconds': time.monotonic() - active['inspect_dispatched'],
                    'started_during_pause_preparation': active['started_during_pause_preparation'],
                    'rechecked_during_pause_preparation': self.preparing_pause,
                }
                self.report['expired_before_write'] += 1
                self.active = None
                return
            if stage == 'locate' and reply['sector_macro'] != sample['sector_macro']:
                if reply['sector_macro'] != self.channel.ship_sectors[sample['index']]:
                    if getattr(service, 'radar_contact_enabled', False):
                        service.invalidate_radar_pose(active['record'])
                    self._skip_unavailable(sample, stage, 'SOURCE_SECTOR_MISMATCH')
                    return
                if getattr(service, 'radar_contact_enabled', False):
                    service.invalidate_radar_pose(active['record'], moving=True)
                active['source_sector_macro'] = reply['sector_macro']
                active['stage'] = 'transfer'
                self.channel.begin('transfer', sample, active['actor'])
                return
            self.channel.ship_sectors[sample['index']] = sample['sector_macro']
            moved = _readback_error(target, reply['md'], reply['ui']) > READBACK_METRES
            turned = self.trial_attitude and not _attitude_matches(sample, reply)
            if moved or turned:
                active['turn_only'] = not moved
                if getattr(service, 'radar_contact_enabled', False):
                    service.invalidate_radar_pose(active['record'], moving=True)
                active['stage'] = 'apply'
                self.channel.begin('apply', sample, active['actor'])
                return
            self.report['within_tolerance'] += 1
        elif stage in ('apply', 'transfer'):
            active['stage'] = 'verify'
            active['verify_deadline'] = time.monotonic() + VERIFY_TIMEOUT_SECONDS
            self._request_verification()
            return
        elif stage == 'verify':
            if active.get('turn_only'):
                observed = _readback_error(target, reply['md'], reply['ui']) <= READBACK_METRES
            else:
                observed = _observed_move(active['before'], target, reply['md'], reply['ui'],
                                          changed_sector='source_sector_macro' in active)
            if self.trial_attitude:
                observed = observed and _attitude_matches(sample, reply)
            if time.monotonic() >= active['verify_deadline']:
                if not observed:
                    self.report['failed_readback'] = {'index': sample['index'], 'target': target, **reply}
                raise TimeoutError('X4 company pose verification window expired')
            if not observed:
                self._request_verification()
                return
            if active.get('turn_only'):
                self.report['turns_verified'] += 1
            else:
                self._record_move(active, reply)
        if not self.preparing_pause and getattr(service, 'radar_contact_enabled', False):
            native_clock = {'native_read_at': reply['native_read_at']} if 'native_read_at' in reply else {}
            service.record_confirmed_radar_pose(active['record'], position=reply['ui'], code=reply['code'],
                                               radar_range_m=reply.get('radar_range_m'), **native_clock)
        self.last[sample['index']] = sample
        self.report['last_verified'][str(sample['index'])] = {
            'sequence': sample['sequence'], 'sector_macro': sample['sector_macro'], 'target': target,
            'md': reply['md'], 'ui': reply['ui'], 'code': reply['code'], 'stage': stage,
            'pre_write': active['before'],
        }
        if self.trial_attitude:
            self.report['last_verified'][str(sample['index'])].update(
                pilot_attitude_rad=_pilot_angles(sample), native_attitude_rad=reply['attitude_rad'])
        self.active = None

    def _record_move(self, active, reply):
        """Only verified translations or sector changes can become movement evidence."""
        self.report['writes_verified'] += 1
        sample = active['sample']
        move = {'sequence': sample['sequence'], 'code': reply['code'], 'before': active['before'],
                'target': active['target'], 'md': reply['md'], 'ui': reply['ui'],
                'generation': sample['generation'], 'sector_macro': sample['sector_macro']}
        self.window_moves[sample['index']] = move
        if 'source_sector_macro' in active:
            move['source_sector_macro'] = active['source_sector_macro']
            self.channel.ship_sectors[sample['index']] = sample['sector_macro']
            self.report['sector_transfers_verified'] += 1
            self.report['last_sector_transfer'] = dict(index=sample['index'], **move)
        else:
            step = math.dist(reply['ui'], active['before'])
            if step > self.report['max_verified_step_metres']:
                self.report['max_verified_step_metres'] = step
                self.report['largest_verified_move'] = move

    def _request_verification(self):
        # Stock relocation may take several frames. Every read shares the
        # deadline set after dispatching the one position write.
        active = self.active
        self.channel.begin('verify', active['sample'], active['actor'],
                           verify_deadline=active['verify_deadline'])

    def _skip_unavailable(self, sample, stage, reason):
        index = sample['index']
        self.report['unavailable_before_write'] += 1
        counts = self.report['unavailable_reasons']
        counts[reason] = counts.get(reason, 0) + 1
        self.report['last_unavailable_before_write'] = {
            'index': index, 'sequence': sample['sequence'], 'stage': stage, 'reason': reason,
        }
        self.baselines.pop(index, None)
        self.last.pop(index, None)
        self.window_moves.pop(index, None)
        self.active = None

    def _spans_local_move(self, error):
        # MD captures before the UI getter. Discard both samples when they
        # bracket this one relocation. Neither may serve as movement proof.
        active = self.active
        return (active['stage'] == 'verify' and 'source_sector_macro' not in active
                and time.monotonic() < active['verify_deadline']
                and math.dist(active['before'], active['target']) > 2 * READBACK_METRES
                and math.dist(error.md, active['before']) <= READBACK_METRES
                and math.dist(error.ui, active['target']) <= READBACK_METRES)

    def _receive(self, service, read_reply):
        try:
            reply = read_reply()
        except DrainedInspection:
            if (self.active['stage'] != 'inspect'
                    or service.is_application_current(self.active['record'], after_inspect=True)):
                raise
            self.report['expired_before_write'] += 1
            self.report['drained_obsolete_inspections'] += 1
            self.active = None
            return
        except TransferNotVisible:
            if 'source_sector_macro' not in self.active or time.monotonic() >= self.active['verify_deadline']:
                raise
            self._request_verification()
            return
        except ShipUnavailable as unavailable:
            if getattr(service, 'radar_contact_enabled', False):
                service.invalidate_radar_pose(self.active['record'])
            self._skip_unavailable(self.active['sample'], self.active['stage'], str(unavailable))
            return
        except (OSError, ValueError, RuntimeError) as error:
            if isinstance(error, VerificationDisagreement) and self._spans_local_move(error):
                self.report['split_verification_retries'] += 1
                self._request_verification()
                return
            sample = self.active['sample']
            self.report['failed_pose_receipt'] = {
                'stage': self.active['stage'], 'index': sample['index'], 'sequence': sample['sequence'],
                'before': self.active.get('before'), 'target': self.active['target'],
            }
            if getattr(service, 'radar_contact_enabled', False):
                service.invalidate_radar_pose(self.active['record'])
            raise
        if reply is not None:
            self._advance(service, reply)

    def poll(self, service):
        if self.active is not None:
            self._receive(service, self.channel.poll)
        if self.active is None:
            for record in service.take_application_batch(1):
                self._start(record, service)

    def _settle(self, service):
        # Wall time includes the reply, provider checks and any next dispatch.
        # Verification retries contribute to the same stage.
        seconds_by_stage = {}
        while self.active is not None:
            stage = self.active['stage']
            started = time.monotonic()
            self._receive(service, self.channel.wait)
            elapsed = time.monotonic() - started
            seconds_by_stage[stage] = seconds_by_stage.get(stage, 0.0) + elapsed
        return seconds_by_stage

    def before_pause(self, service):
        self.preparing_pause = True
        try:
            positions = []
            self.report['pause_drain'] = {
                'in_flight_seconds_by_stage': self._settle(service),
                'positions': positions,
            }
            for record in service.freeze_application():
                sample = record.sample
                started = time.monotonic()
                position = {'index': sample['index'], 'generation': sample['generation'],
                            'sequence': sample['sequence'],
                            'age_at_start_seconds': started - record.accepted_at}
                positions.append(position)
                self._start(record, service)
                position['start_seconds'] = time.monotonic() - started
                position['seconds_by_stage'] = self._settle(service)
        finally:
            self.preparing_pause = False

    def after_pause(self):
        paused = {}
        unavailable_at_pause = {}
        for index, sample in self.last.items():
            self.channel.begin('inspect', sample)
            try:
                reply = self.channel.wait()
            except ShipUnavailable as unavailable:
                unavailable_at_pause[str(index)] = str(unavailable)
                continue
            target = self.report['last_verified'][str(index)]['target']
            if _readback_error(target, reply['md'], reply['ui']) > READBACK_METRES:
                self.report['failed_pause'] = {'index': index, 'target': target, **reply}
                raise ValueError('paused server pose diverged before saving')
            item = {'code': reply['code'], 'position': reply['ui'], 'md_position': reply['md'],
                    'target': target, 'sector_macro': sample['sector_macro'],
                    'generation': sample['generation'], 'sequence': sample['sequence']}
            if self.trial_attitude:
                if not _attitude_matches(sample, reply):
                    self.report['failed_pause'] = {'index': index, 'pilot_attitude_rad': _pilot_angles(sample), **reply}
                    raise ValueError('paused server attitude diverged before saving')
                item.update(pilot_attitude_rad=_pilot_angles(sample), native_attitude_rad=reply['attitude_rad'])
            move = self.window_moves.get(index)
            if (move is not None and move['generation'] == item['generation']
                    and move['sector_macro'] == item['sector_macro']):
                item['movement'] = move
            paused[str(index)] = item
        self.report['paused'] = paused
        self.report['unavailable_at_pause'] = unavailable_at_pause

    def start_window(self):
        self.baselines.clear()
        self.last.clear()
        self.window_moves.clear()
        self.report['unavailable_at_pause'] = {}
        self.report['paused'] = {}
        self.report.pop('pause_drain', None)
        self.report.pop('saved_checkpoint_id', None)
        self.report.pop('saved_checkpoint_sha256', None)

    def checkpoint_published(self, checkpoint):
        if self.report['paused']:
            self.report.update(saved_checkpoint_id=checkpoint.checkpoint_id,
                               saved_checkpoint_sha256=checkpoint.sha256)


def _check_movement(move, item, version):
    if (type(move) is not dict or move.get('code') != item['code']
            or type(move.get('sequence')) is not int or not 0 < move['sequence'] <= item['sequence']):
        raise ValueError('invalid checkpoint movement proof')
    transfer = 'source_sector_macro' in move
    if transfer:
        origin = move['source_sector_macro']
        if version < 2 or type(origin) is not str or not _SECTOR.fullmatch(origin) or origin == item['sector_macro']:
            raise ValueError('invalid checkpoint sector transfer')
    positions = (_report_xyz(move.get(name)) for name in ('before', 'target', 'md', 'ui'))
    if not _observed_move(*positions, changed_sector=transfer):
        raise ValueError('invalid checkpoint movement proof')


def requires_attitude_readback(prior):
    """Keep the original read-only check for position-only flight records."""
    report = prior.get('company_pose_trial')
    if not isinstance(report, dict):
        return False
    paused = report.get('paused')
    return 'turns_verified' in report or (isinstance(paused, dict) and any(
        isinstance(item, dict) and ('pilot_attitude_rad' in item or 'native_attitude_rad' in item)
        for item in paused.values()))


def _paused_attitude(item):
    pilot = item.get('pilot_attitude_rad')
    native = item.get('native_attitude_rad')
    for rotation in (pilot, native):
        if (type(rotation) not in (tuple, list) or len(rotation) != 3
                or any(type(v) not in (float, int) or not -math.tau <= v <= math.tau for v in rotation)):
            raise ValueError('incomplete or invalid paused company attitude')
    if _angular_distance(pilot, native) > ATTITUDE_TOLERANCE:
        raise ValueError('paused ship attitude differs from the pilot')
    return pilot, native


def _paused_poses(report, ship_codes):
    version = report.get('movement_proof_version')
    if type(version) is not int or version not in (1, _MOVEMENT_PROOF_VERSION):
        raise ValueError('unsupported checkpoint movement proof')

    poses = {}
    indices = {str(index): index for index in ship_codes}
    for key, item in report['paused'].items():
        index = indices.get(key)
        if index is None:
            raise ValueError('unexpected saved company ship')
        if (type(item) is not dict or type(item.get('code')) is not str
                or not _SHIP_CODE.fullmatch(item['code']) or ship_codes[index] not in (None, item['code'])
                or type(item.get('sequence')) is not int or item['sequence'] <= 0
                or type(item.get('sector_macro')) is not str or not _SECTOR.fullmatch(item['sector_macro'])):
            raise ValueError('invalid saved company ship pose')
        position = _report_xyz(item.get('position'))
        movement = False
        generation = item.get('generation')
        md_position = _report_xyz(item.get('md_position'))
        target = _report_xyz(item.get('target'))
        if (type(generation) is not str or not _TOKEN.fullmatch(generation)
                or _readback_error(target, md_position, position) > READBACK_METRES
                or math.dist(md_position, position) > READBACK_METRES):
            raise ValueError('invalid paused checkpoint readback')
        if 'movement' in item:
            move = item['movement']
            _check_movement(move, item, version)
            if move.get('generation') != generation or move.get('sector_macro') != item['sector_macro']:
                raise ValueError('checkpoint movement proof belongs to another grant or sector')
            movement = True
        poses[index] = (item, position, movement)
    if not any(movement for _, _, movement in poses.values()):
        raise ValueError('cold pose check requires a checkpoint movement proof')
    return poses


def verify_reloaded(channel, prior, checkpoint):
    """Resolve saved indices afresh: runtime actor handles never cross a cold reload."""
    report = prior.get('company_pose_trial', {})
    if (prior.get('success') is not True or prior.get('final_checkpoint_sha256') != checkpoint.sha256
            or prior.get('final_checkpoint_id') != checkpoint.checkpoint_id
            or report.get('saved_checkpoint_id') != checkpoint.checkpoint_id
            or report.get('saved_checkpoint_sha256') != checkpoint.sha256
            or type(prior.get('source_sha256')) is not str or not re.fullmatch(r'[0-9a-f]{64}', prior['source_sha256'])
            or report.get('source_sha256') != prior['source_sha256'] or type(report.get('paused')) is not dict
            or not report['paused'] or type(report.get('writes_verified')) is not int
            or report['writes_verified'] <= 0):
        raise ValueError('cold pose check requires a confirmed checkpoint with a verified movement write')
    check_attitude = requires_attitude_readback(prior)
    if check_attitude and not channel.trial_company_attitude:
        raise ValueError('cold pose requires a native attitude readback')
    verified = {}
    for index, (item, target, movement) in _paused_poses(report, channel.ship_codes).items():
        if check_attitude:
            pilot, paused = _paused_attitude(item)
        sample = dict(index=index, epoch=channel.epoch, generation=secrets.token_hex(16),
                      sector_macro=item['sector_macro'], **dict(zip('xyz', target)))
        channel.begin('inspect', sample)
        reply = channel.wait()
        if reply['code'] != item['code']:
            raise ValueError('reloaded ship code differs from the paused checkpoint')
        error = _readback_error(target, reply['md'], reply['ui'])
        if error > READBACK_METRES:
            raise ValueError(f'cold pose differs for {item["code"]}: {error:.3f} m')
        verified[str(index)] = dict(code=reply['code'], sector_macro=sample['sector_macro'],
                                    expected=target, ui=reply['ui'], md=reply['md'], error_metres=error,
                                    movement_verified=movement)
        if check_attitude:
            actual = reply['attitude_rad']
            error_rad = max(_angular_distance(expected, actual) for expected in (pilot, paused))
            if error_rad > ATTITUDE_TOLERANCE:
                raise ValueError(f'cold attitude differs for {item["code"]}: {math.degrees(error_rad):.3f} degrees')
            verified[str(index)].update(pilot_attitude_rad=pilot, paused_attitude_rad=paused,
                                        reloaded_attitude_rad=actual, angular_error_deg=math.degrees(error_rad))
    return verified
