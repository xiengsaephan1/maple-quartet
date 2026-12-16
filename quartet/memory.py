"""Read-only process access and checked client value encodings.

No debugger, process suspension, injection or write handle is used. Decoders
reject torn/checksum-invalid values instead of falling back to estimates.
"""
import ctypes
import hashlib
import math
import os
from pathlib import Path
import struct
import time
from .diagnostics import LinuxReader, WindowsReader, linux_game_images, pe_fingerprint


class Changed(ValueError):
    pass


def ror(v):
    return ((v >> 5) | (v << 27)) & 0xffffffff


def rol(v):
    return ((v << 5) | (v >> 27)) & 0xffffffff


def secure_int(raw):
    seed, value, check = struct.unpack('<III', raw)
    if (ror(seed ^ 0xbaadf00d) + value) & 0xffffffff != check:
        raise Changed('Integer checksum mismatch')
    value = rol(value) ^ seed
    return value - 2**32 if value & 2**31 else value


def secure_long(raw):
    a,b,c,d,check = struct.unpack('<IIIII', raw)
    calculated = (ror(a ^ 0xbaadf00d) + c) & 0xffffffff
    calculated = (ror(calculated ^ b) + d) & 0xffffffff
    if calculated != check:
        raise Changed('Long checksum mismatch')
    return (rol(c) ^ a) | ((rol(d) ^ b) << 32)


def secure_short(raw):
    a,b,c,d,check = struct.unpack('<BBBBI', raw)
    calculated = (ror(a ^ 0xbaadf00d) + c) & 0xffffffff
    calculated = (ror(calculated ^ b) + d) & 0xffffffff
    if calculated != check:
        raise Changed('Short checksum mismatch')
    return (a ^ c) | ((b ^ d) << 8)


class Values:
    def __init__(self, reader):
        self.reader=reader

    def read(self, address, size):
        return self.reader.read(address,size)

    def qword(self,address):
        return struct.unpack('<Q',self.read(address,8))[0]

    def u32(self,address):
        return struct.unpack('<I',self.read(address,4))[0]

    def checked(self,address,decoder,size):
        raw=self.read(address,size)
        value=decoder(raw)
        if raw!=self.read(address,size):
            raise Changed('Encoded value changed during read')
        return value

    def integer(self,address):
        return self.checked(address,secure_int,12)

    def short(self,address):
        return self.checked(address,secure_short,8)

    def long(self,address):
        return self.checked(address,secure_long,20)

    def wrapper(self,address,size):
        if size not in (4,8):
            raise ValueError('Unsupported wrapper size')
        raw=self.read(address,24)
        pointer=struct.unpack_from('<Q',raw,8)[0]
        block=self.read(pointer,16 if size==8 else 12)
        key=block[size]
        check=0x9a65
        decoded=bytearray()
        for byte in block[:size]:
            key=key or 42
            decoded.append(byte ^ key)
            key=(byte+key+42)&255
            check=(((check>>13)+key)|(check<<3))&65535
        if (struct.unpack_from('<H',block,12 if size==8 else 8)[0]!=check or
                raw[4]!=block[size+1] or raw[16]!=block[size+2]):
            raise Changed('Wrapper checksum or metadata mismatch')
        value=struct.unpack('<d' if size==8 else '<i',decoded)[0]
        if not math.isfinite(value) or raw!=self.read(address,24) or block!=self.read(pointer,len(block)):
            raise Changed('Wrapper changed or is nonfinite')
        return value


def windows_images():
    """Toolhelp snapshots discover native Windows clients without command lines."""
    from ctypes import wintypes as w
    class ProcessEntry(ctypes.Structure):
        _fields_=[('size',w.DWORD),('usage',w.DWORD),('pid',w.DWORD),('heap',ctypes.c_size_t),('module',w.DWORD),('threads',w.DWORD),('parent',w.DWORD),('priority',w.LONG),('flags',w.DWORD),('exe',w.WCHAR*260)]
    class ModuleEntry(ctypes.Structure):
        _fields_=[('size',w.DWORD),('id',w.DWORD),('pid',w.DWORD),('global_usage',w.DWORD),('process_usage',w.DWORD),('base',ctypes.c_void_p),('image_size',w.DWORD),('module',w.HMODULE),('name',w.WCHAR*256),('path',w.WCHAR*260)]
    api=ctypes.WinDLL('kernel32',use_last_error=True)
    api.CreateToolhelp32Snapshot.argtypes=(w.DWORD,w.DWORD)
    api.CreateToolhelp32Snapshot.restype=w.HANDLE
    api.CloseHandle.argtypes=(w.HANDLE,)
    for name,entry in [('Process32FirstW',ProcessEntry),('Process32NextW',ProcessEntry),('Module32FirstW',ModuleEntry),('Module32NextW',ModuleEntry)]:
        getattr(api,name).argtypes=(w.HANDLE,ctypes.POINTER(entry))
        getattr(api,name).restype=w.BOOL
    invalid=ctypes.c_void_p(-1).value
    handle=api.CreateToolhelp32Snapshot(2,0)
    if handle==invalid:
        raise ctypes.WinError(ctypes.get_last_error())
    pids=[]
    try:
        entry=ProcessEntry();entry.size=ctypes.sizeof(entry)
        okay=api.Process32FirstW(handle,ctypes.byref(entry))
        while okay:
            if entry.exe.casefold()=='maplestory.exe':
                pids.append(entry.pid)
            okay=api.Process32NextW(handle,ctypes.byref(entry))
    finally:
        api.CloseHandle(handle)
    result=[]
    for pid in pids:
        handle=api.CreateToolhelp32Snapshot(0x18,pid)
        if handle==invalid:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            entry=ModuleEntry();entry.size=ctypes.sizeof(entry)
            okay=api.Module32FirstW(handle,ctypes.byref(entry))
            while okay:
                if entry.name.casefold()=='maplestory.exe':
                    result.append((pid,entry.path,entry.base))
                okay=api.Module32NextW(handle,ctypes.byref(entry))
        finally:
            api.CloseHandle(handle)
    return result


class Process(Values):
    def __init__(self, pid=None):
        images=windows_images() if os.name=='nt' else linux_game_images()
        images=[v for v in images if pid is None or v[0]==pid]
        if len(images)!=1:
            raise Changed('Select exactly one running MapleStory client')
        self.pid,self.path=images[0][:2]
        self.fingerprint=pe_fingerprint(self.path)
        reader=WindowsReader(self.pid) if os.name=='nt' else LinuxReader(self.pid)
        super().__init__(reader)
        try:
            if os.name=='nt':
                self.base=images[0][2]
                self.started=None # Handle refers to this process instance, not a reused PID.
            else:
                self.started=self.start_token()
                rows=[line.split(None,5) for line in Path(f'/proc/{self.pid}/maps').read_text().splitlines()]
                candidates=[]
                for row in rows:
                    if len(row)!=6 or row[5]!=self.path or int(row[2],16)!=0:
                        continue
                    base=int(row[0].split('-')[0],16)
                    header=self.read(base+self.u32(base+60),84)
                    entry=base+struct.unpack_from('<I',header,40)[0]
                    if any(int(r[0].split('-')[0],16)<=entry<int(r[0].split('-')[1],16) and 'x' in r[1] for r in rows):
                        candidates.append(base)
                if len(candidates)!=1:
                    raise Changed('Ambiguous executable mapping')
                self.base=candidates[0]
            header=self.read(self.base+self.u32(self.base+60),84)
            if (header[:4]!=b'PE\0\0' or struct.unpack_from('<H',header,4)[0]!=self.fingerprint['machine'] or
                    struct.unpack_from('<I',header,8)[0]!=self.fingerprint['timestamp'] or
                    struct.unpack_from('<I',header,80)[0]!=self.fingerprint['image_size']):
                raise Changed('Runtime/file image mismatch')
        except BaseException:
            reader.close()
            raise

    def start_token(self):
        return Path(f'/proc/{self.pid}/stat').read_text().rsplit(')',1)[1].split()[19]

    def guard(self):
        if os.name!='nt' and self.start_token()!=self.started:
            raise Changed('Client process restarted')
        if self.read(self.base,2)!=b'MZ':
            raise Changed('Client image unavailable')

    def verify_code(self,rva,expected):
        if self.read(self.base+rva,len(expected))!=expected:
            raise Changed('Accessor fingerprint mismatch')

    def close(self):
        self.reader.close()

    def regions(self):
        if os.name!='nt':
            rows=Path(f'/proc/{self.pid}/maps').read_text().splitlines()
            return [(int(row.split()[0].split('-')[0],16),int(row.split()[0].split('-')[1],16)) for row in rows if row.split()[1].startswith('rw')]
        from ctypes import wintypes as w
        class Info(ctypes.Structure):
            _fields_=[('base',ctypes.c_void_p),('allocation',ctypes.c_void_p),('allocation_protect',w.DWORD),('partition',w.WORD),('size',ctypes.c_size_t),('state',w.DWORD),('protect',w.DWORD),('type',w.DWORD)]
        api=self.reader.api
        api.VirtualQueryEx.argtypes=(w.HANDLE,ctypes.c_void_p,ctypes.POINTER(Info),ctypes.c_size_t)
        api.VirtualQueryEx.restype=ctypes.c_size_t
        address=65536;result=[]
        for _ in range(1000000):
            info=Info()
            if not api.VirtualQueryEx(self.reader.handle,ctypes.c_void_p(address),ctypes.byref(info),ctypes.sizeof(info)):
                break
            end=info.base+info.size
            if end<=address:
                raise Changed('Invalid process memory region')
            if info.state==0x1000 and info.protect&0xff in (4,8,0x40,0x80) and not info.protect&0x100:
                result.append((info.base,end))
            address=end
        return result


class ScanPending(Changed):
    pass


class Scanner:
    def __init__(self,process,needle,validate,maximum_bytes=4*1024**3):
        self.process,self.needle,self.validate=process,needle,validate
        self.maximum_bytes=maximum_bytes
        self.todo=None;self.scanned=0;self.matches={}

    def step(self,seconds=.2,check=lambda:None):
        if self.todo is None:
            self.todo=[(a,min(512*1024,b-a)) for lo,hi in self.process.regions() for a in range(lo,hi,512*1024) for b in [hi]]
            self.todo.reverse();self.scanned=0;self.matches={}
        until=time.monotonic()+seconds
        while self.todo:
            check();self.process.guard()
            if time.monotonic()>until:
                raise ScanPending('Memory scan is still progressing')
            address,size=self.todo.pop();self.scanned+=size
            if self.scanned>self.maximum_bytes:
                self.todo=None
                raise Changed('Memory scan exceeded bounded size; no result accepted')
            try:
                raw=self.process.read(address,size)
            except OSError:
                continue
            at=raw.find(self.needle)
            while at>=0:
                obj=address+at
                if obj%8==0:
                    try:self.matches[obj]=self.validate(obj)
                    except (OSError,ValueError,struct.error):pass
                at=raw.find(self.needle,at+1)
        matches=self.matches;self.todo=None
        return matches
