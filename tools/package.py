"""Explicit source allowlist: never archive a workspace or private state wholesale."""
import hashlib
from pathlib import Path
import tarfile
import zipfile

ROOT=Path(__file__).resolve().parent.parent
TOP={"README.md","LICENSE","pyproject.toml","launch.py","worker_entry.py",".gitignore","quartet/data/world.json","quartet/owner/owner-source.json"}
FOLDERS={"quartet","tests","tools","docs","packaging",".github"}
SUFFIXES={".py",".mjs",".md",".toml",".iss",".sh",".yml"}


def source_files():
    return sorted(p for p in ROOT.rglob("*") if p.is_file() and
        (p.relative_to(ROOT).as_posix() in TOP or
         p.relative_to(ROOT).parts[0] in FOLDERS and p.suffix in SUFFIXES and "__pycache__" not in p.parts))


def main():
    output=ROOT/"dist"
    output.mkdir(exist_ok=True)
    with zipfile.ZipFile(output/"MapleQuartet-Source.zip","w",zipfile.ZIP_DEFLATED) as archive:
        for path in source_files():
            archive.write(path,"maple-quartet/"+path.relative_to(ROOT).as_posix())
    runtime=output/'MapleQuartet'
    if (runtime/'MapleQuartet.exe').is_file():
        with zipfile.ZipFile(output/'MapleQuartet-Runtime-Windows.zip','w',zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(runtime.rglob('*')):
                if path.is_symlink():raise ValueError('Windows runtime contains an unsupported symlink')
                if path.is_file():archive.write(path,path.relative_to(output).as_posix())
    if (output/"maple-quartet").is_dir():
        with tarfile.open(output/"MapleQuartet-Linux.tar.gz","w:gz") as archive:
            archive.add(output/"maple-quartet",arcname="maple-quartet")
    files=[p for p in output.iterdir() if p.is_file() and p.name!="SHA256SUMS.txt"]
    (output/"SHA256SUMS.txt").write_text("".join(hashlib.sha256(p.read_bytes()).hexdigest()+"  "+p.name+"\n" for p in sorted(files)))


if __name__=="__main__":
    main()
