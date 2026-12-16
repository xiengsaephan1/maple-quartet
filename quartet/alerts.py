"""Audible and flashing-window LD alerts; never changes system volume/mute."""
import ctypes
import ctypes.util
import math
import os
import struct
import threading


def tone():
    return b''.join(struct.pack('<h',int(7000*math.sin(2*math.pi*(880 if i<6000 else 1100)*i/16000))) for i in range(12000))


def play_tone():
    if os.name=='nt':
        import winsound
        winsound.Beep(880,350);winsound.Beep(1100,350)
        return
    library=ctypes.util.find_library('pulse-simple')
    if not library:
        raise RuntimeError('Alarm audio requires libpulse-simple0')
    api=ctypes.CDLL(library)
    class Spec(ctypes.Structure):
        _fields_=[('format',ctypes.c_int),('rate',ctypes.c_uint32),('channels',ctypes.c_uint8)]
    api.pa_simple_new.argtypes=(ctypes.c_char_p,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_char_p,ctypes.POINTER(Spec),ctypes.c_void_p,ctypes.c_void_p,ctypes.POINTER(ctypes.c_int))
    api.pa_simple_new.restype=ctypes.c_void_p
    api.pa_simple_write.argtypes=(ctypes.c_void_p,ctypes.c_void_p,ctypes.c_size_t,ctypes.POINTER(ctypes.c_int))
    api.pa_simple_drain.argtypes=(ctypes.c_void_p,ctypes.POINTER(ctypes.c_int))
    api.pa_simple_free.argtypes=(ctypes.c_void_p,)
    spec=Spec(3,16000,1);error=ctypes.c_int()
    stream=api.pa_simple_new(None,b'MapleQuartet',1,None,b'Human verification alert',ctypes.byref(spec),None,None,ctypes.byref(error))
    if not stream:
        raise RuntimeError('Alarm audio server unavailable: '+str(error.value))
    try:
        data=tone();buffer=ctypes.create_string_buffer(data)
        if api.pa_simple_write(stream,buffer,len(data),ctypes.byref(error))<0 or api.pa_simple_drain(stream,ctypes.byref(error))<0:
            raise RuntimeError('Alarm audio playback failed: '+str(error.value))
    finally:
        api.pa_simple_free(stream)


def flash_windows(hwnd):
    if os.name!='nt':
        return
    from ctypes import wintypes as w
    class Info(ctypes.Structure):
        _fields_=[('size',w.UINT),('window',w.HWND),('flags',w.DWORD),('count',w.UINT),('timeout',w.DWORD)]
    api=ctypes.WinDLL('user32')
    api.FlashWindowEx.argtypes=(ctypes.POINTER(Info),)
    api.FlashWindowEx(ctypes.byref(Info(ctypes.sizeof(Info),hwnd,3|12,0,0)))


class Alarm:
    def __init__(self,flash=lambda enabled:None,status=lambda value:None):
        self.flash,self.status=flash,status
        self.stop_event=threading.Event();self.thread=None

    def trigger(self,reason,test_seconds=None):
        if self.thread and self.thread.is_alive():
            return
        self.stop_event.clear()
        def run():
            import time
            began=time.monotonic();self.flash(True)
            try:
                while not self.stop_event.is_set():
                    try:
                        play_tone();self.status(dict(alarm=reason,audio='played'))
                    except Exception as error:
                        self.status(dict(alarm=reason,audio='failed',error=str(error)))
                    if test_seconds is not None and time.monotonic()-began>=test_seconds:
                        return
                    self.stop_event.wait(1)
            finally:
                self.flash(False)
        self.thread=threading.Thread(target=run,name='quartet-human-alert',daemon=True)
        self.thread.start()

    def close(self):
        self.stop_event.set()
        if self.thread:self.thread.join(timeout=3)
