"""Build an explicit, credential-free Python worker for Windows-hosted WSL games."""
from pathlib import Path
import shutil
ROOT=Path(__file__).resolve().parents[1]


def main():
    output=ROOT/'build/worker';output.mkdir(parents=True,exist_ok=True)
    files=[ROOT/'worker_entry.py']+[p for p in (ROOT/'quartet').rglob('*.py') if '__pycache__' not in p.parts]
    files += [ROOT/'quartet/data/world.json',ROOT/'quartet/owner/owner-source.json']
    allowed={p.relative_to(ROOT).as_posix() for p in files}
    if any(p.relative_to(output).as_posix() not in allowed and '__pycache__' not in p.parts for p in output.rglob('*') if p.is_file()):
        raise ValueError('Worker build contains a stale or unapproved file; use a clean build directory')
    for path in files:
        destination=output/path.relative_to(ROOT);destination.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(path,destination)
    print('Prepared explicit standalone worker sources:',len(files))


if __name__=='__main__':main()
