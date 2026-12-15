"""Read-only evidence for the observed X4 MD marker save representation.

This validates a marker in saved bytes, not an X4 load or a multiplayer session.
The caller supplies the exact MD script and cue names for the intended schema.
A bounded reference index usually resolves the marker in one streaming pass.
"""
import gzip
import hashlib
import os
import re
import stat
import zlib
from xml.parsers import expat

from .checkpoints import Checkpoint, MAX_COMPRESSED, MAX_XML

_CHUNK = 64 * 1024
_MAX_DEPTH = 1024
_MAX_TOKEN = 4 * 1024 * 1024
_HEX = re.compile(r'[0-9a-f]{32}\Z')
_NAME = re.compile(r'[A-Za-z_][A-Za-z0-9_]{0,127}\Z')
_REF = re.compile(r'[0-9]{1,32}\Z')
_MAX_REFERENCE_IDS = 8192


class MarkerEvidenceError(ValueError):
    """The saved marker is missing, ambiguous, malformed or different."""


class _PumpCallbackError(Exception):
    """Keep pump failures out of verifier I/O translation; callers unwrap them."""

    def __init__(self, error):
        self.error = error


def _pump_once(pump):
    if pump is None:
        return
    try:
        pump()
    except BaseException as error:
        raise _PumpCallbackError(error) from error


class _DigestReader:
    def __init__(self, raw, pump=None):
        self.raw = raw
        self.pump = pump
        self.digest = hashlib.sha256()
        self.size = 0

    def read(self, size=-1):
        _pump_once(self.pump)
        block = self.raw.read(_CHUNK if size < 0 else min(size, _CHUNK))
        _pump_once(self.pump)
        self.size += len(block)
        if self.size > MAX_COMPRESSED:
            raise MarkerEvidenceError('compressed save exceeds limit')
        self.digest.update(block)
        return block


def _parse(checkpoint, callback, *, characters=None, pump=None, section=None):
    """Scope callbacks while still validating every byte of the XML stream."""
    parser = expat.ParserCreate()
    path = []
    def start(name, attrs):
        path.append(name)
        if len(path) > _MAX_DEPTH:
            raise MarkerEvidenceError('XML nesting exceeds limit')
        if len(path) == 1 and name != 'savegame':
            raise MarkerEvidenceError('unexpected save root')
        callback(path, attrs)
    def end(_name):
        path.pop()
    def reject(*_args):
        raise MarkerEvidenceError('DTD and external entities are unsupported')
    skipped_depth = 0
    if section is None:
        parser.StartElementHandler = start
        parser.EndElementHandler = end
    else:
        sections = section if isinstance(section, tuple) else (section,)

        def scoped_start(name, attrs):
            nonlocal skipped_depth
            if skipped_depth or (len(path) == 1 and name not in sections):
                skipped_depth += 1
                # The root remains on the path through a skipped subtree.
                if skipped_depth >= _MAX_DEPTH:
                    raise MarkerEvidenceError('XML nesting exceeds limit')
                return
            start(name, attrs)

        def scoped_end(name):
            nonlocal skipped_depth
            if skipped_depth:
                skipped_depth -= 1
            else:
                end(name)

        parser.StartElementHandler = scoped_start
        parser.EndElementHandler = scoped_end
    if characters is not None:
        def scoped_characters(value):
            if not skipped_depth:
                characters(path, value)

        parser.CharacterDataHandler = scoped_characters
    parser.StartDoctypeDeclHandler = reject
    parser.ExternalEntityRefHandler = reject
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
    fd = os.open(checkpoint.path, flags)
    with os.fdopen(fd, 'rb') as raw:
        before = os.fstat(raw.fileno())
        if not stat.S_ISREG(before.st_mode):
            raise MarkerEvidenceError('checkpoint is not a regular file')
        reader = _DigestReader(raw, pump)
        total = 0
        with gzip.GzipFile(fileobj=reader, mode='rb') as stream:
            while True:
                block = stream.read(_CHUNK)
                _pump_once(pump)
                if not block:
                    break
                total += len(block)
                if total > MAX_XML:
                    raise MarkerEvidenceError('decompressed save exceeds limit')
                parser.Parse(block, False)
                _pump_once(pump)
                if total - parser.CurrentByteIndex > _MAX_TOKEN:
                    raise MarkerEvidenceError('XML token exceeds limit')
            parser.Parse(b'', True)
            _pump_once(pump)
        after = os.fstat(raw.fileno())
        if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (
                after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns):
            raise MarkerEvidenceError('checkpoint changed while reading')
        if (reader.digest.hexdigest(), reader.size) != (checkpoint.sha256, checkpoint.size):
            raise MarkerEvidenceError('checkpoint differs from verified digest')


class MarkerCue:
    """Collect exactly one typed marker reference from the complete MD section."""

    def __init__(self, script_name, cue_name):
        self.script_name = script_name
        self.cue_name = cue_name
        self.scripts = self.cues = self.variables = 0
        self.markers = self.loaded_flags = 0
        self.active_script = self.active_cue = False
        self.reference = None

    def observe(self, path, attrs):
        # Count all target containers, including malformed or empty ones.
        if path == ['savegame', 'md', 'script']:
            self.active_script = attrs.get('name') == self.script_name
            self.active_cue = False
            if self.active_script:
                self.scripts += 1
        elif path == ['savegame', 'md', 'script', 'cue'] and self.active_script:
            self.active_cue = attrs.get('name') == self.cue_name
            if self.active_cue:
                self.cues += 1
        elif self.active_script and self.active_cue:
            if path == ['savegame', 'md', 'script', 'cue', 'vars']:
                self.variables += 1
            elif path == ['savegame', 'md', 'script', 'cue', 'vars', 'value']:
                self._observe_field(attrs)

    def _observe_field(self, attrs):
        if attrs.get('name') == '$marker':
            self.markers += 1
            if attrs.get('type') != 'string' or not _REF.fullmatch(attrs.get('value', '')):
                raise MarkerEvidenceError('invalid marker reference')
            self.reference = attrs['value']
        elif attrs.get('name') == '$loaded':
            self.loaded_flags += 1
            # X4 9.00 encodes false as an integer without a value attribute.
            if attrs.get('type') != 'integer' or 'value' in attrs:
                raise MarkerEvidenceError('saved load flag is not confirmed false')

    def require_reference(self):
        if (self.scripts, self.cues, self.variables, self.markers, self.loaded_flags) != (1, 1, 1, 1, 1):
            raise MarkerEvidenceError('missing or ambiguous marker cue')
        return self.reference


class MarkerString:
    """Resolve a known reference without retaining the save's string table."""

    def __init__(self, reference, expected):
        self.reference = reference
        self.expected = expected
        self.groups = self.matches = 0
        self.active = self.resolved = False

    def observe(self, path, attrs):
        if path == ['savegame', 'script', 'refs']:
            self.active = attrs.get('type') == 'string'
            if self.active:
                self.groups += 1
        elif (self.active and path == ['savegame', 'script', 'refs', 'ref']
              and attrs.get('id') == self.reference):
            self.matches += 1
            self.resolved = attrs.get('string') == self.expected

    def require_match(self):
        if self.groups != 1 or self.matches != 1 or not self.resolved:
            raise MarkerEvidenceError('missing, ambiguous or mismatched marker string')


def verify_saved_marker(checkpoint, expected, *, script_name, cue_name):
    """Verify one marker in X4 save bytes and raise on uncertainty.

    This recognizes the specific, observed ``script/refs`` and MD cue format;
    unknown or duplicate schema components fail. A successful return is evidence
    about these bytes only and does not confirm that any X4 process loaded them.
    """
    if (not isinstance(checkpoint, Checkpoint) or not isinstance(expected, str)
            or not _HEX.fullmatch(expected) or not isinstance(script_name, str)
            or not _NAME.fullmatch(script_name) or not isinstance(cue_name, str)
            or not _NAME.fullmatch(cue_name)):
        raise MarkerEvidenceError('invalid marker verification request')
    cue = MarkerCue(script_name, cue_name)
    unique_match_by_id = {}
    string_groups = 0
    active_strings = False

    def inspect_save_element(path, attrs):
        nonlocal unique_match_by_id, string_groups, active_strings
        if len(path) < 3:
            return
        if path[1] == 'md':
            cue.observe(path, attrs)
        elif unique_match_by_id is not None and path[1] == 'script':
            if path == ['savegame', 'script', 'refs']:
                active_strings = attrs.get('type') == 'string'
                if active_strings:
                    string_groups += 1
            elif path == ['savegame', 'script', 'refs', 'ref'] and active_strings:
                identifier = attrs.get('id', '')
                if not _REF.fullmatch(identifier):
                    return
                # Store only whether each opaque ID has a single matching value.
                # A duplicate of the referenced ID is ambiguous even if both
                # values match. No string values from the save are retained.
                if identifier in unique_match_by_id:
                    unique_match_by_id[identifier] = False
                elif len(unique_match_by_id) >= _MAX_REFERENCE_IDS:
                    unique_match_by_id = None
                else:
                    unique_match_by_id[identifier] = attrs.get('string') == expected

    try:
        _parse(checkpoint, inspect_save_element)
        reference = cue.require_reference()
        if unique_match_by_id is None:
            # A complete second pass checks the exact reference and save digest.
            marker = MarkerString(reference, expected)
            _parse(checkpoint, marker.observe)
            marker.require_match()
        elif string_groups != 1 or not unique_match_by_id.get(reference, False):
            raise MarkerEvidenceError('missing, ambiguous or mismatched marker string')
    except MarkerEvidenceError:
        raise
    except (OSError, EOFError, expat.ExpatError, zlib.error) as exc:
        raise MarkerEvidenceError('saved marker could not be verified') from exc
    return True
