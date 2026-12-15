"""Local companion for the X4 Multiplayer menu. Only the game opens this UDP socket."""
import asyncio
from contextlib import closing
import hmac
from pathlib import Path
import re
import secrets
import socket
import sqlite3
import threading

from .direct_join_security import (
    confirm_trusted_pin, derive_shared_key, load_trusted_pin, normalize_endpoint, probe_certificate,
)


_IDLE = {'idle', 'invalid_address', 'unreachable', 'wrong_password', 'world_access_failed', 'refused',
         'session_full', 'disconnected', 'session_ended', 'company_unconfirmed'}
_PROGRESS = {'waiting_for_world', 'receiving_save', 'checking_loading_save'}
_SERVER_COMMAND_FIELDS = {'add': 4, 'connect': 3, 'delete': 2}
_SHIP_CODE = re.compile(r'[A-Z]{3}-[0-9]{3}')


class MenuCancelled(Exception):
    """The player cancelled this specific join, or closed the game."""


def endpoint(host, port):
    if not re.fullmatch(r'[1-9][0-9]{0,4}', port):
        raise ValueError('invalid port')
    return normalize_endpoint(host, int(port))


class MultiplayerMenu:
    """Serve the game's menu while the owner thread drives one join at a time."""

    def __init__(self, state_dir, owns_peer):
        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.pins = self.state_dir / 'trusted-hosts.sqlite3'
        self.bookmarks = self.state_dir / 'servers.sqlite3'
        with closing(sqlite3.connect(self.bookmarks)) as db:
            db.execute('CREATE TABLE IF NOT EXISTS servers (host TEXT, port INTEGER, PRIMARY KEY(host, port))')
            self.servers = list(db.execute('SELECT host, port FROM servers ORDER BY host, port'))
        self.owns_peer = owns_peer
        self.nonce = secrets.token_hex(16)
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.socket.bind(('127.0.0.1', 0))
        self.socket.settimeout(0.25)
        self.port = self.socket.getsockname()[1]
        self.changed = threading.Condition()
        self.status = 'idle'
        self.pending = self.pin = self.choice = None
        self.ships = {}
        self.generation = 0
        self.stopped = False
        self.thread = threading.Thread(target=self._serve, name='X4 multiplayer menu', daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        with self.changed:
            self.stopped = True
            self._cancel()
        self.thread.join()
        self.socket.close()

    def _cancel(self):
        self.generation += 1
        self.pending = self.pin = self.choice = None
        self.ships = {}
        self.status = 'idle'
        self.changed.notify_all()

    def _update_bookmarks(self, *, add=None, remove=None):
        """Change only the address list. Certificate history survives removal."""
        with closing(sqlite3.connect(self.bookmarks)) as db, db:
            if remove is not None and remove != add:
                db.execute('DELETE FROM servers WHERE host=? AND port=?', remove)
            if add is not None:
                db.execute('INSERT OR IGNORE INTO servers VALUES (?,?)', add)
            servers = list(db.execute('SELECT host, port FROM servers ORDER BY host, port'))
        self.servers = servers

    def _dispatch(self, command, args):
        if command == 'state' and len(args) == 1 and re.fullmatch(r'[0-9]{1,6}', args[0]):
            return int(args[0])
        if self.status in _IDLE and len(args) == _SERVER_COMMAND_FIELDS.get(command):
            try:
                server = endpoint(*args[:2])
                previous = endpoint(*args[2:]) if command == 'add' and args[2:] != ['', ''] else None
            except ValueError:
                self.status = 'invalid_address'
                return 0
            if command in {'add', 'delete'}:
                if command == 'delete':
                    self._update_bookmarks(remove=server)
                else:
                    self._update_bookmarks(add=server, remove=previous)
                self.status = 'idle'
                return 0
            if not re.fullmatch(r'(?:[0-9a-f]{2}){0,128}', args[2]):
                raise ValueError('invalid password encoding')
            password = bytes.fromhex(args[2]).decode('utf-8')
            self._update_bookmarks(add=server)
            self.generation += 1
            self.pending = (*server, password)
            self.status = 'connecting'
        elif command == 'trust' and args == [self.pin] and self.status in {'confirm_pin', 'changed_pin'}:
            self.status = 'connecting'
        elif command == 'cancel' and not args:
            self._cancel()
        elif command == 'select_ship' and len(args) == 1 and self.status == 'select_ship':
            if not re.fullmatch(r'[1-9][0-9]{0,5}', args[0]) or int(args[0]) not in self.ships:
                raise ValueError('ship not offered')
            self.choice = int(args[0])
            self.status = 'joining'
        self.changed.notify_all()
        return 0

    def _reply(self, prefix, page):
        show_ships = self.status == 'select_ship'
        rows = self.ships.items() if show_ships else self.servers
        pages = [[]]
        size = 0
        # Reserve space for the envelope, a fingerprint and both page numbers.
        for first, second in rows:
            row = f'{first},{second}'
            if size + len(row) + 1 > 600 or len(pages[-1]) >= 6:
                pages.append([])
                size = 0
            pages[-1].append(row)
            size += len(row) + 1
        page = min(page, len(pages) - 1)
        entries = ';'.join(pages[page])
        fingerprint = self.pin if self.status in {'confirm_pin', 'changed_pin'} else ''
        fields = ['state', self.status, fingerprint, '' if show_ships else entries,
                  entries if show_ships else '', str(page), str(len(pages))]
        return (prefix + '|'.join(fields)).encode('ascii')

    def _serve(self):
        peer = None
        last_sequence = 0
        previous_reply = b''
        while not self.stopped:
            try:
                packet, sender = self.socket.recvfrom(769)
            except TimeoutError:
                continue
            if len(packet) > 768 or sender[0] != '127.0.0.1':
                continue
            try:
                tag, nonce, serial, command, *args = packet.decode('ascii').split('|')
                if tag != 'X4MENU1' or not hmac.compare_digest(nonce, self.nonce):
                    continue
                if not re.fullmatch(r'[1-9][0-9]{0,9}', serial):
                    continue
                if peer != sender:
                    if command != 'state' or not self.owns_peer(sender, self.port):
                        continue
                    peer, last_sequence = sender, 0
                sequence = int(serial)
                if sequence < last_sequence:
                    continue
                if sequence > last_sequence:
                    with self.changed:
                        page = self._dispatch(command, args)
                        previous_reply = self._reply(f'X4MENU1|{nonce}|{serial}|', page)
                    last_sequence = sequence
                self.socket.sendto(previous_reply, sender)
            except (UnicodeError, ValueError, OSError, sqlite3.Error):
                continue

    def _tick(self, keepalive):
        self.changed.wait(0.25)
        # A server poll or process check may block. The UI must still be able
        # to cancel the join or acknowledge the next menu command.
        self.changed.release()
        try:
            keepalive()
        finally:
            self.changed.acquire()

    def _wait(self, predicate, generation, keepalive):
        while not predicate():
            if self.stopped or self.generation != generation:
                raise MenuCancelled()
            self._tick(keepalive)
        if self.stopped or self.generation != generation:
            raise MenuCancelled()

    def connection(self, keepalive):
        """Wait for a player and return V2 settings only after the pin is trusted."""
        while True:
            with self.changed:
                while self.pending is None:
                    if self.stopped:
                        raise MenuCancelled()
                    self._tick(keepalive)
                host, port, password = self.pending
                self.pending = None
                generation = self.generation
            try:
                fingerprint = asyncio.run(asyncio.wait_for(probe_certificate(host, port), timeout=8))
                previous = load_trusted_pin(self.pins, host, port)
                with self.changed:
                    if self.generation != generation or self.stopped:
                        raise MenuCancelled()
                    if previous != fingerprint:
                        self.pin = fingerprint
                        self.status = 'confirm_pin' if previous is None else 'changed_pin'
                        self._wait(lambda: self.status == 'connecting', generation, keepalive)
                        confirm_trusted_pin(self.pins, host, port, fingerprint, expected_previous=previous)
                    self.pin = None
                key = derive_shared_key(password or None, fingerprint, open_server=not password)
                self.check_active(generation)
                return generation, dict(server_host=host, server_port=port, server_fingerprint=fingerprint,
                                        shared_key=key, file_token=None, file_slot=None)
            except MenuCancelled:
                if self.stopped:
                    raise
            except (OSError, ValueError, TimeoutError, sqlite3.Error):
                self.finish(generation, 'unreachable')
            finally:
                password = None

    def check_active(self, generation):
        """Stop the owner of a cancelled or superseded join before its next operation."""
        with self.changed:
            if self.stopped or self.generation != generation:
                raise MenuCancelled()

    def progress(self, generation, status):
        """Publish a fixed join phase for the currently owned attempt."""
        if status not in _PROGRESS:
            raise ValueError('invalid menu join progress')
        with self.changed:
            if self.stopped or self.generation != generation:
                raise MenuCancelled()
            self.status = status
            self.changed.notify_all()

    def select_ship(self, generation, ships, keepalive):
        with self.changed:
            if self.generation != generation or self.stopped:
                raise MenuCancelled()
            self.ships = {ship['ship_index']: ship['code'] for ship in ships
                          if _SHIP_CODE.fullmatch(ship['code'])}
            if not self.ships:
                raise ValueError('no selectable company ship')
            self.choice = None
            self.status = 'select_ship'
            self._wait(lambda: self.choice is not None, generation, keepalive)
            self.ships = {}
            return self.choice

    def finish(self, generation, status):
        if status not in _IDLE | {'joined'}:
            raise ValueError('invalid menu outcome')
        with self.changed:
            if self.generation == generation:
                self.status = status
                self.pin = self.choice = None
                self.ships = {}
                self.changed.notify_all()
