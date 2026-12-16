"""One normal-input broker per client, with short leases and EOF key release.

The broker owns every key and mouse event. Observation/coordination services
cannot send inputs. It refuses a changed foreground window. No game-memory
writes or process-internal calls are used.
"""
import ctypes
import ctypes.util
import json
import os
import queue
import subprocess
import sys
import threading
import time

KEYS={'Left':0x25,'Up':0x26,'Right':0x27,'Down':0x28,'Return':0x0d,'Escape':0x1b,'space':0x20,
      'Control_L':0x11,'Shift_L':0x10,'Alt_L':0x12,'Insert':0x2d,'Delete':0x2e,'Home':0x24,'End':0x23,
      'Prior':0x21,'Next':0x22,'Tab':0x09,'BackSpace':0x08}
KEYS.update({chr(c).lower():c for c in range(65,91)})
KEYS.update({str(i):48+i for i in range(10)})
KEYS.update({'F'+str(i):111+i for i in range(1,13)})
KEYS.update({'slash':0xbf,'minus':0xbd,'equal':0xbb,'period':0xbe,'comma':0xbc})


def text_keys(character):
    """US-layout protocol text; unsupported layouts fail text readback."""
    if 'a'<=character<='z' or '0'<=character<='9':return [character]
    if 'A'<=character<='Z':return ['Shift_L',character.lower()]
    if character in {' ':'space','/':'slash','-':'minus','=':'equal','.':'period',',':'comma'}:
        return [{' ':'space','/':'slash','-':'minus','=':'equal','.':'period',',':'comma'}[character]]
    if character in {'!':'1','_':'minus','+':'equal'}:
        return ['Shift_L',{'!':'1','_':'minus','+':'equal'}[character]]
    raise ValueError('Unsupported protocol text character')


class WindowsInput:
    def __init__(self,pid):
        from ctypes import wintypes as w
        self.user=ctypes.WinDLL('user32',use_last_error=True)
        self.pid=pid
        callback=ctypes.WINFUNCTYPE(w.BOOL,w.HWND,w.LPARAM)
        self.user.EnumWindows.argtypes=(callback,w.LPARAM)
        self.user.GetWindowThreadProcessId.argtypes=(w.HWND,ctypes.POINTER(w.DWORD))
        self.user.IsWindowVisible.argtypes=(w.HWND,)
        self.user.GetForegroundWindow.restype=w.HWND
        self.user.SetForegroundWindow.argtypes=(w.HWND,)
        found=[]
        @callback
        def visit(hwnd,unused):
            owner=w.DWORD();self.user.GetWindowThreadProcessId(hwnd,ctypes.byref(owner))
            if owner.value==pid and self.user.IsWindowVisible(hwnd):
                found.append(hwnd)
            return True
        self.user.EnumWindows(visit,0)
        if len(found)!=1:
            raise RuntimeError('Expected one visible game window for this process')
        self.window=found[0]
        self.user.GetAncestor.argtypes=(w.HWND,w.UINT);self.user.GetAncestor.restype=w.HWND
        class Keyboard(ctypes.Structure):
            _fields_=[('vk',w.WORD),('scan',w.WORD),('flags',w.DWORD),('time',w.DWORD),('extra',ctypes.c_size_t)]
        class Mouse(ctypes.Structure):
            _fields_=[('dx',w.LONG),('dy',w.LONG),('data',w.DWORD),('flags',w.DWORD),('time',w.DWORD),('extra',ctypes.c_size_t)]
        class Hardware(ctypes.Structure):
            _fields_=[('message',w.DWORD),('low',w.WORD),('high',w.WORD)]
        class Payload(ctypes.Union):
            _fields_=[('keyboard',Keyboard),('mouse',Mouse),('hardware',Hardware)]
        class Input(ctypes.Structure):
            _fields_=[('type',w.DWORD),('payload',Payload)]
        self.Keyboard,self.Mouse,self.Input=Keyboard,Mouse,Input
        self.user.SendInput.argtypes=(w.UINT,ctypes.POINTER(Input),ctypes.c_int)
        self.user.SendInput.restype=w.UINT
        self.user.ClientToScreen.argtypes=(w.HWND,ctypes.POINTER(w.POINT))
        self.user.SetCursorPos.argtypes=(ctypes.c_int,ctypes.c_int)
        self.user.MapVirtualKeyW.argtypes=(w.UINT,w.UINT)

    def focus(self):
        self.user.SetForegroundWindow(self.window)
        if not self.ready():
            raise RuntimeError('Game did not acquire foreground focus')

    def ready(self):
        from ctypes import wintypes as w
        self.user.IsWindow.argtypes=(w.HWND,)
        owner=w.DWORD()
        if not self.user.IsWindow(self.window) or not self.user.IsWindowVisible(self.window):
            return False
        self.user.GetWindowThreadProcessId(self.window,ctypes.byref(owner))
        return owner.value==self.pid and self.user.GetAncestor(self.user.GetForegroundWindow(),2)==self.user.GetAncestor(self.window,2)

    def send(self,event):
        if self.user.SendInput(1,ctypes.byref(event),ctypes.sizeof(event))!=1:
            raise RuntimeError('Normal input was rejected')

    def key(self,name,down):
        if name not in KEYS:
            raise ValueError('Unsupported keyboard binding')
        scan=self.user.MapVirtualKeyW(KEYS[name],0)
        flags=8|(0 if down else 2)|(1 if name in ('Left','Right','Up','Down','Insert','Delete','Home','End','Prior','Next') else 0)
        event=self.Input();event.type=1
        event.payload.keyboard=self.Keyboard(0,scan,flags,0,0)
        self.send(event)

    def click(self,x,y):
        from ctypes import wintypes as w
        point=w.POINT(int(x),int(y))
        if not self.user.ClientToScreen(self.window,ctypes.byref(point)) or not self.user.SetCursorPos(point.x,point.y):
            raise RuntimeError('Game mouse coordinate unavailable')
        for flag in (2,4):
            event=self.Input();event.type=0;event.payload.mouse=self.Mouse(0,0,0,flag,0,0)
            self.send(event)

    def move(self,x,y):
        from ctypes import wintypes as w
        point=w.POINT(int(x),int(y))
        if not self.user.ClientToScreen(self.window,ctypes.byref(point)) or not self.user.SetCursorPos(point.x,point.y):
            raise RuntimeError('Game mouse coordinate unavailable')

    def close(self):
        pass

    def viewport(self):
        from ctypes import wintypes as w
        rect=w.RECT()
        self.user.GetClientRect.argtypes=(w.HWND,ctypes.POINTER(w.RECT))
        if not self.user.GetClientRect(self.window,ctypes.byref(rect)):
            raise RuntimeError('Game viewport unavailable')
        return rect.right-rect.left,rect.bottom-rect.top


class X11Input:
    def __init__(self,pid):
        self.x=ctypes.CDLL(ctypes.util.find_library('X11') or 'libX11.so.6')
        self.xt=ctypes.CDLL(ctypes.util.find_library('Xtst') or 'libXtst.so.6')
        x=self.x
        error_callback=ctypes.CFUNCTYPE(ctypes.c_int,ctypes.c_void_p,ctypes.c_void_p)
        self.x_error=None
        @error_callback
        def x_error(display,event):
            self.x_error=True
            return 0
        self._error_handler=x_error
        x.XSetErrorHandler.argtypes=(ctypes.c_void_p,)
        x.XSetErrorHandler.restype=ctypes.c_void_p
        self._previous_error_handler=x.XSetErrorHandler(ctypes.cast(x_error,ctypes.c_void_p))
        x.XOpenDisplay.argtypes=(ctypes.c_char_p,);x.XOpenDisplay.restype=ctypes.c_void_p
        x.XCloseDisplay.argtypes=(ctypes.c_void_p,)
        x.XDefaultRootWindow.argtypes=(ctypes.c_void_p,);x.XDefaultRootWindow.restype=ctypes.c_ulong
        x.XQueryTree.argtypes=(ctypes.c_void_p,ctypes.c_ulong,ctypes.POINTER(ctypes.c_ulong),ctypes.POINTER(ctypes.c_ulong),ctypes.POINTER(ctypes.POINTER(ctypes.c_ulong)),ctypes.POINTER(ctypes.c_uint))
        x.XFetchName.argtypes=(ctypes.c_void_p,ctypes.c_ulong,ctypes.POINTER(ctypes.c_char_p))
        x.XFree.argtypes=(ctypes.c_void_p,)
        x.XGetInputFocus.argtypes=(ctypes.c_void_p,ctypes.POINTER(ctypes.c_ulong),ctypes.POINTER(ctypes.c_int))
        x.XSetInputFocus.argtypes=(ctypes.c_void_p,ctypes.c_ulong,ctypes.c_int,ctypes.c_ulong)
        x.XStringToKeysym.argtypes=(ctypes.c_char_p,);x.XStringToKeysym.restype=ctypes.c_ulong
        x.XKeysymToKeycode.argtypes=(ctypes.c_void_p,ctypes.c_ulong);x.XKeysymToKeycode.restype=ctypes.c_ubyte
        x.XFlush.argtypes=(ctypes.c_void_p,)
        x.XTranslateCoordinates.argtypes=(ctypes.c_void_p,ctypes.c_ulong,ctypes.c_ulong,ctypes.c_int,ctypes.c_int,ctypes.POINTER(ctypes.c_int),ctypes.POINTER(ctypes.c_int),ctypes.POINTER(ctypes.c_ulong))
        self.xt.XTestFakeKeyEvent.argtypes=(ctypes.c_void_p,ctypes.c_uint,ctypes.c_int,ctypes.c_ulong)
        self.xt.XTestFakeMotionEvent.argtypes=(ctypes.c_void_p,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_ulong)
        self.xt.XTestFakeButtonEvent.argtypes=(ctypes.c_void_p,ctypes.c_uint,ctypes.c_int,ctypes.c_ulong)
        self.display=x.XOpenDisplay(None)
        if not self.display:
            raise RuntimeError('X11/XWayland display unavailable')
        self.root=x.XDefaultRootWindow(self.display)
        pending=[self.root];found=[];seen=set()
        while pending and len(seen)<10000:
            window=pending.pop()
            if window in seen:
                continue
            seen.add(window)
            title=ctypes.c_char_p()
            try:
                if x.XFetchName(self.display,window,ctypes.byref(title)) and title.value and title.value.decode(errors='replace').strip().casefold()=='maplestory':
                    found.append(window)
            finally:
                if title:
                    x.XFree(title)
            pending.extend(self.children(window))
        if len(found)!=1:
            self.close()
            raise RuntimeError('Expected one MapleStory X11 window')
        # Process discovery independently requires exactly one fingerprinted game.
        from .diagnostics import linux_game_images
        if {v[0] for v in linux_game_images()}!={pid}:
            self.close()
            raise RuntimeError('X11 target/client process is ambiguous')
        self.window=found[0]
        # Reuse the owner's Wine child-window discovery. Raw movement may work
        # with focus on the title window while ordinary keyboard actions do not.
        from .owner.background_input import keyboard_window
        self.keyboard_window=keyboard_window(x,self.display,self.window)
        self.keys_down=set()

    def children(self,window):
        root,parent=ctypes.c_ulong(),ctypes.c_ulong();count=ctypes.c_uint();children=ctypes.POINTER(ctypes.c_ulong)()
        try:
            if self.x.XQueryTree(self.display,window,ctypes.byref(root),ctypes.byref(parent),ctypes.byref(children),ctypes.byref(count)):
                return [children[i] for i in range(count.value)]
            return []
        finally:
            if children:
                self.x.XFree(children)

    def focus(self):
        self.x.XSetInputFocus(self.display,self.keyboard_window,2,0)
        self.x.XFlush(self.display)
        if not self.ready():
            raise RuntimeError('Game did not acquire foreground focus')

    def ready(self):
        if self.x_error:
            return False
        current=ctypes.c_ulong();revert=ctypes.c_int()
        self.x.XGetInputFocus(self.display,ctypes.byref(current),ctypes.byref(revert))
        pending=[self.window];seen=set()
        while pending and len(seen)<256:
            window=pending.pop()
            if window==current.value:
                return True
            if window not in seen:
                seen.add(window);pending.extend(self.children(window))
        return False

    def key(self,name,down):
        if name not in KEYS:
            raise ValueError('Unsupported keyboard binding')
        code=self.x.XKeysymToKeycode(self.display,self.x.XStringToKeysym(name.encode()))
        if not code:raise RuntimeError('Normal X11 key binding unavailable')
        from .owner.background_input import send_key
        active=self.keys_down|({name} if not down else set())
        state=sum(mask for key,mask in (('Shift_L',1),('Control_L',4),('Alt_L',8)) if key in active)
        send_key(self.x,self.display,self.keyboard_window,code,down,state)
        if down:self.keys_down.add(name)
        else:self.keys_down.discard(name)

    def click(self,x,y):
        self.move(x,y)
        self.xt.XTestFakeButtonEvent(self.display,1,1,0)
        self.xt.XTestFakeButtonEvent(self.display,1,0,0)
        self.x.XFlush(self.display)

    def move(self,x,y):
        left,top=ctypes.c_int(),ctypes.c_int();child=ctypes.c_ulong()
        if not self.x.XTranslateCoordinates(self.display,self.window,self.root,int(x),int(y),ctypes.byref(left),ctypes.byref(top),ctypes.byref(child)):
            raise RuntimeError('Game mouse coordinates unavailable')
        self.xt.XTestFakeMotionEvent(self.display,-1,left.value,top.value,0)
        self.x.XFlush(self.display)

    def close(self):
        if self.display:
            self.x.XCloseDisplay(self.display);self.display=None
            self.x.XSetErrorHandler(self._previous_error_handler)

    def viewport(self):
        root=ctypes.c_ulong();x,y=ctypes.c_int(),ctypes.c_int()
        width,height,border,depth=(ctypes.c_uint() for _ in range(4))
        self.x.XGetGeometry.argtypes=(ctypes.c_void_p,ctypes.c_ulong,ctypes.POINTER(ctypes.c_ulong),ctypes.POINTER(ctypes.c_int),ctypes.POINTER(ctypes.c_int),ctypes.POINTER(ctypes.c_uint),ctypes.POINTER(ctypes.c_uint),ctypes.POINTER(ctypes.c_uint),ctypes.POINTER(ctypes.c_uint))
        if not self.x.XGetGeometry(self.display,self.window,ctypes.byref(root),ctypes.byref(x),ctypes.byref(y),ctypes.byref(width),ctypes.byref(height),ctypes.byref(border),ctypes.byref(depth)):
            raise RuntimeError('Game viewport unavailable')
        return width.value,height.value


def broker_main(pid,backend=None,stream=None,output=None):
    backend=backend or (WindowsInput(pid) if os.name=='nt' else X11Input(pid))
    stream=stream or sys.stdin;output=output or sys.stdout
    incoming=queue.Queue();held=set();expiry=0
    def release():
        errors=[]
        for key in list(held):
            try:
                backend.key(key,False);held.discard(key)
            except Exception as error:
                errors.append(error)
        if errors:
            raise errors[0]
    def read_lines():
        try:
            for line in stream:
                incoming.put(line)
        finally:
            incoming.put(None)
    threading.Thread(target=read_lines,daemon=True).start()
    output.write('{"ready":true}\n');output.flush()
    try:
        while True:
            if held and (time.monotonic()>=expiry or not backend.ready()):
                release()
            try:
                line=incoming.get(timeout=.02)
            except queue.Empty:
                continue
            if line is None:
                return
            message=json.loads(line);seq=message['seq'];op=message['op']
            try:
                extra={}
                if op=='viewport':
                    extra['viewport']=backend.viewport()
                elif op=='focus':
                    release();backend.focus()
                elif op=='release':
                    release()
                elif op=='stop':
                    release();return
                elif op in ('hold','click','move'):
                    if not backend.ready():
                        raise RuntimeError('Foreground changed; no input sent')
                    if op in ('click','move'):
                        release();getattr(backend,op)(message['x'],message['y'])
                    else:
                        names=set(message['keys']);duration=message['seconds']
                        if not names<=set(KEYS) or not 0<duration<=.25:
                            raise ValueError('Invalid key lease')
                        for key in sorted(held-names,key=lambda k:k in ('Shift_L','Control_L','Alt_L')):
                            backend.key(key,False);held.discard(key)
                        for key in sorted(names-held,key=lambda k:k not in ('Shift_L','Control_L','Alt_L')):
                            # Track before sending: an exception can mean the
                            # event reached the OS but its acknowledgement failed.
                            held.add(key);backend.key(key,True)
                        expiry=time.monotonic()+duration
                else:
                    raise ValueError('Invalid broker operation')
                output.write(json.dumps(dict(ack=seq,**extra))+'\n');output.flush()
            except Exception as error:
                release();output.write(json.dumps(dict(ack=seq,error=str(error)))+'\n');output.flush()
    finally:
        try:
            release()
        finally:
            backend.close()


class Inputs:
    def __init__(self,pid):
        command=[sys.executable,'--input-broker',str(pid)] if getattr(sys,'frozen',False) else [sys.executable,'-m','quartet.inputs',str(pid)]
        flags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0
        self.child=subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,bufsize=1,creationflags=flags)
        self.queue=queue.Queue();self.lock=threading.RLock();self.sequence=0;self.cancelled=threading.Event()
        def read():
            for line in self.child.stdout:
                try:self.queue.put(json.loads(line))
                except ValueError:self.queue.put({'error':'Malformed broker reply'})
            self.queue.put({'error':'Input broker exited'})
        threading.Thread(target=read,daemon=True).start()
        try:
            if self.queue.get(timeout=5)!={'ready':True}:
                raise RuntimeError('Input broker not ready')
        except BaseException:
            self.child.stdin.close()
            raise

    def request(self,op,**values):
        with self.lock:
            if self.cancelled.is_set() and op not in ('release','stop'):
                raise InterruptedError('Inputs stopped')
            self.sequence+=1;seq=self.sequence
            self.child.stdin.write(json.dumps(dict(seq=seq,op=op,**values))+'\n');self.child.stdin.flush()
            answer=self.queue.get(timeout=2)
            if answer.get('ack')!=seq or answer.get('error'):
                self.cancelled.set()
                self.child.stdin.close() # EOF releases any remaining keys.
                raise RuntimeError('Input outcome uncertain: '+str(answer.get('error','acknowledgement mismatch')))
            return answer

    def focus(self):
        self.request('focus')

    def hold(self,keys,seconds=.12):
        self.request('hold',keys=list(keys),seconds=seconds)
        if self.cancelled.wait(seconds):
            raise InterruptedError('Stopped during key lease')

    def tap(self,key,seconds=.04):
        try:self.hold([key],seconds)
        finally:self.release()

    def click(self,x,y):
        self.request('click',x=int(x),y=int(y))

    def move(self,x,y):
        self.request('move',x=int(x),y=int(y))

    def text(self,text,check=lambda:None):
        if not isinstance(text,str) or len(text)>220:
            raise ValueError('Protocol text exceeds its bound')
        keys=[text_keys(c) for c in text]
        for chord in keys:
            check()
            try:self.hold(chord,.012)
            finally:self.release()

    def viewport(self):
        return tuple(self.request('viewport')['viewport'])

    def release(self):
        if not self.child.stdin.closed:
            self.request('release')

    def stop(self):
        self.cancelled.set()
        self.release()

    def close(self):
        self.stop()
        if not self.child.stdin.closed:
            self.child.stdin.close()
        try:self.child.wait(timeout=3)
        except subprocess.TimeoutExpired:self.child.terminate();self.child.wait(timeout=3)


def broker_entry(pid):
    from .runtime import Instance
    from .store import settings_dir
    with Instance(settings_dir()/('input-'+str(pid)+'.lock')):
        broker_main(pid)


if __name__=='__main__':
    broker_entry(int(sys.argv[1]))
