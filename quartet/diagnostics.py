"""Read-only process discovery and executable fingerprint. No offsets are trusted."""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import platform
import struct

REQUIRED = ("identity", "level", "exp", "job", "hp_mp", "ap_sp", "equipment", "inventory", "mesos", "map_channel", "menus", "ld")
# Deliberately empty: old controller support does not establish Quartet support.
VALIDATED_BUILDS = {}


def pe_fingerprint(path):
    with open(path,"rb") as f:
        dos=f.read(64)
        if dos[:2]!=b"MZ":
            raise ValueError("Not a PE image")
        offset=struct.unpack_from("<I",dos,60)[0]
        f.seek(offset)
        header=f.read(84)
        if len(header)!=84 or header[:4]!=b"PE\0\0":
            raise ValueError("Invalid PE header")
        result={"machine":struct.unpack_from("<H",header,4)[0], "timestamp":struct.unpack_from("<I",header,8)[0], "image_size":struct.unpack_from("<I",header,80)[0]}
        f.seek(0)
        sha=hashlib.sha256()
        for block in iter(lambda:f.read(1024*1024),b""):
            sha.update(block)
        result["sha256"]=sha.hexdigest()
        return result


class LinuxReader:
    def __init__(self,pid):
        self.fd=os.open(f"/proc/{int(pid)}/mem",os.O_RDONLY)

    def read(self,address,size):
        if type(address) is not int or type(size) is not int or not 0<size<=1024*1024 or not 65536<=address<=0x7fffffffffff-size:
            raise ValueError("Invalid bounded read")
        result=os.pread(self.fd,size,address)
        if len(result)!=size:
            raise OSError("Short process read")
        return result

    def close(self):
        os.close(self.fd)


class WindowsReader:
    def __init__(self,pid):
        from ctypes import wintypes
        self.api=ctypes.WinDLL("kernel32",use_last_error=True)
        self.api.OpenProcess.argtypes=(wintypes.DWORD,wintypes.BOOL,wintypes.DWORD)
        self.api.OpenProcess.restype=wintypes.HANDLE
        self.api.ReadProcessMemory.argtypes=(wintypes.HANDLE,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_size_t,ctypes.POINTER(ctypes.c_size_t))
        self.api.ReadProcessMemory.restype=wintypes.BOOL
        self.api.CloseHandle.argtypes=(wintypes.HANDLE,)
        self.handle=self.api.OpenProcess(0x410,False,int(pid)) # VM_READ + QUERY_INFORMATION; no write rights
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())

    def read(self,address,size):
        if type(address) is not int or type(size) is not int or not 0<size<=1024*1024 or not 65536<=address<=0x7fffffffffff-size:
            raise ValueError("Invalid bounded read")
        buffer=ctypes.create_string_buffer(size)
        count=ctypes.c_size_t()
        if not self.api.ReadProcessMemory(self.handle,ctypes.c_void_p(address),buffer,size,ctypes.byref(count)) or count.value!=size:
            raise OSError("Process read unavailable")
        return buffer.raw

    def close(self):
        self.api.CloseHandle(self.handle)


def linux_game_images():
    images=[]
    for directory in Path("/proc").iterdir():
        if not directory.name.isdecimal():
            continue
        try:
            # Never expose command-line arguments (launcher tokens can be secrets).
            maps=(directory/"maps").read_text()
            paths={line.split(None,5)[5] for line in maps.splitlines() if len(line.split(None,5))==6 and line.split(None,5)[5].casefold().endswith("/maplestory.exe")}
            for path in paths:
                images.append((int(directory.name),path))
        except (OSError,ValueError):
            continue
    return images


def report(image=None):
    result={"platform":platform.system(),"kernel":platform.release(),"live_enabled":False,
            "status":"unsupported: no validated complete observation adapter", "missing_observations":list(REQUIRED)}
    if image:
        result["image"]=pe_fingerprint(image)
    elif os.name!="nt":
        result["game_images"]=[pe_fingerprint(path) for _,path in linux_game_images()]
    try:
        from .world import World
        world=World()
        result['catalog']=dict(maps=len(world.maps),life_records=sum(len(m['spawns']) for m in world.maps.values()),source_hashes=len(world.sources),live_transit_verified=False)
    except (OSError,ValueError,KeyError) as error:
        result['catalog']=dict(status='unavailable',reason=type(error).__name__)
    return result


if __name__=="__main__":
    print(json.dumps(report(),indent=2))
