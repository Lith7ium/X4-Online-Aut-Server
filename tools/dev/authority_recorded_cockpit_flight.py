"""Recorded V4 input and evidence checks for the disposable native cockpit fixture."""

from bisect import bisect_left
import json
import math

from authority.experimental_tcp_motion import motion_value


def parse_vec(text):
    parts = [float(x) for x in text.split(',')]
    return {'x': parts[0], 'y': parts[1], 'z': parts[2]}


def vec_dist(first, second):
    return math.dist(tuple(first[axis] for axis in 'xyz'), tuple(second[axis] for axis in 'xyz'))


def load_recorded_flight(payload):
    """Load sanitized, relative V4 samples without constructing missing packets."""
    data = json.loads(payload)
    header = {'samples', 'brake_capture_s', 'brake_sequences', 'settled_sequence',
              'capture_time_basis', 'source_time_basis'}
    fields = {'version', 'sequence', 'source_time', 'capture_time', 'x', 'y', 'z', 'real_velocity', 'attitude'}
    if type(data) is not dict or set(data) != header or type(data['samples']) is not list:
        raise ValueError('invalid recorded-flight document')
    samples = []
    for row in data['samples']:
        if type(row) is not dict or set(row) != fields or row['version'] != 4 or row['real_velocity'] is None:
            raise ValueError('recorded flight requires complete V4 samples')
        value = {key: val for key, val in row.items() if key != 'attitude'}
        validated = motion_value(dict(value, epoch='0' * 32, generation='0' * 32, index=2,
                                      sector_macro='fixture', orientation=row['attitude']), allow_v4=True)
        samples.append(validated)
    if len(samples) < 3 or any(samples[0][key] != 0 for key in ('capture_time', 'source_time')):
        raise ValueError('recorded flight requires a zero-relative start and a stationary tail')
    for previous, current in zip(samples, samples[1:]):
        if not (current['sequence'] > previous['sequence'] and current['capture_time'] > previous['capture_time']
                and current['source_time'] >= previous['source_time']):
            raise ValueError('recorded flight timestamps and sequences must advance')
    brake = data['brake_capture_s']
    if type(brake) not in (int, float) or not 0 < brake < samples[-1]['capture_time']:
        raise ValueError('recorded flight requires an interior brake marker')
    right = bisect_left([sample['capture_time'] for sample in samples], brake)
    if data['brake_sequences'] != [sample['sequence'] for sample in samples[right - 1:right + 1]]:
        raise ValueError('recorded flight brake bracket differs from the submitted samples')
    settled_sequence = data['settled_sequence']
    if type(settled_sequence) is not int:
        raise ValueError('recorded flight requires an integral settled sequence')
    tail = [row for row in samples if row['sequence'] >= settled_sequence]
    if (not tail or tail[0]['sequence'] != settled_sequence or tail[0]['capture_time'] <= brake
            or tail[-1]['capture_time'] - tail[0]['capture_time'] < .25
            or any(any(row['real_velocity'].values()) or vec_dist(row, tail[0]) > .05 for row in tail)):
        raise ValueError('recorded flight requires independent zero-speed samples at its endpoint')
    if any(samples[0]['real_velocity'].values()):
        raise ValueError('recorded flight must start stationary to use the position-only grant baseline')
    return samples, brake, settled_sequence


def projected_distance(point, start, end):
    line = {axis: end[axis] - start[axis] for axis in 'xyz'}
    scale = sum(value * value for value in line.values())
    if not scale:
        return vec_dist(point, start), 0.0
    fraction = min(1.0, max(0.0, sum((point[axis] - start[axis]) * line[axis] for axis in 'xyz') / scale))
    return vec_dist(point, {axis: start[axis] + fraction * line[axis] for axis in 'xyz'}), fraction


def place_recorded_flight(samples, source, sector, start, own, radar_range):
    offset = {axis: start[axis] - samples[0][axis] for axis in 'xyz'}
    epoch, index = source.registry
    placed = [motion_value(dict(sample, epoch=epoch, index=index,
                               generation=source.local_generation, sector_macro=sector,
                               **{axis: sample[axis] + offset[axis] for axis in 'xyz'}), allow_v4=True)
              for sample in samples]
    if not math.isfinite(radar_range) or radar_range <= 0:
        raise ValueError('recorded flight requires native radar range for the observed ship')
    nearest = min(projected_distance(own, before, after)[0] for before, after in zip(placed, placed[1:]))
    farthest = max(vec_dist(own, sample) for sample in placed)
    if nearest < 400 or farthest > radar_range - 400:
        raise ValueError('recorded flight leaves the observing ship clearance or radar corridor')
    return placed, {'min_clearance_m': nearest, 'max_range_m': farthest, 'native_radar_range_m': radar_range}


def angular_delta(before, after):
    return math.remainder(after - before, math.tau)


def attitude_error(actual, reference):
    return max(abs(angular_delta(actual[axis], reference[axis])) for axis in ('yaw', 'pitch', 'roll'))


def recorded_attitude_probe(probe):
    fields = probe.get('ffi_rot', '').split(',')
    if len(fields) != 3:
        return None
    rotation = tuple(map(float, fields))
    if not all(map(math.isfinite, rotation)):
        return None
    return dict(zip(('yaw', 'pitch', 'roll'), rotation))


def braking_probe_times(samples, brake):
    """Choose moving deceleration witnesses and stop using the first near-zero source sample."""
    times = [sample['capture_time'] for sample in samples]
    speeds = [math.hypot(*sample['real_velocity'].values()) for sample in samples]
    first_after_brake = bisect_left(times, brake)
    stop_index = next(index for index in range(first_after_brake, len(samples)) if speeds[index] <= .05)
    peak_index = max(range(first_after_brake - 1, stop_index + 1), key=speeds.__getitem__)
    if peak_index == stop_index:
        raise ValueError('recorded flight has no moving brake interval')
    probes = []
    for fraction_of_peak in (.85, .45):
        target_speed = speeds[peak_index] * fraction_of_peak
        for index in range(peak_index + 1, stop_index + 1):
            if speeds[index - 1] > target_speed >= speeds[index]:
                fraction = (speeds[index - 1] - target_speed) / (speeds[index - 1] - speeds[index])
                crossing = times[index - 1] + fraction * (times[index] - times[index - 1])
                probes.append(crossing)
                break
    if len(probes) != 2 or not brake < probes[0] < probes[1] < times[stop_index]:
        raise ValueError('recorded flight has no measured braking interval for both moving probes')
    return probes, times[stop_index]


def recorded_motion_witness(entry, samples):
    """Compare native position, speed, and attitude to the time-bracketed source corridor."""
    probe = entry['readback']
    if probe.get('status') != 'ok':
        return None, False
    pose = parse_vec(probe['md_xyz'])
    speed = float(probe['md_tot_mps'])
    corridor = [(before, after) for before, after in zip(samples, samples[1:])
                if after['capture_time'] >= entry['issued_s'] - .7 and before['capture_time'] <= entry['received_s']]
    if not corridor or not math.isfinite(speed) or not all(math.isfinite(value) for value in pose.values()):
        return None, False

    def nearest_segment(position):
        return min(
            ((projected_distance(position, before, after), before, after) for before, after in corridor),
            key=lambda segment: segment[0][0],
        )

    (error, fraction), before, after = nearest_segment(pose)
    expected_speed = math.hypot(*(before['real_velocity'][axis]
                                 + fraction * (after['real_velocity'][axis] - before['real_velocity'][axis])
                                 for axis in 'xyz'))
    entry.update(source_corridor_error_m=error, source_speed_at_nearest_position_mps=expected_speed)
    observed = recorded_attitude_probe(probe)
    orientation_matches = False
    if observed is not None and probe.get('ffi_xyz'):
        ffi_pose = parse_vec(probe['ffi_xyz'])
        (ffi_error, ffi_fraction), before, after = nearest_segment(ffi_pose)
        orientation = {axis: before['orientation'][axis]
                       + ffi_fraction * angular_delta(before['orientation'][axis], after['orientation'][axis])
                       for axis in observed}
        rotation_error = attitude_error(observed, orientation)
        entry.update(native_attitude_error_rad=rotation_error, source_corridor_ffi_error_m=ffi_error)
        orientation_matches = ffi_error <= 50 and rotation_error <= .08
    follows_motion = error <= 50 and expected_speed > 0 and .7 * expected_speed <= speed <= 1.3 * expected_speed
    return pose if follows_motion else None, orientation_matches


def verify_recorded_flight(samples, measurements, delivery, acknowledged, ready, own, fast, brake, brake_end):
    endpoint = samples[-1]
    ready_reads = [entry['readback'] for entry in measurements if entry['readback'].get('status') == 'ok']
    observed_moving = [recorded_motion_witness(entry, samples)
                       for entry in measurements if entry['phase'] == 'moving']
    braking = [entry for entry in measurements if entry['phase'] == 'brake']
    observed_braking = [recorded_motion_witness(entry, samples) for entry in braking]
    settled = [entry['readback'] for entry in measurements if entry['phase'] == 'settled'
               and entry['readback'].get('status') == 'ok']
    stationary = [parse_vec(probe['md_xyz']) for probe in settled]
    settled_attitudes = [recorded_attitude_probe(probe) for probe in settled]
    delays = [entry['service_accepted_s'] - entry['capture_s'] for entry in delivery
              if 'service_accepted_s' in entry]
    timing_budget = min(after['capture_time'] - before['capture_time']
                        for before, after in zip(samples, samples[1:])) / 2
    checks = {
        'source_delivered': len(delays) == len(samples) and acknowledged.get('sequence') == endpoint['sequence'],
        'source_delivery_timing': len(delays) == len(samples) and all(0 <= delay <= timing_budget for delay in delays),
        'native_actor_and_sector': len(ready_reads) == len(measurements) and all(
            probe['md_actor'] == ready['remote_actor'] and probe['md_sector'] == ready['remote_sector']
            and probe.get('is_active_pilot') == 'true' for probe in ready_reads),
        'native_within_radar_and_clearance': len(ready_reads) == len(measurements) and all(
            400 <= vec_dist(parse_vec(probe['md_xyz']), parse_vec(probe['md_own_xyz']))
            <= float(probe.get('radar_range_m', 'nan')) - 400 for probe in ready_reads),
        'native_moving_positions_and_speed': all(pose is not None for pose, _ in observed_moving)
        and vec_dist(*(pose for pose, _ in observed_moving)) > .25 * vec_dist(fast[0], fast[-1]),
        'native_braking_position_and_speed': all(pose is not None for pose, _ in observed_braking)
        and all(brake < entry['issued_s'] <= entry['received_s'] < brake_end for entry in braking),
        'native_attitude': all(matches for _, matches in (*observed_moving, *observed_braking))
        and len(settled_attitudes) == 2 and all(
            attitude is not None and attitude_error(attitude, endpoint['orientation']) <= .08
            for attitude in settled_attitudes),
        'native_stop_speed': len(settled) == 2 and all(abs(float(probe['md_tot_mps'])) <= .05 for probe in settled),
        'native_stop_position': len(stationary) == 2 and all(vec_dist(pose, endpoint) <= 3 for pose in stationary)
        and vec_dist(*stationary) <= .05,
        'own_ship_stationary': len(ready_reads) == len(measurements) and all(
            vec_dist(parse_vec(probe['md_own_xyz']), own) <= .05 for probe in ready_reads),
    }
    return checks, max(delays, default=None), timing_budget
