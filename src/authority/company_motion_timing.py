"""Bounded in-process timing for private movement transport experiments."""
from collections import deque

from .company_npc_measurement import native_capture_now


class MotionTransportTrace:
    """Retain local timestamps and sample IDs without performing I/O during polling.

    Pass as `transport_trace` to a motion service or reconnecting motion client.
    Export `rows()` and `overwritten` after the measured interval.

    Source selection records the newest valid pose returned by the local reader.
    Provider acceptance records the validated sample just before fanout. Write
    stages record the first successful send of any bytes on that host's transport
    socket. A partial write produces one record and does not establish when the
    complete frame reached the peer. Observer decode records a validated snapshot
    before local dispatch and deduplication. It does not record a native readback.

    Pair rows by window, index, wire generation, and sequence. Use observer_index
    for the provider-to-observer leg. monotonic_s uses the recording host's clock,
    and source_capture_s uses the publisher's native capture clock. Both select
    QPC on Windows. Do not subtract these clocks across machines.
    """

    def __init__(self, *, capacity=4096):
        if type(capacity) is not int or not 1 <= capacity <= 16384:
            raise ValueError('invalid motion timing capacity')
        self._rows = deque(maxlen=capacity)
        self.overwritten = 0

    def record(self, stage, sample, window, observer=None):
        timestamp = native_capture_now()
        self.overwritten += len(self._rows) == self._rows.maxlen
        self._rows.append({
            'stage': stage, 'monotonic_s': timestamp, 'window': window,
            'index': sample['index'], 'generation': sample['generation'],
            'sequence': sample['sequence'], 'source_capture_s': sample['capture_time'],
            'observer_index': observer,
        })

    def rows(self):
        return [dict(row) for row in self._rows]

    def report(self):
        """Export once the caller finishes polling its private test session."""
        return {'rows': self.rows(), 'overwritten': self.overwritten}
