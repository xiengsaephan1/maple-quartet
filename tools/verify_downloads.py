"""Verify freshly downloaded release assets, archive paths and source allowlist."""
import hashlib
from pathlib import Path, PurePosixPath
import tarfile
import zipfile


def main():
    root=Path("private/downloads")
    expected={name:digest for digest,name in (line.split() for line in (root/"SHA256SUMS.txt").read_text().splitlines())}
    assert set(expected)=={"MapleQuartet-Setup.exe","MapleQuartet-Linux.tar.gz","MapleQuartet-Source.zip"}
    for name,digest in expected.items():
        assert hashlib.sha256((root/name).read_bytes()).hexdigest()==digest,name
    assert (root/"MapleQuartet-Setup.exe").read_bytes()[:2]==b"MZ"
    with zipfile.ZipFile(root/"MapleQuartet-Source.zip") as archive:
        names=archive.namelist()
        for name in names:
            path=PurePosixPath(name)
            assert not path.is_absolute() and ".." not in path.parts
            assert path.parts[0]=="maple-quartet"
            assert not any(part in {"private",".git","__pycache__"} for part in path.parts)
            assert path.suffix not in {".sqlite",".log",".pyc"}
        for required in ("quartet/store.py","quartet/team.py","docs/VALIDATION.md","README.md"):
            assert "maple-quartet/"+required in names
    with tarfile.open(root/"MapleQuartet-Linux.tar.gz","r:gz") as archive:
        names=archive.getnames()
        for member in archive:
            path=PurePosixPath(member.name)
            assert not path.is_absolute() and ".." not in path.parts
            assert path.parts[0]=="maple-quartet"
            if member.issym() or member.islnk():
                assert not PurePosixPath(member.linkname).is_absolute()
                assert ".." not in PurePosixPath(member.linkname).parts
        for required in ("maple-quartet","MapleQuartet","install-dependencies.sh","VALIDATION.md","_internal/libpython3.12.so.1.0"):
            assert "maple-quartet/"+required in names,required
    print("All three published assets match SHA256SUMS; Windows PE, Linux bundled runtime and source archive structure passed")


if __name__=="__main__":
    main()
