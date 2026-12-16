import hashlib
import io
import json
from pathlib import Path
import struct
import tarfile
import tempfile
import unittest
import zipfile
from quartet.memory import Changed, secure_int, secure_long, secure_short, ror
from quartet.update import extract, release_info, stage, active, version
from quartet.inputs import broker_main
from quartet.inputs import X11Input
from unittest.mock import MagicMock,patch


def encode_integer(value,seed=0x18592345):
    mixed=(value&0xffffffff)^seed
    encoded=ror(mixed)
    return struct.pack('<III',seed,encoded,(ror(seed^0xbaadf00d)+encoded)&0xffffffff)


class EncodingTests(unittest.TestCase):
    def test_signed_integer_and_torn_checksum(self):
        for number in (-123,0,43,2000000000):
            raw=encode_integer(number)
            self.assertEqual(secure_int(raw),number)
            damaged=bytearray(raw);damaged[1]^=1
            with self.assertRaises(Changed):
                secure_int(damaged)

    def test_short_and_long_not_confused(self):
        a,b,c,d=17,24,49,70
        check=(ror(a^0xbaadf00d)+c)&0xffffffff
        check=(ror(check^b)+d)&0xffffffff
        self.assertEqual(secure_short(struct.pack('<BBBBI',a,b,c,d,check)),(a^c)|((b^d)<<8))
        seed1,seed2=0x17263548,0x23232323
        value=2**37+18
        c,d=ror((value&0xffffffff)^seed1),ror((value>>32)^seed2)
        check=(ror(seed1^0xbaadf00d)+c)&0xffffffff
        check=(ror(check^seed2)+d)&0xffffffff
        self.assertEqual(secure_long(struct.pack('<IIIII',seed1,seed2,c,d,check)),value)


class Backend:
    def __init__(self,fail=False):
        self.events=[];self.fail=fail

    def focus(self):
        pass

    def ready(self):
        return True

    def key(self,name,down):
        self.events.append((name,down))
        if down and self.fail:
            raise OSError('Event may have reached OS before error')

    def close(self):
        self.events.append(('closed',False))


class InputTests(unittest.TestCase):
    def test_wine_keyboard_receiver_gets_keys_with_modifier_state(self):
        backend=X11Input.__new__(X11Input)
        backend.x=MagicMock();backend.x.XKeysymToKeycode.return_value=38
        backend.display=1;backend.keyboard_window=200;backend.keys_down={'Shift_L'}
        with patch('quartet.owner.background_input.send_key') as send:
            backend.key('a',True)
        send.assert_called_once_with(backend.x,1,200,38,True,1)
        self.assertIn('a',backend.keys_down)

    def test_focus_selects_the_wine_keyboard_child(self):
        backend=X11Input.__new__(X11Input);backend.x=MagicMock()
        backend.display=1;backend.window=100;backend.keyboard_window=200;backend.ready=lambda:True
        backend.focus()
        backend.x.XSetInputFocus.assert_called_once_with(1,200,2,0)

    def test_modifier_precedes_character_on_normal_input_backend(self):
        backend=Backend()
        command=json.dumps(dict(seq=1,op='hold',keys=['a','Shift_L'],seconds=.1))+'\n'
        broker_main(1,backend,io.StringIO(command),io.StringIO())
        self.assertLess(backend.events.index(('Shift_L',True)),backend.events.index(('a',True)))
    def test_parent_eof_releases_keys(self):
        backend=Backend()
        broker_main(1,backend,io.StringIO(json.dumps(dict(seq=1,op='hold',keys=['Left'],seconds=.2))+'\n'),io.StringIO())
        self.assertIn(('Left',True),backend.events)
        self.assertIn(('Left',False),backend.events)

    def test_uncertain_keydown_also_releases(self):
        backend=Backend(fail=True)
        output=io.StringIO()
        broker_main(1,backend,io.StringIO(json.dumps(dict(seq=1,op='hold',keys=['Left'],seconds=.2))+'\n'),output)
        self.assertIn(('Left',False),backend.events)
        self.assertIn('error',output.getvalue())


class UpdateTests(unittest.TestCase):
    def test_versions_and_wrong_repository(self):
        self.assertLess(version('0.2.0-alpha.2'),version('0.2.0'))
        self.assertLess(version('0.2.0'),version('0.3.0-alpha.1'))
        release=dict(tag_name='v0.3.0',assets=[dict(name='MapleQuartet-Linux.tar.gz',browser_download_url='https://evil.example/x'),dict(name='SHA256SUMS.txt',browser_download_url='https://evil.example/y')])
        with self.assertRaises(ValueError):
            release_info('0.2.0',lambda *args:json.dumps([release]).encode(),'Linux')

    def test_archive_traversal_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            with zipfile.ZipFile(root/'evil.zip','w') as package:
                package.writestr('MapleQuartet/../../progress.sqlite','evil')
            with self.assertRaises(ValueError):
                extract(root/'evil.zip',root/'out','Windows')
            self.assertFalse((root/'progress.sqlite').exists())

    def test_symlink_escape_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            with tarfile.open(root/'evil.tar.gz','w:gz') as package:
                member=tarfile.TarInfo('maple-quartet/escape')
                member.type=tarfile.SYMTYPE;member.linkname='../../private'
                package.addfile(member)
            with self.assertRaises(ValueError):
                extract(root/'evil.tar.gz',root/'out','Linux')

    def test_upgrade_keeps_settings_and_progress_and_activates_after_probe(self):
        payload=io.BytesIO()
        with zipfile.ZipFile(payload,'w') as package:
            package.writestr('MapleQuartet/MapleQuartet.exe',b'runtime fixture')
        data=payload.getvalue();digest=hashlib.sha256(data).hexdigest()
        release=dict(tag='v0.3.0',asset='asset',checksums='checksums',name='MapleQuartet-Runtime-Windows.zip')
        def download(url,limit):
            return (digest+'  '+release['name']+'\n').encode() if url=='checksums' else data
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            (root/'settings.json').write_text('{"path":"assassin"}')
            (root/'progress.sqlite').write_bytes(b'private progression')
            executable=stage(root,release,download,'Windows',lambda path:path.read_bytes()==b'runtime fixture')
            self.assertEqual(active(root,'0.2.0'),executable.resolve())
            self.assertEqual((root/'settings.json').read_text(),'{"path":"assassin"}')
            self.assertEqual((root/'progress.sqlite').read_bytes(),b'private progression')
            # Crash after the complete version directory was renamed but before
            # its active manifest was committed: retry must activate that exact
            # payload without deleting or overwriting personal state.
            (root/'application/active.json').unlink()
            resumed=stage(root,release,download,'Windows',lambda path:path.read_bytes()==b'runtime fixture')
            self.assertEqual(resumed,executable)
            self.assertEqual(active(root,'0.2.0'),executable.resolve())
            # An additional altered dependency is not an identical payload.
            (executable.parent/'unexpected.dll').write_bytes(b'altered')
            (root/'application/active.json').unlink()
            with self.assertRaises(ValueError):stage(root,release,download,'Windows',lambda path:True)
            self.assertFalse((root/'application/active.json').exists())

    def test_corrupt_payload_and_failed_probe_do_not_activate(self):
        release=dict(tag='v0.3.0',asset='asset',checksums='checksums',name='MapleQuartet-Runtime-Windows.zip')
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            def download(url,limit):
                return ('0'*64+'  '+release['name']).encode() if url=='checksums' else b'corrupt'
            with self.assertRaises(ValueError):
                stage(root,release,download,'Windows',lambda path:True)
            self.assertFalse((root/'application/active.json').exists())


if __name__=='__main__':
    unittest.main()
