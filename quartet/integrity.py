"""Read-only debugger preflight; never detaches or changes another controller."""
import ctypes
import os
from pathlib import Path


class ExternalDebugger(RuntimeError):pass


def linux_tracer(status):
    rows=[line.split(':',1)[1].strip() for line in status.splitlines() if line.startswith('TracerPid:')]
    if len(rows)!=1 or not rows[0].isdecimal():raise RuntimeError('Cannot establish game debugger status')
    return int(rows[0])


def require_untraced(process):
    if os.name=='nt':
        from ctypes import wintypes as w
        api=process.reader.api;attached=w.BOOL()
        api.CheckRemoteDebuggerPresent.argtypes=(w.HANDLE,ctypes.POINTER(w.BOOL))
        api.CheckRemoteDebuggerPresent.restype=w.BOOL
        if not api.CheckRemoteDebuggerPresent(process.reader.handle,ctypes.byref(attached)):
            raise RuntimeError('Cannot establish game debugger status')
        traced=bool(attached.value)
    else:
        traced=linux_tracer(Path(f'/proc/{process.pid}/status').read_text())!=0
    if traced:
        raise ExternalDebugger('A debugger is attached to the game. Disable external debugging/Always-MISS in its owning controller before testing normal gameplay. Maple Quartet will not detach it.')
