"""Read the part of an owned X4 log that belongs to one menu join."""


class MenuSessionLog:
    def __init__(self, read_snapshot, menu_marker):
        self._read_snapshot = read_snapshot
        self._snapshot = read_snapshot()
        self._start = len(self._snapshot)
        self._marker = menu_marker
        self._text = b''
        self._returned = False

    def read(self):
        """Check the underlying log on each call and reuse the last verified text."""
        snapshot = self._read_snapshot()
        if snapshot is not self._snapshot:
            if not snapshot.startswith(self._snapshot):
                raise RuntimeError('private menu log changed')
            if len(snapshot) > len(self._snapshot):
                # The menu marker can straddle two reads, including the first
                # two reads after admission. Earlier sessions do not count.
                scan_from = max(self._start, len(self._snapshot) - len(self._marker) + 1)
                self._returned = self._returned or snapshot.find(self._marker, scan_from) >= 0
                self._text = snapshot[self._start:]
            self._snapshot = snapshot
        return self._text

    def returned_to_menu(self):
        self.read()
        return self._returned
