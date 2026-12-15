"""Bounded position and velocity history for an opted-in pilot motion stream."""
from collections import deque

from .experimental_tcp_motion import check_motion_progress, motion_value


MAX_TRAIL_POINTS = 3
MAX_TRAIL_SECONDS = 1.0


def compact_point(sample):
    """Encode one already validated native sample in the enclosing ship's frame."""
    return [sample['sequence'], sample['source_time'], sample['capture_time'],
            sample['x'], sample['y'], sample['z'],
            *(sample['real_velocity'][axis] for axis in 'xyz')]


def _track(sample):
    return (sample['version'], sample['epoch'], sample['generation'], sample['index'], sample['sector_macro'])


def validate_trail(sample, rows):
    """Check the contiguous suffix ending just before an already validated current pose."""
    if type(rows) is not list or len(rows) > MAX_TRAIL_POINTS or (rows and sample['real_velocity'] is None):
        raise ValueError('invalid flight trail length or baseline')
    previous = None
    for sequence, row in enumerate(rows, start=sample['sequence'] - len(rows)):
        if type(row) is not list or len(row) != 9 or type(row[0]) is not int or row[0] != sequence:
            raise ValueError('flight trail is not consecutive')
        # Historical points have no attitude. Validate their shared XYZ and
        # clock fields with the same rules as an ordinary real-time pose.
        point = motion_value(dict(version=3, epoch=sample['epoch'], generation=sample['generation'],
                                  index=sample['index'], sector_macro=sample['sector_macro'],
                                  sequence=sequence, source_time=row[1], capture_time=row[2],
                                  x=row[3], y=row[4], z=row[5], real_velocity=dict(zip('xyz', row[6:]))))
        check_motion_progress(point, previous)
        if not (0 < sample['capture_time'] - point['capture_time'] <= MAX_TRAIL_SECONDS
                and point['source_time'] <= sample['source_time']):
            raise ValueError('flight trail is outside the current clock interval')
        previous = point
    return [row.copy() for row in rows]


class FlightTrail:
    """Retain only consecutive captures on one current native ship and sector."""

    def __init__(self):
        self._points = deque(maxlen=MAX_TRAIL_POINTS + 1)
        self._track = None

    def clear(self):
        self._points.clear()
        self._track = None

    def record(self, sample):
        track = _track(sample)
        if (sample['real_velocity'] is None or track != self._track
                or (self._points and self._points[-1][0] + 1 != sample['sequence'])):
            self.clear()
        if sample['real_velocity'] is not None:
            self._track = track
            self._points.append(compact_point(sample))

    def previous_points(self, sample):
        if (sample['real_velocity'] is None or _track(sample) != self._track or not self._points
                or compact_point(sample) != self._points[-1]):
            return []
        return [row.copy() for row in self._points
                if 0 < sample['capture_time'] - row[2] <= MAX_TRAIL_SECONDS]
