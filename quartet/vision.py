"""Read-only LD monitoring. It detects a need for human handling, never solves it."""
import ctypes
from dataclasses import dataclass
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time
from .inputs import WindowsInput,X11Input


@dataclass
class Frame:
    width: int
    height: int
    rgb: bytes

    def ppm(self,mask_chat=True):
        pixels=bytearray(self.rgb)
        if mask_chat:
            # Ordinary Party/notice text must not impersonate an LD prompt.
            for y in range(int(self.height*.72),self.height):
                start=y*self.width*3
                pixels[start:start+(self.width//2)*3]=b'\0'*((self.width//2)*3)
        return f'P6\n{self.width} {self.height}\n255\n'.encode()+pixels

    def varied(self):
        return len({self.rgb[i:i+3] for i in range(0,len(self.rgb)-2,max(3,(len(self.rgb)//3072)//3*3))})>=20


def bgr_frame(raw,width,height,stride,bits):
    step=bits//8
    if step not in (3,4) or stride<width*step or len(raw)!=stride*height:
        raise RuntimeError('Unsupported capture pixel layout')
    packed=b''.join(raw[y*stride:y*stride+width*step] for y in range(height))
    rgb=bytearray(width*height*3)
    rgb[0::3]=packed[2::step];rgb[1::3]=packed[1::step];rgb[2::3]=packed[0::step]
    return Frame(width,height,bytes(rgb))


def classify(text):
    words=set(re.findall(r'[a-z]+',text.casefold()))
    if 'violetta' in words:
        return 'Violetta verification prompt'
    if {'lie','detector'}<=words:
        return 'Lie Detector prompt'
    if {'verification','complete'}<=words or {'security','verification'}<=words:
        return 'Verification prompt'
    if {'not','robot'}<=words and words & {'prove','verify','confirm'}:
        return 'Human verification prompt'
    return None


def ocr_runtime():
    candidates=[shutil.which('tesseract')]
    if os.name=='nt':
        candidates.extend([str(Path(os.environ.get('PROGRAMFILES','C:/Program Files'))/'Tesseract-OCR/tesseract.exe')])
        candidates.append(str(Path(os.environ.get('LOCALAPPDATA',Path.home()/'AppData/Local'))/'Programs/MapleQuartetOCR/tesseract.exe'))
    else:
        candidates.extend([str(Path.home()/'.local/share/maple-ocr/root/usr/bin/tesseract')])
    executable=next((c for c in candidates if c and Path(c).is_file()),None)
    if executable is None:
        raise RuntimeError('LD monitoring requires the installed Tesseract OCR runtime')
    env=dict(os.environ,OMP_THREAD_LIMIT='1',OMP_NUM_THREADS='1')
    # PyInstaller prepends its own OpenSSL and other libraries. External OCR
    # must use its system/runtime libraries rather than those Python copies.
    if getattr(__import__('sys'),'frozen',False):
        original=env.get('LD_LIBRARY_PATH_ORIG')
        if original:env['LD_LIBRARY_PATH']=original
        else:env.pop('LD_LIBRARY_PATH',None)
    root=Path(executable).parent.parent
    library=root/'lib/x86_64-linux-gnu/libtesseract.so.5'
    data=root/'share/tesseract-ocr/5/tessdata'
    if library.exists() and data.exists():
        env['LD_LIBRARY_PATH']=str(library.parent)+(':'+env['LD_LIBRARY_PATH'] if env.get('LD_LIBRARY_PATH') else '')
        env['TESSDATA_PREFIX']=str(data)
    return executable,env


class Screen:
    def __init__(self,pid):
        self.window=WindowsInput(pid) if os.name=='nt' else X11Input(pid)

    def capture(self):
        width,height=self.window.viewport()
        if not 400<=width<=4096 or not 300<=height<=2160:
            raise RuntimeError('Unsupported game capture dimensions')
        if os.name=='nt':
            from ctypes import wintypes as w
            class Header(ctypes.Structure):
                _fields_=[('size',w.DWORD),('width',w.LONG),('height',w.LONG),('planes',w.WORD),('bits',w.WORD),('compression',w.DWORD),('image_size',w.DWORD),('xppm',w.LONG),('yppm',w.LONG),('colors',w.DWORD),('important',w.DWORD)]
            user=self.window.user;gdi=ctypes.WinDLL('gdi32',use_last_error=True)
            user.GetDC.argtypes=(w.HWND,);user.GetDC.restype=w.HDC
            user.ReleaseDC.argtypes=(w.HWND,w.HDC)
            gdi.CreateCompatibleDC.argtypes=(w.HDC,);gdi.CreateCompatibleDC.restype=w.HDC
            gdi.CreateCompatibleBitmap.argtypes=(w.HDC,ctypes.c_int,ctypes.c_int);gdi.CreateCompatibleBitmap.restype=w.HBITMAP
            gdi.SelectObject.argtypes=(w.HDC,w.HGDIOBJ);gdi.SelectObject.restype=w.HGDIOBJ
            gdi.BitBlt.argtypes=(w.HDC,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_int,w.HDC,ctypes.c_int,ctypes.c_int,w.DWORD)
            gdi.GetDIBits.argtypes=(w.HDC,w.HBITMAP,w.UINT,w.UINT,ctypes.c_void_p,ctypes.POINTER(Header),w.UINT)
            gdi.DeleteObject.argtypes=(w.HGDIOBJ,);gdi.DeleteDC.argtypes=(w.HDC,)
            original=user.GetDC(self.window.window);memory=gdi.CreateCompatibleDC(original);bitmap=gdi.CreateCompatibleBitmap(original,width,height)
            previous=gdi.SelectObject(memory,bitmap)
            try:
                if not gdi.BitBlt(memory,0,0,width,height,original,0,0,0x00cc0020|0x40000000):
                    raise RuntimeError('Game capture failed')
                header=Header();header.size=ctypes.sizeof(header);header.width=width;header.height=-height;header.planes=1;header.bits=32
                raw=ctypes.create_string_buffer(width*height*4)
                if gdi.GetDIBits(memory,bitmap,0,height,raw,ctypes.byref(header),0)!=height:
                    raise RuntimeError('Game capture readback failed')
                return bgr_frame(raw.raw,width,height,width*4,32)
            finally:
                gdi.SelectObject(memory,previous);gdi.DeleteObject(bitmap);gdi.DeleteDC(memory);user.ReleaseDC(self.window.window,original)
        else:
            class XImage(ctypes.Structure):
                _fields_=[('width',ctypes.c_int),('height',ctypes.c_int),('xoffset',ctypes.c_int),('format',ctypes.c_int),('data',ctypes.c_void_p),('byte_order',ctypes.c_int),('bitmap_unit',ctypes.c_int),('bitmap_bit_order',ctypes.c_int),('bitmap_pad',ctypes.c_int),('depth',ctypes.c_int),('bytes_per_line',ctypes.c_int),('bits_per_pixel',ctypes.c_int),('red_mask',ctypes.c_ulong),('green_mask',ctypes.c_ulong),('blue_mask',ctypes.c_ulong)]
            x=self.window.x
            x.XGetImage.argtypes=(ctypes.c_void_p,ctypes.c_ulong,ctypes.c_int,ctypes.c_int,ctypes.c_uint,ctypes.c_uint,ctypes.c_ulong,ctypes.c_int)
            x.XGetImage.restype=ctypes.POINTER(XImage)
            x.XDestroyImage.argtypes=(ctypes.POINTER(XImage),)
            image=x.XGetImage(self.window.display,self.window.window,0,0,width,height,ctypes.c_ulong(-1).value,2)
            if not image:
                raise RuntimeError('Game capture unavailable')
            try:
                info=image.contents
                if (info.red_mask,info.green_mask,info.blue_mask)!=(0xff0000,0xff00,0xff) or info.byte_order!=0:
                    raise RuntimeError('Unsupported capture color masks')
                raw=ctypes.string_at(info.data,info.bytes_per_line*info.height)
                return bgr_frame(raw,info.width,info.height,info.bytes_per_line,info.bits_per_pixel)
            finally:
                x.XDestroyImage(image)

    def close(self):
        self.window.close()


class Monitor:
    def __init__(self,pid,on_alert,on_unavailable=lambda message:None):
        self.pid,self.on_alert,self.on_unavailable=pid,on_alert,on_unavailable
        self.stop_event=threading.Event();self.lock=threading.Lock()
        self.observed=0;self.reason=None;self.error=None;self.latched=False;self.clear_samples=0
        self.thread=None

    def start(self):
        if self.thread and self.thread.is_alive():
            raise RuntimeError('LD monitor is already running')
        self.thread=threading.Thread(target=self.run,name='quartet-ld-monitor',daemon=True)
        self.thread.start()
        return self

    def run(self):
        screen=None
        try:
            executable,env=ocr_runtime();screen=Screen(self.pid)
            failures=0
            while not self.stop_event.is_set():
                try:
                    image=screen.capture()
                    # Unknown/blank captures cannot certify the absence of a prompt.
                    if not image.varied():
                        raise RuntimeError('Game capture is blank or obscured')
                    flags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0
                    result=subprocess.run([executable,'stdin','stdout','--psm','11','-l','eng'],input=image.ppm(),capture_output=True,timeout=3,env=env,creationflags=flags)
                    if result.returncode:
                        raise RuntimeError('LD OCR pass failed')
                    reason=classify(result.stdout.decode('utf-8',errors='replace'))
                    with self.lock:
                        self.reason,self.error,self.observed=reason,None,time.monotonic()
                        self.clear_samples=0 if reason else self.clear_samples+1
                        alert=bool(reason and not self.latched)
                        if reason:self.latched=True
                    failures=0
                    if alert:self.on_alert(reason)
                except Exception as error:
                    failures+=1
                    with self.lock:
                        self.error=str(error)
                    # Input owner must release immediately on an unhealthy
                    # monitor, while this thread continues recovery attempts.
                    self.on_unavailable(str(error))
                self.stop_event.wait(.25 if failures else .5)
        except Exception as error:
            with self.lock:self.error=str(error)
            self.on_unavailable(str(error))
        finally:
            if screen:screen.close()

    def guard(self):
        with self.lock:
            if self.latched:
                raise InterruptedError('LD requires human handling')
            if self.error or time.monotonic()-self.observed>3.5:
                from .safety import ObservationUnavailable
                raise ObservationUnavailable('LD monitoring is not current: '+str(self.error or 'waiting for first observation'))

    def manual_clearance(self):
        with self.lock:
            if self.reason or self.error or self.clear_samples<3 or time.monotonic()-self.observed>3.5:
                raise RuntimeError('A cleared prompt has not been verified')
            self.latched=False

    def close(self):
        self.stop_event.set()
        if self.thread:self.thread.join(timeout=5)
