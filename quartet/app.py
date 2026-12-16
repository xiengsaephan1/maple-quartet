import argparse
import json
from pathlib import Path
import sys
from . import VERSION
from .diagnostics import report
from .runtime import Instance
from .store import settings_dir


def main():
    parser=argparse.ArgumentParser(description="Maple Quartet research prerelease — live automation disabled")
    parser.add_argument("--version",action="version",version=VERSION)
    parser.add_argument("--diagnostics",action="store_true")
    parser.add_argument("--image",type=Path)
    parser.add_argument("--input-broker",type=int,help=argparse.SUPPRESS)
    args=parser.parse_args()
    if args.input_broker is not None:
        from .inputs import broker_entry
        broker_entry(args.input_broker)
        return
    if args.diagnostics:
        print(json.dumps(report(args.image),indent=2))
        return
    if getattr(sys,'frozen',False):
        # Broker/version/diagnostic entry points never run startup updates.
        # Updated payloads are versioned outside personal settings/progress.
        from .update import startup
        import subprocess
        with Instance(settings_dir()/"update.lock"):
            target=startup()
        if target and target.resolve()!=Path(sys.executable).resolve():
            flags=subprocess.CREATE_NO_WINDOW if sys.platform=='win32' else 0
            subprocess.Popen([str(target)],creationflags=flags)
            return
    import tkinter as tk
    from tkinter import ttk
    with Instance(settings_dir()/"controller.lock"):
        root=tk.Tk()
        root.title("Maple Quartet "+VERSION)
        root.geometry("740x460")
        root.minsize(640,400)
        frame=ttk.Frame(root,padding=24)
        frame.pack(fill="both",expand=True)
        ttk.Label(frame,text="Maple Quartet",font=("Segoe UI",22,"bold")).pack(anchor="w")
        ttk.Label(frame,text="Research prerelease • live leveling unavailable").pack(anchor="w",pady=(4,20))
        ttk.Label(frame,wraplength=650,text="No complete, validated game adapter is installed. This release cannot move, hunt, shop, allocate points, advance jobs or coordinate live accounts. Its protocol and transaction core can be tested independently.").pack(anchor="w")
        output=tk.Text(frame,height=10,wrap="word")
        output.pack(fill="both",expand=True,pady=16)
        def diagnose():
            output.delete("1.0","end")
            output.insert("end",json.dumps(report(),indent=2))
        controls=ttk.Frame(frame)
        controls.pack(fill="x")
        ttk.Button(controls,text="Run read-only diagnostics",command=diagnose).pack(side="left")
        ttk.Button(controls,text="Start leveling — unavailable",state="disabled").pack(side="left",padx=8)
        ttk.Button(controls,text="Stop / Close",command=root.destroy).pack(side="right")
        root.mainloop()


if __name__=="__main__":
    main()
