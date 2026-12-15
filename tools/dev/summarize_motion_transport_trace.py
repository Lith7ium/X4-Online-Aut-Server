"""Summarize private movement transport timing without copying pose or grant data."""
import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
import statistics

ROLES = {
    'source': ('source_selected', 'source_write_started'),
    'provider': ('provider_accepted', 'provider_write_started'),
    'observer': ('observer_decoded',),
}


def same_client_clock(source, observer, source_index, observer_index):
    """Match distinct Linux processes by boot, time namespace and clock offsets."""
    if not source or not observer:
        return False
    return (all(source.get(key) and source.get(key) == observer.get(key)
                for key in ('boot_id', 'namespace', 'offsets'))
            and source.get('clock') == observer.get('clock') == 'linux-monotonic'
            and type(source.get('pid')) is int and type(observer.get('pid')) is int
            and source['pid'] != observer['pid']
            and source.get('verified_native_seat') == source_index
            and observer.get('verified_native_seat') == observer_index)


def summarize(traces, source_index, observer_index, *, capture_start=-math.inf, capture_end=math.inf,
              source_clock=None, observer_clock=None):
    if source_index == observer_index or capture_start > capture_end:
        raise ValueError('distinct seats and an ordered capture window are required')
    clock_proven = same_client_clock(source_clock, observer_clock, source_index, observer_index)
    stages = {stage: defaultdict(list) for names in ROLES.values() for stage in names}
    overwritten = {}
    for role, expected in ROLES.items():
        trace = traces[role]
        overwritten[role] = trace['overwritten']
        if type(overwritten[role]) is not int or overwritten[role] < 0:
            raise ValueError('invalid trace overwrite count')
        for row in trace['rows']:
            stage = row['stage']
            if stage not in expected or row['index'] != source_index:
                continue
            if stage in ('provider_write_started', 'observer_decoded') and row['observer_index'] != observer_index:
                continue
            capture = row['source_capture_s']
            if not math.isfinite(capture) or not math.isfinite(row['monotonic_s']):
                raise ValueError('nonfinite movement timestamp')
            if not capture_start <= capture <= capture_end:
                continue
            key = row['window'], row['index'], row['generation'], row['sequence'], capture
            stages[stage][key].append(row['monotonic_s'])

    capture = 'source capture'
    metrics = [
        ('Capture to source selection', capture, 'source_selected'),
        ('Capture to source write start', capture, 'source_write_started'),
        ('Source selection to write start', 'source_selected', 'source_write_started'),
        ('Provider acceptance to observer write start', 'provider_accepted', 'provider_write_started'),
    ]
    residual = 'Source to observer minus measured provider interval'
    capture_to_decode = 'Native source capture to observer decode, shared clock'
    if clock_proven:
        metrics += [(capture_to_decode, capture, 'observer_decoded'),
                    ('Source write start to observer decode, shared clock', 'source_write_started', 'observer_decoded'),
                    (residual, 'source_write_started', 'observer_decoded')]
    stats = {}
    for label, earlier, later in metrics:
        durations = []
        invalid = 0
        for key, ends in stages[later].items():
            if label == capture_to_decode and len(stages['source_write_started'].get(key, [])) != 1:
                continue
            starts = [key[-1]] if earlier == capture else stages[earlier].get(key, [])
            if len(starts) != 1 or len(ends) != 1:
                continue
            elapsed = ends[0] - starts[0]
            if label == residual:
                accepted = stages['provider_accepted'].get(key, [])
                written = stages['provider_write_started'].get(key, [])
                if len(accepted) != 1 or len(written) != 1:
                    continue
                provider_duration = written[0] - accepted[0]
                if provider_duration < 0:
                    invalid += 1
                    continue
                elapsed -= provider_duration
            if elapsed < 0:
                invalid += 1
            else:
                durations.append(elapsed * 1000)
        durations.sort()
        stats[label] = dict(paired=len(durations), negative=invalid,
                            median=statistics.median(durations) if durations else None,
                            p95=durations[math.ceil(.95 * len(durations)) - 1] if durations else None,
                            maximum=durations[-1] if durations else None)
    pairs = [('source_selected', 'source_write_started'), ('source_write_started', 'provider_accepted'),
             ('provider_accepted', 'provider_write_started'), ('provider_write_started', 'observer_decoded')]
    omitted = {f'{earlier} → {later}': len(stages[earlier].keys() - stages[later].keys())
               for earlier, later in pairs}
    return dict(stages={name: len(rows) for name, rows in stages.items()}, overwritten=overwritten,
                ambiguous={name: sum(len(values) > 1 for values in rows.values()) for name, rows in stages.items()},
                unmatched=omitted, measurements=stats, same_client_clock=clock_proven)


def render(result):
    lines = ['## Movement transport timing', '',
             '| Interval | Pairs | Median ms | P95 ms | Max ms | Negative excluded |',
             '| --- | ---: | ---: | ---: | ---: | ---: |']
    for label, row in result['measurements'].items():
        values = ['—' if row[key] is None else f'{row[key]:.3f}' for key in ('median', 'p95', 'maximum')]
        lines.append(f"| {label} | {row['paired']} | {' | '.join(values)} | {row['negative']} |")
    lines += ['', 'Stage keys retained and ambiguous keys excluded from timing.', '',
              '| Stage | Retained | Ambiguous |', '| --- | ---: | ---: |']
    for name, count in result['stages'].items():
        lines.append(f"| {name} | {count} | {result['ambiguous'][name]} |")
    lines += ['', 'Earlier stage keys without a later match are reported as unmatched. These can reflect '
              'replacement, visibility, backpressure, recording bounds or overwritten rows.', '',
              *(f'- {name} — {count}' for name, count in result['unmatched'].items()), '',
              'Overwritten rows, including outside the selected capture window.', '',
              *(f'- {role} — {count}' for role, count in result['overwritten'].items()), '']
    if not result['same_client_clock']:
        lines.append('Source-to-observer elapsed time was omitted because a common client clock was not established.')
    if result['same_client_clock']:
        lines.append('The residual subtracts only an elapsed provider interval. It includes relay, transport '
                     'and endpoint scheduling outside that interval.')
    lines.append('Write start means the first successful send. Provider and client timestamps were not subtracted.')
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for role in ROLES:
        parser.add_argument(f'--{role}', type=Path, required=True, help=f'{role} launcher result.json')
    parser.add_argument('--source-index', type=int, required=True)
    parser.add_argument('--observer-index', type=int, required=True)
    parser.add_argument('--source-clock', type=Path)
    parser.add_argument('--observer-clock', type=Path)
    parser.add_argument('--capture-start', type=float, default=-math.inf)
    parser.add_argument('--capture-end', type=float, default=math.inf)
    args = parser.parse_args()
    traces = {role: json.loads(getattr(args, role).read_bytes())['motion_transport_trace'] for role in ROLES}
    source_clock = json.loads(args.source_clock.read_bytes()) if args.source_clock else None
    observer_clock = json.loads(args.observer_clock.read_bytes()) if args.observer_clock else None
    print(render(summarize(traces, args.source_index, args.observer_index, capture_start=args.capture_start,
                           capture_end=args.capture_end, source_clock=source_clock, observer_clock=observer_clock)))


if __name__ == '__main__':
    main()
