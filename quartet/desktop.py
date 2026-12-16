"""Go/Stop desktop for the explicitly limited current-map Beginner session."""
import json
import os
from pathlib import Path,PureWindowsPath
import queue
import subprocess
import sys
import threading
import uuid
from . import VERSION
from .store import settings_dir


def focus_wsl_game():
    if sys.platform!='win32':return
    import ctypes
    from ctypes import wintypes as w
    api=ctypes.WinDLL('user32',use_last_error=True)
    api.FindWindowW.argtypes=(w.LPCWSTR,w.LPCWSTR);api.FindWindowW.restype=w.HWND
    api.SetForegroundWindow.argtypes=(w.HWND,);api.SetForegroundWindow.restype=w.BOOL
    window=api.FindWindowW(None,'MapleStory (Ubuntu)')
    if not window or not api.SetForegroundWindow(window):raise RuntimeError('Could not focus the MapleStory (Ubuntu) game window')


def worker_command(backend):
    if backend=='Native':
        return [sys.executable,'--session-worker'] if getattr(sys,'frozen',False) else [sys.executable,'-m','quartet.app','--session-worker']
    if sys.platform!='win32' or backend!='Ubuntu Wine (WSL)':raise ValueError('Unsupported game backend')
    source=Path(sys._MEIPASS)/'worker/worker_entry.py' if getattr(sys,'frozen',False) else Path(__file__).resolve().parents[1]/'worker_entry.py'
    path=PureWindowsPath(source)
    if not path.drive or len(path.drive)!=2:raise ValueError('WSL worker must be installed on a Windows drive')
    linux='/mnt/'+path.drive[0].lower()+'/'+ '/'.join(path.parts[1:])
    return ['wsl.exe','-d','Ubuntu','--','python3','-u',linux]


def launch():
    import tkinter as tk
    from tkinter import ttk
    folder=settings_dir();folder.mkdir(parents=True,exist_ok=True);settings=folder/'session-settings.json'
    try:saved=json.loads(settings.read_text())
    except (OSError,ValueError):saved={}
    root=tk.Tk();root.title('Maple Quartet '+VERSION);root.geometry('850x650');root.minsize(760,560)
    frame=ttk.Frame(root,padding=20);frame.pack(fill='both',expand=True)
    ttk.Label(frame,text='Maple Quartet',font=('Segoe UI',22,'bold')).pack(anchor='w')
    ttk.Label(frame,text='Beginner hunting • Assassin AP build • current map only',font=('Segoe UI',11,'bold')).pack(anchor='w',pady=(6,8))
    ttk.Label(frame,wraplength=790,text='This build trains one Beginner on Snail Hunting Ground I (40), collects loot and allocates AP. It stops at your target (maximum 10). Island travel, repotting, advancement and four-account coordination are not connected. Low HP or exhausted recovery pauses the session.').pack(anchor='w')
    row=ttk.Frame(frame);row.pack(fill='x',pady=12)
    ttk.Label(row,text='Game:').pack(side='left')
    backend=tk.StringVar(value=saved.get('backend','Native'))
    combo=ttk.Combobox(row,textvariable=backend,state='readonly',width=24,values=['Native']+(['Ubuntu Wine (WSL)'] if sys.platform=='win32' else []));combo.pack(side='left',padx=8)
    ttk.Label(row,text='Stop at level:').pack(side='left',padx=(12,4))
    target=tk.StringVar(value=str(saved.get('target',10)));ttk.Spinbox(row,from_=2,to=10,width=5,textvariable=target).pack(side='left')
    identity=tk.StringVar(value='Connect to identify the logged-in character.');ttk.Label(frame,textvariable=identity,font=('Segoe UI',11,'bold')).pack(anchor='w')
    binding=ttk.Frame(frame);binding.pack(fill='x',pady=8)
    variables={}
    for label,key,default in [('Attack','basic_key','a'),('Pickup','pickup_key','z'),('Stats','stat_key','s')]:
        ttk.Label(binding,text=label+':').pack(side='left',padx=(0,5));value=tk.StringVar(value=saved.get(key,default));variables[key]=value
        ttk.Entry(binding,textvariable=value,width=10).pack(side='left',padx=(0,16))
    reviewed=tk.BooleanVar(value=False)
    ttk.Checkbutton(frame,text='Bind this character to Assassin: DEX target = level; remaining AP → LUK',variable=reviewed).pack(anchor='w')
    external=tk.BooleanVar(value=saved.get('external_debugger_test',False))
    ttk.Checkbutton(frame,text='Allow my existing external debugger for this test (damage/potion economy remains unvalidated)',variable=external).pack(anchor='w',pady=3)
    experimental=tk.BooleanVar(value=saved.get('experimental_dex',False))
    ttk.Checkbutton(frame,text='Opt into DEX increases when needed (control identified; DEX branch awaits its first live allocation)',variable=experimental).pack(anchor='w')
    status=tk.StringVar(value='Disconnected');ttk.Label(frame,textvariable=status,wraplength=790).pack(anchor='w',pady=10)
    output=tk.Text(frame,height=10,wrap='word',state='disabled');output.pack(fill='both',expand=True)
    controls=ttk.Frame(frame);controls.pack(fill='x',pady=(12,0))
    events=queue.Queue();state=dict(process=None,identified=None,running=False,closing=False,flash=False)
    def log(value):
        output.configure(state='normal');output.insert('end',str(value)+'\n');output.see('end')
        if int(output.index('end-1c').split('.')[0])>160:output.delete('1.0','50.0')
        output.configure(state='disabled')
    def send(value):
        process=state['process']
        if not process or process.poll() is not None:raise RuntimeError('Worker is not connected')
        process.stdin.write(json.dumps(value)+'\n');process.stdin.flush()
    def connect():
        if state['process'] and state['process'].poll() is None:return
        state['identified']=None;go.configure(state='disabled');status.set('Identifying game and checking map data…')
        try:
            process=subprocess.Popen(worker_command(backend.get()),stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,bufsize=1,
                                      creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0,
                                      cwd=Path(__file__).resolve().parents[1] if not getattr(sys,'frozen',False) else None)
            state['process']=process
            def read():
                for line in process.stdout:
                    try:events.put(json.loads(line))
                    except ValueError:pass # Ported engine diagnostic lines are not protocol commands.
                events.put(dict(event='worker_exit',code=process.wait()))
            threading.Thread(target=read,daemon=True).start()
        except Exception as error:status.set(str(error))
    def start():
        try:
            identified=state['identified']
            if not identified or not reviewed.get():raise ValueError('Identify and bind the displayed character/build first')
            config=dict(identity=identified['identity'],reviewed=True,target=int(target.get()),external_debugger_test=external.get(),experimental_dex=experimental.get(),
                        **{key:value.get() for key,value in variables.items()})
            data=dict(config,backend=backend.get());temporary=settings.with_suffix('.tmp');temporary.write_text(json.dumps(data));temporary.replace(settings)
            if backend.get()=='Ubuntu Wine (WSL)':focus_wsl_game()
            state['running']=True;go.configure(state='disabled');status.set('Starting…');send(dict(op='go',request=uuid.uuid4().hex,config=config))
        except Exception as error:state['running']=False;status.set(str(error));refresh_go()
    def refresh_go():
        ready=state['identified'] and state['identified'].get('supported') and not state['running']
        go.configure(state='normal' if ready else 'disabled')
    def stop():
        try:send(dict(op='stop'));status.set('Stopping and releasing all keys…')
        except Exception as error:status.set(str(error))
    def clear_ld():
        try:send(dict(op='clear_ld'))
        except Exception as error:status.set(str(error))
    def close():
        state['closing']=True
        try:send(dict(op='shutdown'))
        except Exception:pass
        status.set('Closing worker safely…')
        def finish():
            process=state['process']
            if process and process.poll() is None:root.after(100,finish)
            else:root.destroy()
        finish()
    ttk.Button(controls,text='Connect / identify',command=connect).pack(side='left')
    go=ttk.Button(controls,text='Go — train to target',command=start,state='disabled');go.pack(side='left',padx=8)
    ttk.Button(controls,text='STOP',command=stop).pack(side='left')
    ttk.Button(controls,text='LD manually cleared',command=clear_ld).pack(side='left',padx=8)
    ttk.Button(controls,text='Close',command=close).pack(side='right')
    root.protocol('WM_DELETE_WINDOW',close)
    def poll():
        try:
            while True:
                value=events.get_nowait();event=value.get('event')
                if event=='identified':
                    state['identified']=value
                    reviewed.set(saved.get('identity')==value['identity'] and saved.get('reviewed',False))
                    identity.set(f"{value['name']} • level {value['level']} • map {value['map']} • channel {value['channel']} • AP {value['ap']}")
                    status.set('Ready' if value.get('supported') else 'Unsupported here: requires a Beginner on map 40')
                elif event=='progress':
                    status.set(f"Level {value['level']} • EXP {value['exp']} • AP {value['ap']} • HP {value['hp']}/{value['max_hp']} • {value['kills']} verified kills")
                    if state['identified']:
                        current=state['identified'];current.update({k:value[k] for k in ('level','ap','dex','luk')})
                        identity.set(f"{current['name']} • level {current['level']} • map {current['map']} • channel {current['channel']} • AP {current['ap']}")
                elif event=='running':status.set('Training to level '+str(value['target']))
                elif event=='complete':
                    status.set(value['message']+' — level '+str(value['level']))
                    if state['identified']:
                        current=state['identified'];current.update({k:value[k] for k in ('level','ap','dex','luk')})
                        identity.set(f"{current['name']} • level {current['level']} • map {current['map']} • channel {current['channel']} • AP {current['ap']}")
                elif event in ('paused','failed','stopped'):status.set(value.get('reason',event));log(value.get('reason',event))
                elif event=='idle':state['running']=False
                elif event=='worker_exit':state['running']=False;state['identified']=None;log('Worker exited: '+str(value['code']))
                elif event=='flash':state['flash']=value['enabled']
                elif event in ('ap','pickup','recovery','ld_cleared','alarm'):log(value)
                refresh_go()
        except queue.Empty:pass
        if state['flash']:
            root.title(('⚠ HUMAN VERIFICATION — ' if int(__import__('time').time()*2)%2 else '')+'Maple Quartet')
            if os.name=='nt':
                from .alerts import flash_windows
                flash_windows(root.winfo_id())
        else:root.title('Maple Quartet '+VERSION)
        root.after(100,poll)
    root.after(100,poll);root.after(300,connect);root.mainloop()
