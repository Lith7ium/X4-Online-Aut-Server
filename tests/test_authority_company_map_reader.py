"""Provider discovery channel with LuaJIT and a simulated X4 event owner."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from authority.company_map_reader import CompanyMapReader

NONCE = 'a' * 32
EPOCH = 'b' * 32
SECTOR = 'cluster_06_sector001_macro'
SECTOR_ROW = (SECTOR, '-', '-')
STATION = (SECTOR, 'GDX-523', 'station_gen_factory_base_01_macro')


def log(message):
    return f'[=ERROR=] 5.04 [X4LAN] AUTH_COMPANY_MAP {NONCE}|{EPOCH}|{message}\n'.encode()


class CompanyMapReaderTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'engine-output.log'
        self.reader = CompanyMapReader(self.path, epoch=EPOCH, nonce=NONCE)
        clock = patch('authority.company_map_reader.monotonic', return_value=0)
        self.clock = clock.start()
        self.addCleanup(clock.stop)

    def append(self, data):
        with self.path.open('ab') as stream:
            stream.write(data)

    def later(self):
        self.clock.return_value += .25
        return self.reader.poll()

    @unittest.skipUnless(shutil.which('luajit'), 'requires LuaJIT')
    def test_paced_single_reader_from_native_callback_to_provider(self):
        program = r"""
local module = dofile('src/authority/lua/company_map_reader.lua')
local nonce, epoch = string.rep('a',32), string.rep('b',32)
local now, running, requests, messages, receive = 0, false, {}, {}
local sector = 'cluster_06_sector001_macro'
local a, b = sector..',-,-', sector..',GDX-523,station_gen_factory_base_01_macro'
function GetCurRealTime() return now end
function RegisterEvent(event, callback)
    assert(not receive and event == 'X4AuthorityCompanyMapReader.Result')
    receive = callback
end
function AddUITriggeredEvent(screen, action, args)
    assert(screen == 'X4AuthorityCompanyMapReader' and action == 'Read' and args.epoch == epoch)
    assert(running and args.request_id == nonce..'-'..(#requests+1))
    requests[#requests+1] = args
end
function DebugError(message)
    messages[#messages+1] = message
    print('[=ERROR=] 5.04 '..message)
end
local reader = module.new_x4({nonce=nonce,epoch=epoch},function() return running end)
local function tick(t, count)
    now = t
    reader:tick()
    assert(#requests == count)
end
local function respond(id, tail)
    receive(nil, requests[id].request_id..'|'..epoch..'|OK|'..tail)
end
tick(1,0)
assert(not receive)
running = true
tick(2,1)
tick(3,1)
respond(1,'0|8|'..a)
tick(3.25,1)
tick(3.5,2)
assert(requests[2].cursor == 8)
respond(1,'0|0|'..b)
assert(#messages == 1)
respond(2,'8|0|'..a..'|'..b)
assert(#messages == 2)
tick(7,2)
tick(7.5,3)
assert(requests[3].cursor == 0)
running = false
tick(8,3)
respond(3,'0|0|stale,-,-')
tick(20,3)
running = true
tick(21,4)
for i, payload in ipairs({'0|0|first,-,-|bad,XX,-','0|5|next,-,-','0|0|hole,-,-|',
                              '1|0|foreign,-,-','0|0'..string.rep('|too_many,-,-',9)}) do
    respond(i+3,payload)
    tick(21+i*4,i+4)
end
receive(nil, requests[9].request_id..'|'..nonce..'|OK|0|0|wrong_epoch,-,-')
tick(45,10)
tick(50,10)
respond(10,'0|0|late,-,-')
tick(54,11)
respond(11,'0|0|'..a..'|'..b)
assert(#messages == 2)
"""
        result = subprocess.run(['luajit', '-'], input=program.encode(), cwd=ROOT, timeout=5,
                                capture_output=True, check=True)
        self.append(result.stdout)
        self.assertEqual(self.reader.poll(), (SECTOR_ROW, STATION))
        self.assertIsNone(self.reader.error)

    def test_only_complete_current_run_rows_are_published_and_reads_are_throttled(self):
        self.assertEqual(self.reader.poll(), ())
        row = log('1|' + ','.join(SECTOR_ROW))
        self.append(b'unrelated\n' + row.replace(NONCE.encode(), b'f' * 32) + row[:-1])
        self.assertEqual(self.later(), ())
        self.append(b'\r\n')
        self.assertEqual(self.reader.poll(), ())
        before = self.later()
        self.assertEqual(before, (SECTOR_ROW,))
        self.assertIs(self.later(), before)
        self.append(log('2|' + ','.join(STATION)))
        self.assertEqual(self.later(), (SECTOR_ROW, STATION))
        self.assertEqual(before, (SECTOR_ROW,))
        self.assertIsNone(self.reader.error)

    def test_bad_rows_freeze_the_last_complete_batch(self):
        valid = log('1|' + ','.join(SECTOR_ROW))
        next_row = log('2|' + ','.join(STATION))
        for bad in (valid, log('2|' + ','.join(SECTOR_ROW)), log('STOP'), log('3|skip,-,-'),
                    log('2|s,AAA-001,-'), log('2|s,-,macro'), log('2|s,AAA-001,m|hidden'),
                    log('2|' + 'x' * 129 + ',-,-'), log('2|s,AAA-001,' + 'm' * 129),
                    log('2|s,ABC-12,macro'), log('2|s,ABC-123,macro\x00'), b'injected ' + next_row,
                    next_row.replace(EPOCH.encode(), b'c' * 32)):
            with self.subTest(bad=bad):
                self.path.write_bytes(valid)
                self.reader = CompanyMapReader(self.path, epoch=EPOCH, nonce=NONCE)
                before = self.reader.poll()
                self.append(bad)
                self.assertIs(self.later(), before)
                self.assertIsNotNone(self.reader.error)
                self.append(next_row)
                self.assertIs(self.later(), before)

    def test_replacement_truncation_and_symlink_are_terminal(self):
        for action in ('replace', 'truncate', 'symlink'):
            with self.subTest(action=action):
                path = self.path.parent / action
                path.write_bytes(b'engine startup\n')
                self.reader = CompanyMapReader(path, epoch=EPOCH, nonce=NONCE)
                self.reader.poll()
                if action == 'truncate':
                    path.write_bytes(b'')
                else:
                    other = path.rename(path.with_suffix('.old'))
                    if action == 'replace':
                        path.write_bytes(log('1|unexpected,-,-'))
                    else:
                        path.symlink_to(other)
                self.assertEqual(self.later(), ())
                self.assertIsNotNone(self.reader.error)

    def test_bounded_reads_and_capacity(self):
        self.append(b'x\n' * 32768 + log('1|sector,-,-') + log('2|s,ABC-000,m'))
        with patch('authority.company_map_reader._LIMIT', 1):
            self.assertEqual(self.reader.poll(), ())
            self.assertIsNone(self.reader.error)
            self.assertEqual(self.later(), ())
            self.assertIsNotNone(self.reader.error)

    def test_distinct_nonce_for_each_provider_run(self):
        for nonce in (None, '', EPOCH, 'a' * 33, 'P' * 32):
            with self.assertRaises(ValueError):
                CompanyMapReader(self.path, epoch=EPOCH, nonce=nonce)
