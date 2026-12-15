"""Assess coherent native flight samples without making playback decisions."""
from dataclasses import dataclass
from itertools import pairwise
from math import hypot

from .company_motion_trail import compact_point, validate_trail
from .experimental_tcp_motion import REAL_TIME_MOTION_VERSIONS, check_motion_progress, motion_value

UNEXPLAINED_LATERAL_LIMIT_M = 50.0
_SCOPE_FIELDS = ('version', 'epoch', 'generation', 'index', 'sector_macro')


@dataclass(frozen=True, slots=True)
class LateralStep:
    from_sequence: int
    to_sequence: int
    metres: float


@dataclass(frozen=True, slots=True)
class FlightPathAssessment:
    coverage: str
    reason: str | None
    checked_steps: int
    first_excess: LateralStep | None
    maximum: LateralStep | None
    indeterminate_steps: int


def _sample(value):
    sample = motion_value(value, allow_v4=True)
    if sample['version'] not in REAL_TIME_MOTION_VERSIONS:
        raise ValueError('flight path requires a real-time motion version')
    return sample


def _perpendicular_norm(vector, direction):
    projection = sum(component * axis for component, axis in zip(vector, direction, strict=True))
    return hypot(*(component - projection * axis for component, axis in zip(vector, direction, strict=True)))


def _lateral_residual(start, end):
    duration = end[2] - start[2]
    displacement = [b - a for a, b in zip(start[3:6], end[3:6], strict=True)]
    start_rate, end_rate = start[6:], end[6:]
    combined_rate = [a + b for a, b in zip(start_rate, end_rate, strict=True)]
    speed = hypot(*combined_rate)
    if speed <= 1e-9:
        if max(hypot(*start_rate), hypot(*end_rate)) <= 1e-9:
            return hypot(*displacement)
        # Opposing rates leave no reliable lateral axis.
        return None

    direction = [component / speed for component in combined_rate]
    rate_change = [b - a for a, b in zip(start_rate, end_rate, strict=True)]
    explained = duration * _perpendicular_norm(rate_change, direction)
    return max(0.0, _perpendicular_norm(displacement, direction) - explained)


def _attach_anchor(previous, current, points):
    if previous is None:
        return points, 'no_anchor'
    if any(previous[field] != current[field] for field in _SCOPE_FIELDS):
        return points, 'different_scope'
    check_motion_progress(current, previous)
    sequence = previous['sequence']
    if sequence >= current['sequence']:
        raise ValueError('flight path anchor must precede the current pose')
    if previous['real_velocity'] is None:
        if points:
            first = points[0]
            if first[0] <= sequence:
                raise ValueError('flight trail crosses an unknown-velocity anchor')
            if first[2] <= previous['capture_time'] or first[1] < previous['source_time']:
                raise ValueError('flight trail clocks precede the known anchor')
        return points, 'unknown_velocity'

    anchor = compact_point(previous)
    for i, point in enumerate(points):
        if point[0] == sequence:
            if point != anchor:
                raise ValueError('flight trail changed the known anchor')
            return points[i:], None
        if point[0] > sequence:
            if point[2] <= anchor[2] or point[1] < anchor[1]:
                raise ValueError('flight trail clocks precede the known anchor')
            if point[0] == sequence + 1:
                return [anchor, *points[i:]], None
            return points[i:], 'gap'
    return points, 'unknown_velocity'


def assess_flight_path(previous, current, trail):
    """Return local evidence for consecutive source samples on one motion stream.

    Pass None for an unknown anchor or after crossing a receive window. Motion
    snapshots do not identify their receive window. A partial suffix can show
    an excessive internal step without resolving the missing connection.
    Consecutive coverage describes sequence continuity. Opposing rates may
    still make individual steps indeterminate. No outcome attributes cause
    or authorizes a native write, track reset, or deadline refresh.
    """
    current = _sample(current)
    previous = None if previous is None else _sample(previous)
    points = validate_trail(current, trail)
    if current['real_velocity'] is not None:
        points.append(compact_point(current))
    points, reason = _attach_anchor(previous, current, points)
    if not points and reason == 'no_anchor':
        reason = 'unknown_velocity'

    checked = indeterminate = 0
    first_excess = maximum = None
    for start, end in pairwise(points):
        residual = _lateral_residual(start, end)
        if residual is None:
            indeterminate += 1
            continue
        checked += 1
        step = LateralStep(start[0], end[0], residual)
        if maximum is None or residual > maximum.metres:
            maximum = step
        if first_excess is None and residual > UNEXPLAINED_LATERAL_LIMIT_M:
            first_excess = step
    coverage = 'consecutive' if reason is None else 'partial'
    return FlightPathAssessment(coverage, reason, checked, first_excess, maximum, indeterminate)
