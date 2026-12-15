"""Bounded newline-delimited messages on the authenticated company movement stream."""
import json
import re

from .company_limits import MAX_COCKPIT_PLAYBACK_PILOTS
from .company_ships import _DISPLAY_CODE
from .load_messages import MAX_MESSAGE, _pairs, _reject_constant

MAX_PEERS = 16
OBSERVER_SNAPSHOT_CREDIT = 3
MAX_INDICES = 256
MAX_COUNTER = 2**53 - 1
BIND_TIMEOUT = 15
# A stopped sampler cannot keep refreshing an old pose.
MAX_SAMPLE_AGE = 3.0
SECTOR = re.compile(r'[A-Za-z0-9_]{1,128}')
MAX_COMPANY_KNOWLEDGE = 4096
COMPANY_KNOWLEDGE_BATCH = 8
_STATION_CODE = re.compile(r'[A-Z]{3}-[0-9]{3}')


def company_knowledge_rows(rows, *, batch=False):
    """Validate immutable provider snapshots or positive JSON batches without positions."""
    container = list if batch else tuple
    minimum, maximum = (1, COMPANY_KNOWLEDGE_BATCH) if batch else (0, MAX_COMPANY_KNOWLEDGE)
    if type(rows) is not container or not minimum <= len(rows) <= maximum:
        raise ValueError('invalid Company knowledge size')
    previous = None
    for row in rows:
        if type(row) is not container or len(row) != 3 or any(type(value) is not str for value in row):
            raise ValueError('invalid Company knowledge row')
        sector, code, station = row
        if (not SECTOR.fullmatch(sector)
                or not ((code == station == '-') or (_STATION_CODE.fullmatch(code) and SECTOR.fullmatch(station)))
                or (previous is not None and row <= previous)):
            raise ValueError('invalid or unordered Company knowledge')
        previous = row
    return tuple(map(tuple, rows)) if batch else rows


def npc_health_target(value, pilot_index):
    """Pin the diagnostic feed to one other ship in the pilot's registry."""
    if (type(value) is not list or len(value) != 2 or type(value[0]) is not int
            or not 1 <= value[0] <= 200000 or value[0] == pilot_index
            or type(value[1]) is not str or not _DISPLAY_CODE.fullmatch(value[1])):
        raise ValueError('invalid NPC health target')
    return tuple(value)


def npc_health_value(value):
    """A complete, live server reading. Zero hull cannot establish a destruction."""
    if (type(value) is not dict or set(value) != {'shield', 'shieldmax', 'hull', 'hullmax'}
            or not all(type(number) in (int, float) for number in value.values())
            or not 0 <= value['shield'] <= value['shieldmax'] <= 1e12
            or not 0 < value['hull'] <= value['hullmax'] <= 1e12):
        raise ValueError('invalid NPC health reading')
    return dict(value)


def decode_npc_health_fields(fields):
    """Decode the same four finite native values on both sides of the motion link."""
    if len(fields) != 4 or any(len(field) > 30 or not re.fullmatch(r'[0-9.eE+\-]+', field) for field in fields):
        raise ValueError('invalid native NPC health fields')
    return npc_health_value(dict(zip(('shield', 'shieldmax', 'hull', 'hullmax'), map(float, fields))))


def validate_radar_contact(contact):
    """Validate a provider pose before delivery to the local cockpit."""
    if type(contact) is not dict or set(contact) - {'visit_start_sequence'} != {
            'index', 'code', 'generation', 'sector_macro', 'sector_revision', 'sequence', 'x', 'y', 'z'}:
        raise ValueError('invalid radar contact pose')
    if (type(contact['index']) is not int or not 1 <= contact['index'] <= 200000
            or type(contact['code']) is not str or not _DISPLAY_CODE.fullmatch(contact['code'])
            or type(contact['generation']) is not str or not re.fullmatch(r'[0-9a-f]{32}', contact['generation'])
            or type(contact['sector_macro']) is not str or not SECTOR.fullmatch(contact['sector_macro'])
            or type(contact['sector_revision']) is not int or not 0 <= contact['sector_revision'] <= MAX_COUNTER
            or type(contact['sequence']) is not int or not 1 <= contact['sequence'] <= MAX_COUNTER
            or any(type(contact[axis]) not in (int, float) or not -1e7 <= contact[axis] <= 1e7 for axis in 'xyz')):
        raise ValueError('invalid radar contact pose')
    if 'visit_start_sequence' in contact and (
            contact['sector_revision'] == 0 or type(contact['visit_start_sequence']) is not int
            or not 1 <= contact['visit_start_sequence'] <= contact['sequence']):
        raise ValueError('invalid radar contact visit start')


def encode_frame(message):
    data = json.dumps(message, allow_nan=False, separators=(',', ':')).encode('ascii')
    if len(data) > MAX_MESSAGE:
        raise ValueError('movement frame exceeds its bound')
    return data + b'\n'


def read_frames(connection, buffer):
    """Yield up to eight complete frames without blocking on a partial message."""
    for _ in range(8):
        newline = buffer.find(b'\n')
        if newline < 0:
            try:
                block = connection.recv(MAX_MESSAGE + 1 - len(buffer))
            except BlockingIOError:
                return
            if not block:
                raise ConnectionError('movement stream closed')
            buffer.extend(block)
            newline = buffer.find(b'\n')
            if newline < 0:
                if len(buffer) > MAX_MESSAGE:
                    raise ValueError('movement frame too large')
                return
        message = json.loads(bytes(buffer[:newline]).decode('ascii'),
                             object_pairs_hook=_pairs, parse_constant=_reject_constant)
        del buffer[:newline + 1]
        if type(message) is not dict:
            raise ValueError('movement message object required')
        yield message


def validate_pilot_roster(message, *, epoch, own_index):
    indices = message.get('ship_indices')
    if (set(message) != {'kind', 'window', 'epoch', 'ship_indices'} or
            message['epoch'] != epoch or type(indices) is not list or len(indices) > MAX_COCKPIT_PLAYBACK_PILOTS or
            any(type(index) is not int or not 1 <= index <= 200000 or index == own_index
                for index in indices) or
            any(left >= right for left, right in zip(indices, indices[1:]))):
        raise ValueError('invalid movement pilot roster')
    return tuple(indices)


def validate_view(sector, indices):
    if (type(sector) is not str or not SECTOR.fullmatch(sector) or
            type(indices) is not list or len(indices) > MAX_INDICES or
            any(type(index) is not int or not 1 <= index <= 200000 for index in indices) or
            len(indices) != len(set(indices))):
        raise ValueError('invalid observed sector or ship indices')


def normalize_views(views, *, own_index=None):
    """Validate a bounded replacement and merge rows for the same sector."""
    if type(views) is not list or len(views) > MAX_INDICES:
        raise ValueError('invalid observed views')
    merged = {}
    for row in views:
        if type(row) is not dict or set(row) != {'sector_macro', 'indices'}:
            raise ValueError('invalid observed view row')
        sector, indices = row['sector_macro'], row['indices']
        validate_view(sector, indices)
        selected = set(indices) - {own_index}
        if selected:
            merged.setdefault(sector, set()).update(selected)
    if len(merged) > 2 or sum(map(len, merged.values())) > MAX_INDICES:
        raise ValueError('observed views exceed their bounds')
    return {sector: frozenset(indices) for sector, indices in merged.items()}


def view_matches(views, index, sector):
    return index in views.get(sector, ())
