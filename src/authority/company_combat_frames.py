"""Bounded requests and receipts for the separate Company combat stream."""
import hmac
import json
import math
import re

from .load_messages import _pairs, _reject_constant

MAX_BATCH = 32
MAX_COUNTER = 2**53 - 1
MAX_FRAME = 8192
HEALTH_SUBSCRIPTION_SECONDS = 30
PVP_BURST_AMOUNT = 26
PVP_BURST_MAX_EXTRAS = 63
BINDING_FIELDS = ('generation', 'registry_epoch', 'shooter_index')
_TOKEN = re.compile(r'[0-9a-f]{32}')
_TICKET = re.compile(r'[0-9a-f]{64}')
_IMPACT_FIELDS = {'id', 'target_index', 'amount'}


def derive_combat_ticket(motion_ticket):
    """Give combat a credential that cannot be presented as a movement ticket."""
    if type(motion_ticket) is not str or not _TICKET.fullmatch(motion_ticket):
        raise ValueError('invalid Company movement ticket')
    return hmac.digest(bytes.fromhex(motion_ticket), b'X4 Authority Company Combat v1', 'sha256').hex()


def encode_frame(message):
    data = json.dumps(message, allow_nan=False, separators=(',', ':')).encode('ascii')
    if len(data) > MAX_FRAME:
        raise ValueError('Company combat frame too large')
    return data + b'\n'


def read_frame(connection, buffer):
    """Read at most one frame, preserving partial input and any following bytes."""
    newline = buffer.find(b'\n')
    if newline < 0:
        try:
            block = connection.recv(MAX_FRAME + 1 - len(buffer))
        except BlockingIOError:
            return None
        if not block:
            raise ConnectionError('Company combat stream closed')
        buffer.extend(block)
        newline = buffer.find(b'\n')
        if newline < 0:
            if len(buffer) > MAX_FRAME:
                raise ValueError('Company combat frame too large')
            return None
    message = json.loads(bytes(buffer[:newline]).decode('ascii'), object_pairs_hook=_pairs,
                         parse_constant=_reject_constant)
    del buffer[:newline + 1]
    if type(message) is not dict:
        raise ValueError('Company combat message object required')
    return message


def number(value, minimum=0):
    return type(value) in (int, float) and minimum <= value <= MAX_COUNTER and math.isfinite(value)


def _index(value):
    return type(value) is int and 1 <= value <= 200000


def validate_impacts(impacts, shooter_index, *, npc_tail_target=None):
    limit = PVP_BURST_MAX_EXTRAS if npc_tail_target is not None else MAX_BATCH
    if type(impacts) is not list or not 1 <= len(impacts) <= limit:
        raise ValueError('invalid Company impact batch size')
    previous = None
    for impact in impacts:
        if type(impact) is not dict or impact.keys() not in (_IMPACT_FIELDS, _IMPACT_FIELDS | {'pvp_anchor'}):
            raise ValueError('invalid Company impact fields')
        sequence, target, amount = impact['id'], impact['target_index'], impact['amount']
        if (type(sequence) is not int or not 1 <= sequence <= MAX_COUNTER
                or (previous is not None and sequence != previous + 1)
                or not _index(target) or target == shooter_index or not number(amount) or amount == 0):
            raise ValueError('invalid Company impact id, target or amount')
        if 'pvp_anchor' in impact:
            anchor = impact['pvp_anchor']
            if (type(anchor) is not int or anchor < 1 or not 1 <= sequence - anchor <= PVP_BURST_MAX_EXTRAS
                    or amount != PVP_BURST_AMOUNT):
                raise ValueError('invalid Company PvP burst anchor or amount')
        previous = sequence
    if len(impacts) > MAX_BATCH and (
            'pvp_anchor' not in impacts[0]
            or any(hit['target_index'] != npc_tail_target or hit.get('pvp_anchor') != impacts[0]['pvp_anchor']
                   for hit in impacts)):
        raise ValueError('oversized Company impact batch requires one negotiated NPC shield tail')
    return impacts


def _request_binding(frame):
    generation, epoch, shooter_index = (frame[key] for key in BINDING_FIELDS)
    ticket = frame['ticket']
    if (type(ticket) is not str or not _TICKET.fullmatch(ticket)
            or any(type(token) is not str or not _TOKEN.fullmatch(token) for token in (generation, epoch))
            or not _index(shooter_index)):
        raise ValueError('invalid Company combat binding')
    return ticket, (generation, epoch, shooter_index)


def decode_request(frame, *, npc_tail_target=None):
    if frame.keys() != {'kind', 'ticket', 'impacts', *BINDING_FIELDS} or frame['kind'] != 'combat_impacts':
        raise ValueError('invalid Company combat request')
    ticket, binding = _request_binding(frame)
    return ticket, binding, validate_impacts(frame['impacts'], binding[2], npc_tail_target=npc_tail_target)


def decode_npc_aim(frame):
    """An advisory about firing at a target carries no damage or impact ID."""
    fields = {'kind', 'ticket', 'target_index', 'sequence', *BINDING_FIELDS}
    if frame.keys() != fields or frame['kind'] != 'combat_npc_aim':
        raise ValueError('invalid Company NPC aim report')
    ticket, binding = _request_binding(frame)
    target, sequence = frame['target_index'], frame['sequence']
    if (not _index(target) or target == binding[2]
            or type(sequence) is not int or not 1 <= sequence <= MAX_COUNTER):
        raise ValueError('invalid Company NPC aim target or sequence')
    return ticket, binding, target, sequence


def decode_npc_tail_limit_request(frame):
    if frame.keys() != {'kind', 'ticket', 'target_index', *BINDING_FIELDS} or frame['kind'] != 'combat_npc_tail_limit':
        raise ValueError('invalid Company NPC tail capability request')
    ticket, binding = _request_binding(frame)
    if not _index(frame['target_index']) or frame['target_index'] == binding[2]:
        raise ValueError('invalid Company NPC tail target')
    return ticket, binding, frame['target_index']


def decode_npc_tail_limit_reply(frame, binding, target_index):
    fields = {'kind', 'target_index', 'max_hits', *BINDING_FIELDS}
    if 'accepts_npc_aim' in frame:
        fields.add('accepts_npc_aim')
        if frame['accepts_npc_aim'] is not True or frame.get('max_hits') != PVP_BURST_MAX_EXTRAS:
            raise ValueError('invalid Company NPC aim capability')
    if (frame.keys() != fields
            or frame['kind'] != 'combat_npc_tail_limit' or type(frame['shooter_index']) is not int
            or tuple(frame[key] for key in BINDING_FIELDS) != binding
            or type(frame['target_index']) is not int or frame['target_index'] != target_index
            or type(frame['max_hits']) is not int or frame['max_hits'] not in (MAX_BATCH, PVP_BURST_MAX_EXTRAS)):
        raise ValueError('invalid Company NPC tail capability reply')
    return frame['max_hits']


def validate_health_request(window, sequence):
    if any(type(value) is not int or not 1 <= value <= MAX_COUNTER for value in (window, sequence)):
        raise ValueError('invalid cockpit health window or sequence')


def decode_health_request(frame):
    fields = {'kind', 'ticket', 'window', 'sequence', 'after_revision', *BINDING_FIELDS}
    subscribed_fields = fields | {'subscribe_damage'}
    preview_fields = subscribed_fields | {'shield_preview'}
    if (frame.keys() not in (fields, subscribed_fields, preview_fields, preview_fields | {'shield_burst_preview'})
            or frame['kind'] != 'combat_health_read'):
        raise ValueError('invalid cockpit health request')
    ticket, binding = _request_binding(frame)
    validate_health_request(frame['window'], frame['sequence'])
    after = frame['after_revision']
    if after is not None and not (type(after) is int and 0 <= after <= MAX_COUNTER):
        raise ValueError('invalid cockpit health revision')
    subscribed = 'subscribe_damage' in frame
    if subscribed and (frame['subscribe_damage'] is not True or after is not None):
        raise ValueError('damage updates require an independent cockpit health read')
    preview = 'shield_preview' in frame
    if preview and frame['shield_preview'] is not True:
        raise ValueError('invalid cockpit shield preview subscription')
    burst_preview = 'shield_burst_preview' in frame
    if burst_preview and frame['shield_burst_preview'] is not True:
        raise ValueError('invalid cockpit shield burst preview subscription')
    return ticket, binding, frame['window'], frame['sequence'], after, subscribed, preview, burst_preview


def validate_live_health(health):
    if (type(health) is not dict or health.keys() != {'shield', 'maxshield', 'hull', 'maxhull'}
            or not all(map(number, health.values())) or health['shield'] > health['maxshield']
            or not 0 < health['hull'] <= health['maxhull']):
        raise ValueError('invalid living ship health')
    return health


def decode_health_reply(frame, binding, window, sequence):
    if (frame.keys() != {'kind', 'window', 'sequence', 'health', 'revision', *BINDING_FIELDS}
            or frame['kind'] != 'combat_health' or type(frame['shooter_index']) is not int
            or tuple(frame[key] for key in BINDING_FIELDS) != binding):
        raise ValueError('invalid cockpit health reply')
    validate_health_request(frame['window'], frame['sequence'])
    if (frame['window'], frame['sequence']) != (window, sequence):
        raise ValueError('cockpit health reply does not match the current request')
    if frame['health'] is not None:
        if type(frame['revision']) is not int or not 0 <= frame['revision'] <= MAX_COUNTER:
            raise ValueError('invalid cockpit health revision')
        return dict(validate_live_health(frame['health']), revision=frame['revision'])
    if frame['revision'] is not None:
        raise ValueError('cockpit health revision without native data')
    return None


def decode_health_update(frame, binding):
    """Damage push addressed to the pilot who established the full-read baseline."""
    if (frame.keys() != {'kind', 'window', 'sequence', 'health', 'revision', 'elapsed_ms', *BINDING_FIELDS}
            or frame['kind'] != 'combat_health_update' or type(frame['shooter_index']) is not int
            or tuple(frame[key] for key in BINDING_FIELDS) != binding):
        raise ValueError('invalid cockpit damage update')
    validate_health_request(frame['window'], frame['sequence'])
    revision, elapsed = frame['revision'], frame['elapsed_ms']
    if (type(revision) is not int or not 1 <= revision <= MAX_COUNTER or type(elapsed) is not int
            or not 0 <= elapsed < HEALTH_SUBSCRIPTION_SECONDS * 1000):
        raise ValueError('invalid cockpit damage order or time')
    health = dict(validate_live_health(frame['health']), revision=revision)
    return frame['window'], frame['sequence'], elapsed, health


def _preview_header(frame, binding, kind, fields):
    if (frame.keys() != {'kind', 'window', 'subscription_sequence', 'elapsed_ms', 'revision', *fields, *BINDING_FIELDS}
            or frame['kind'] != kind or type(frame['shooter_index']) is not int
            or tuple(frame[key] for key in BINDING_FIELDS) != binding):
        raise ValueError('invalid cockpit shield preview')
    window, sequence, elapsed, revision = (
        frame[key] for key in ('window', 'subscription_sequence', 'elapsed_ms', 'revision'))
    validate_health_request(window, sequence)
    if (type(revision) is not int or not 1 <= revision <= MAX_COUNTER
            or type(elapsed) is not int or not 0 <= elapsed < HEALTH_SUBSCRIPTION_SECONDS * 1000):
        raise ValueError('invalid cockpit shield preview order or time')
    return window, sequence, elapsed, revision


def decode_shield_preview(frame, binding):
    """Read an unconfirmed shield debit addressed to one subscribed cockpit."""
    header = _preview_header(frame, binding, 'combat_shield_preview', ('amount',))
    if type(frame['amount']) is not int or frame['amount'] != PVP_BURST_AMOUNT:
        raise ValueError('invalid cockpit shield preview amount')
    return (*header, frame['amount'])


def decode_shield_burst_preview(frame, binding):
    """A contiguous group follows a previously confirmed, target-specific revision."""
    window, sequence, elapsed, revision = _preview_header(
        frame, binding, 'combat_shield_burst_preview', ('base_revision', 'hit_count'))
    base, count = frame['base_revision'], frame['hit_count']
    if (type(count) is not int or not 1 <= count <= MAX_BATCH
            or type(base) is not int or not 1 <= base <= revision - count):
        raise ValueError('invalid cockpit shield burst preview base or count')
    return window, sequence, elapsed, revision, base, count


def decode_receipts(frame, binding, impacts):
    validate_impacts(impacts, binding[2])
    if (frame.keys() != {'kind', 'receipts', *BINDING_FIELDS} or frame['kind'] != 'combat_receipts'
            or tuple(frame[key] for key in BINDING_FIELDS) != binding or type(frame['shooter_index']) is not int
            or type(frame['receipts']) is not list or len(frame['receipts']) != len(impacts)):
        raise ValueError('invalid Company combat receipt frame')
    previous_order = 0
    for receipt, impact in zip(frame['receipts'], impacts):
        impact_fields = _IMPACT_FIELDS | ({'pvp_anchor'} if 'pvp_anchor' in impact else set())
        if (type(receipt) is not dict or receipt.keys() != impact_fields | {'status', 'shield', 'hull', 'order'}
                or type(receipt['id']) is not int or type(receipt['target_index']) is not int
                or ('pvp_anchor' in receipt and type(receipt['pvp_anchor']) is not int)
                or not number(receipt['amount']) or any(receipt[key] != impact[key] for key in impact_fields)
                or type(receipt['order']) is not int or not previous_order < receipt['order'] <= MAX_COUNTER):
            raise ValueError('invalid Company combat impact receipt')
        if receipt['status'] == 'confirmed':
            if not number(receipt['shield']) or not number(receipt['hull']):
                raise ValueError('invalid Company combat health receipt')
        elif receipt['status'] not in ('rejected', 'unknown') or any(
                receipt[key] is not None for key in ('shield', 'hull')):
            raise ValueError('invalid Company combat status receipt')
        previous_order = receipt['order']
    return frame['receipts']
