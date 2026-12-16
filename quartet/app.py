import argparse
import json
from pathlib import Path
import sys
from . import VERSION
from .diagnostics import report
from .runtime import Instance
from .store import settings_dir


def main():
    parser=argparse.ArgumentParser(description="Maple Quartet — limited current-map Beginner hunting")
    parser.add_argument("--version",action="version",version=VERSION)
    parser.add_argument("--diagnostics",action="store_true")
    parser.add_argument("--image",type=Path)
    parser.add_argument("--input-broker",type=int,help=argparse.SUPPRESS)
    parser.add_argument("--session-worker",action='store_true',help=argparse.SUPPRESS)
    parser.add_argument("--check-ocr",action='store_true',help='Verify the required OCR runtime')
    args=parser.parse_args()
    if args.input_broker is not None:
        from .inputs import broker_entry
        broker_entry(args.input_broker)
        return
    if args.session_worker:
        from .session import worker_main
        worker_main();return
    if args.check_ocr:
        import subprocess
        from .vision import ocr_runtime
        executable,environment=ocr_runtime()
        value=subprocess.check_output([executable,'--version'],env=environment,text=True,timeout=20,
                                      creationflags=subprocess.CREATE_NO_WINDOW if sys.platform=='win32' else 0)
        languages=subprocess.check_output([executable,'--list-langs'],env=environment,text=True,timeout=20,
                                          creationflags=subprocess.CREATE_NO_WINDOW if sys.platform=='win32' else 0)
        if 'eng' not in languages.splitlines():raise RuntimeError('OCR English language data is missing')
        print(json.dumps(dict(available=True,english=True,version=value.splitlines()[0])));return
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
    with Instance(settings_dir()/"controller.lock"):
        from .desktop import launch
        launch()


if __name__=="__main__":
    main()
