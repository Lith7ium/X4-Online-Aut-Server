"""Compare last server-accepted pilot positions with a quiescent confirmed save."""
import argparse
from collections import Counter
import json
from math import dist, isfinite
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))

from authority.checkpoints import CheckpointStore
from authority.marker_evidence import verify_saved_marker
from authority.registry_availability_evidence import verify_join_snapshot


_AXES = 'xyz'


def _xyz(attrs):
    xyz = tuple(float(attrs.get(axis, 0)) for axis in _AXES)
    if not all(map(isfinite, xyz)):
        raise ValueError('nonfinite position')
    return xyz


def _saved_positions(checkpoint, indices):
    """Reuse the verified index observer and resolve only ordinary sector children."""
    stack, ships = [], {}

    def observe(tag, depth, attrs, index):
        del stack[depth - 2:]
        node = {'tag': tag, 'attrs': attrs}
        if tag == 'component' and attrs.get('class') in ('sector', 'zone'):
            node['position'] = (0, 0, 0)
        if index in indices and tag == 'component' and attrs.get('owner') == 'player':
            node['position'] = (0, 0, 0)
            ancestors = [i for i, item in enumerate(stack) if item['tag'] == 'component']
            sectors = [i for i in ancestors if stack[i]['attrs'].get('class') == 'sector']
            if len(sectors) == 1 and node['attrs'].get('connection') == 'space':
                sector = sectors[0]
                frames = [i for i in ancestors if i > sector]
                if not frames:
                    parents = [(sector, len(stack), 'ships')]
                elif len(frames) == 1 and stack[frames[0]]['attrs'].get('class') == 'zone':
                    parents = [(sector, frames[0], 'zones'), (frames[0], len(stack), 'ships')]
                else:
                    parents = []
                if parents and all(
                    [item['tag'] for item in stack[parent + 1:child]] == ['connections', 'connection']
                    and stack[child - 1]['attrs'].get('connection') == link
                    for parent, child, link in parents
                ):
                    ships[index] = (stack[sector]['attrs'].get('macro'), node,
                                    stack[frames[0]] if frames else None)
        if stack and tag == 'offset' and 'position' in stack[-1]:
            frame = stack[-1]
            if frame.get('offset_seen') or attrs:
                frame['invalid'] = True
            frame['offset_seen'] = True
        if len(stack) >= 2 and stack[-1]['tag'] == 'offset' and 'position' in stack[-2]:
            frame = stack[-2]
            if tag == 'position' and not frame.get('position_seen') and set(attrs) <= set(_AXES):
                try:
                    frame['position'] = _xyz(attrs)
                except (ValueError, OverflowError):
                    frame['invalid'] = True
                frame['position_seen'] = True
            elif tag in ('rotation', 'quaternion') and frame['attrs'].get('class') != 'zone':
                pass  # The ship's own orientation does not rotate its origin.
            else:
                frame['invalid'] = True
        stack.append(node)

    verify_join_snapshot(checkpoint, observe_universe=observe)
    return {
        index: (sector, tuple(a + b for a, b in zip(ship['position'], zone['position']))
                if zone else ship['position'])
        for index, (sector, ship, zone) in ships.items()
        if sector and not ship.get('invalid') and not (zone and zone.get('invalid'))
    }


def _valid_motion_window(position, paused_window):
    if not isinstance(position, dict):
        return False
    observed = position.get('window')
    return type(observed) is int and 0 < observed < paused_window and observed % 2 == 1


def compare(result, store, *, tolerance=1.0):
    """Grade the last running window only. Show earlier observations for context."""
    if (not isinstance(result, dict) or result.get('success') is not True or result.get('final_world_state') != 'paused'
            or result.get('owned_processes_remaining') != []
            or 'cleanup_errors' in result or 'cleanup_error' in result):
        return {'status': 'unknown', 'reason': 'provider result is not a clean terminal pause'}
    checkpoint = store.latest_marked_confirmed()
    if (store.latest() != checkpoint or result.get('final_checkpoint_id') != checkpoint.checkpoint_id
            or result.get('final_checkpoint_sha256') != checkpoint.sha256):
        return {'status': 'unknown', 'reason': 'result, CURRENT and CONFIRMED do not identify the same checkpoint'}
    proof = dict(checkpoint_id=checkpoint.checkpoint_id, sha256=checkpoint.sha256, marker=checkpoint.marker)
    verify_saved_marker(checkpoint, checkpoint.marker,
                        script_name='X4AuthorityCheckpointMarker', cue_name='MarkerState')
    traffic = result.get('company_motion_participants')
    if not isinstance(traffic, dict):
        return dict(proof, status='unknown', reason='missing participant observations')
    window = traffic.get('window')
    # Window 0 is paused. Each actual resume or pause increments the counter.
    if type(window) is not int or window < 2 or window % 2 or traffic.get('running') is not False:
        return dict(proof, status='unknown', reason='missing terminal movement window')
    active, closed = traffic.get('active'), traffic.get('recently_closed')
    if not isinstance(active, list) or not isinstance(closed, list):
        return dict(proof, status='unknown', reason='incomplete participant observations')
    rows = active + closed
    if not rows or any(not isinstance(row, dict) or type(row.get('ship_index')) is not int for row in rows):
        return dict(proof, status='unknown', reason='missing or invalid registered ship observations')
    counts = Counter(row['ship_index'] for row in rows)
    saved = _saved_positions(checkpoint, counts)
    pilots = []
    omitted = traffic.get('older_grants_omitted')
    incomplete = type(omitted) is not int or omitted != 0
    for row in rows:
        index = row['ship_index']
        position = row.get('last_accepted_position')
        item = {'ship_index': index, 'status': 'unknown'}
        pilots.append(item)
        if counts[index] != 1 or incomplete:
            item['reason'] = 'ship was reassigned or earlier assignments were omitted'
        elif not _valid_motion_window(position, window):
            item['reason'] = 'no accepted position in a valid running window'
        elif index not in saved:
            item['reason'] = 'no unambiguous operational Company ship in an ordinary saved sector frame'
        elif any(type(position.get(axis)) not in (int, float) for axis in _AXES):
            item['reason'] = 'invalid accepted XYZ'
        elif not isinstance(position.get('sector_macro'), str) or not position['sector_macro']:
            item['reason'] = 'missing accepted sector'
        else:
            sector, xyz = saved[index]
            try:
                expected = _xyz(position)
            except (ValueError, OverflowError):
                item['reason'] = 'invalid accepted XYZ'
                continue
            delta = dist(xyz, expected) if sector == position['sector_macro'] else None
            if delta is not None and not isfinite(delta):
                item['reason'] = 'invalid position distance'
                continue
            comparison = dict(status='match' if delta is not None and delta <= tolerance else 'mismatch',
                              accepted_sector=position['sector_macro'], accepted_xyz_m=expected,
                              saved_sector=sector, saved_xyz_m=xyz, distance_m=delta)
            if position['window'] == window - 1:
                item.update(comparison)
            else:
                # After the pilot leaves, orders or NPC control can legitimately move the ship.
                # Keep the older observation visible without treating it as a final position.
                item['reason'] = 'no accepted position in the final running window'
                item['earlier_observation'] = dict(comparison, window=position['window'])
    status = ('mismatch' if any(item['status'] == 'mismatch' for item in pilots)
              else 'unknown' if any(item['status'] == 'unknown' for item in pilots) else 'match')
    return dict(proof, status=status, final_running_window=window - 1, tolerance_m=tolerance, pilots=pilots)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('result', type=Path, help='terminal provider result.json')
    parser.add_argument('checkpoints', type=Path, help='directory containing CURRENT and CONFIRMED')
    args = parser.parse_args()
    try:
        result = json.loads(args.result.read_bytes())
        report = compare(result, CheckpointStore(args.checkpoints))
    except (OSError, ValueError, TypeError, RecursionError, OverflowError) as error:
        report = {'status': 'unknown', 'reason': str(error)}
    print(json.dumps(report, indent=2, allow_nan=False))
    return {'match': 0, 'mismatch': 1, 'unknown': 2}[report['status']]


if __name__ == '__main__':
    raise SystemExit(main())
