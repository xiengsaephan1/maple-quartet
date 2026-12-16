"""Independent transactional startup updates into versioned private app folders.

Personal settings/progress live outside these payloads. The original installer
launcher follows the active version on subsequent starts. Failed downloads or
runtime probes keep the installed application available.
"""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.parse
import urllib.request
import zipfile
from . import REPOSITORY, VERSION
from .store import settings_dir

MAX_DOWNLOAD=200*1024*1024
MAX_EXPANDED=600*1024*1024
TAG=re.compile(r'v?(\d+)\.(\d+)\.(\d+)(?:-alpha\.(\d+))?\Z')


def version(value):
    match=TAG.fullmatch(value)
    if not match:
        raise ValueError('Unsupported release version')
    a,b,c,alpha=match.groups()
    return int(a),int(b),int(c),int(alpha) if alpha is not None else 10**9


def fetch(url,limit=MAX_DOWNLOAD):
    parsed=urllib.parse.urlparse(url)
    if parsed.scheme!='https' or parsed.hostname not in ('api.github.com','github.com'):
        raise ValueError('Untrusted update location')
    request=urllib.request.Request(url,headers={'User-Agent':'MapleQuartet-Updater','Accept':'application/vnd.github+json'})
    with urllib.request.urlopen(request,timeout=5) as response:
        final=urllib.parse.urlparse(response.url)
        if final.scheme!='https' or final.hostname not in ('api.github.com','github.com','release-assets.githubusercontent.com','objects.githubusercontent.com'):
            raise ValueError('Untrusted update redirect')
        data=response.read(limit+1)
        if len(data)>limit:
            raise ValueError('Update exceeds download bound')
        return data


def release_info(current=VERSION,download=fetch,system=None):
    system=system or ('Windows' if os.name=='nt' else 'Linux')
    asset_name='MapleQuartet-Runtime-Windows.zip' if system=='Windows' else 'MapleQuartet-Linux.tar.gz'
    records=json.loads(download('https://api.github.com/repos/'+REPOSITORY+'/releases?per_page=20',1024*1024))
    candidates=[]
    for release in records:
        tag=release.get('tag_name','')
        if release.get('draft') or not TAG.fullmatch(tag) or version(tag)<=version(current):
            continue
        assets={a['name']:a for a in release.get('assets',[])}
        if asset_name not in assets or 'SHA256SUMS.txt' not in assets:
            continue
        prefix='https://github.com/'+REPOSITORY+'/releases/download/'+tag+'/'
        if any(assets[n].get('browser_download_url')!=prefix+n for n in (asset_name,'SHA256SUMS.txt')):
            raise ValueError('Release asset escaped the independent repository')
        candidates.append((version(tag),dict(tag=tag,asset=assets[asset_name]['browser_download_url'],checksums=assets['SHA256SUMS.txt']['browser_download_url'],name=asset_name)))
    return max(candidates,key=lambda v:v[0])[1] if candidates else None


def safe_name(name,root):
    path=PurePosixPath(name)
    if not path.parts or path.parts[0]!=root or path.is_absolute() or '..' in path.parts or '\\' in name or ':' in name:
        raise ValueError('Unsafe update archive path')
    return path


def extract(archive,destination,system):
    destination=Path(destination)
    destination.mkdir(parents=True,exist_ok=False)
    total=0;seen=set()
    if system=='Windows':
        with zipfile.ZipFile(archive) as package:
            if len(package.infolist())>20000:
                raise ValueError('Too many update entries')
            for member in package.infolist():
                safe_name(member.filename,'MapleQuartet')
                if member.filename in seen:
                    raise ValueError('Duplicate update member')
                seen.add(member.filename);total+=member.file_size
                if total>MAX_EXPANDED or (member.external_attr>>16)&0o170000==0o120000:
                    raise ValueError('Oversized update or ZIP symlink')
            package.extractall(destination)
        return destination/'MapleQuartet/MapleQuartet.exe'
    with tarfile.open(archive,'r:gz') as package:
        members=package.getmembers()
        if len(members)>20000:
            raise ValueError('Too many update entries')
        for member in members:
            safe_name(member.name,'maple-quartet')
            if member.name in seen:
                raise ValueError('Duplicate update member')
            seen.add(member.name);total+=member.size
            if total>MAX_EXPANDED or not (member.isfile() or member.isdir() or member.issym()):
                raise ValueError('Unsafe update member type or size')
            if member.issym():
                link=PurePosixPath(member.linkname)
                if link.is_absolute() or '..' in link.parts or '\\' in member.linkname or ':' in member.linkname:
                    raise ValueError('Unsafe update symlink')
        # Write regular files before symlinks; no following archive-created links.
        links=[m for m in members if m.issym()]
        for member in members:
            if member.issym():
                continue
            target=destination.joinpath(*PurePosixPath(member.name).parts)
            if member.isdir():
                target.mkdir(parents=True,exist_ok=True)
            else:
                target.parent.mkdir(parents=True,exist_ok=True)
                with package.extractfile(member) as source,target.open('xb') as output:
                    shutil.copyfileobj(source,output)
                target.chmod(member.mode&0o755)
        for member in links:
            target=destination.joinpath(*PurePosixPath(member.name).parts)
            if any(parent.is_symlink() for parent in target.parents if parent!=destination.parent):
                raise ValueError('Update symlink parent')
            target.parent.mkdir(parents=True,exist_ok=True)
            target.symlink_to(member.linkname)
    return destination/'maple-quartet/MapleQuartet'


def atomic_json(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=path.parent,delete=False) as stream:
        temp=Path(stream.name);json.dump(value,stream);stream.flush();os.fsync(stream.fileno())
    os.replace(temp,path)


def active(root,current):
    root=Path(root)
    manifest=root/'application/active.json'
    if not manifest.exists():
        return None
    data=json.loads(manifest.read_text())
    if version(data['version'])<=version(current):
        return None
    path=(root/'application/releases'/data['version']/data['executable']).resolve()
    base=(root/'application/releases'/data['version']).resolve()
    if not path.is_relative_to(base) or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=data['executable_sha256']:
        raise ValueError('Active update payload is unavailable or changed')
    return path


def payload_manifest(root):
    """Compare a complete payload after a crash between rename and activation."""
    root=Path(root).resolve();result={};size=0
    for path in root.rglob('*'):
        name=path.relative_to(root).as_posix()
        if path.is_symlink():
            if not path.resolve().is_relative_to(root):raise ValueError('Payload link escaped its version directory')
            result[name]=('link',os.readlink(path))
        elif path.is_file():
            size+=path.stat().st_size
            if size>MAX_EXPANDED:raise ValueError('Payload exceeds expanded bound')
            result[name]=('file',hashlib.sha256(path.read_bytes()).hexdigest())
        elif not path.is_dir():raise ValueError('Unsupported payload entry')
        if len(result)>20000:raise ValueError('Payload entry count exceeds bound')
    return result


def stage(root,release,download=fetch,system=None,probe=None):
    root=Path(root);system=system or ('Windows' if os.name=='nt' else 'Linux')
    if not TAG.fullmatch(release['tag']):
        raise ValueError('Invalid release tag')
    checks=download(release['checksums'],65536).decode('ascii')
    lines={parts[1]:parts[0] for line in checks.splitlines() if len(parts:=line.split())==2}
    expected=lines.get(release['name'],'')
    if not re.fullmatch('[a-f0-9]{64}',expected):
        raise ValueError('Update checksum is missing')
    payload=download(release['asset'],MAX_DOWNLOAD)
    if hashlib.sha256(payload).hexdigest()!=expected:
        raise ValueError('Update checksum mismatch')
    releases=root/'application/releases';releases.mkdir(parents=True,exist_ok=True)
    # Only the updater's own newly-created staging directory is cleaned up.
    with tempfile.TemporaryDirectory(prefix='stage-',dir=releases) as temporary:
        temporary=Path(temporary);archive=temporary/'payload'
        archive.write_bytes(payload)
        executable=extract(archive,temporary/'unpacked',system)
        if probe is None:
            flags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0
            def probe(exe):
                actual=subprocess.check_output([str(exe),'--version'],text=True,timeout=20,creationflags=flags).strip()
                return actual==release['tag'].removeprefix('v')
        if not probe(executable):
            raise ValueError('Updated runtime failed its version probe')
        relative=executable.relative_to(temporary/'unpacked').as_posix()
        destination=releases/release['tag']
        if destination.exists():
            # Atomic directory rename can succeed just before activation is
            # interrupted. Reuse only an exact verified payload; never delete
            # or overwrite an uncertain existing version or personal files.
            if (destination.is_symlink() or destination.resolve().parent!=releases.resolve() or
                    payload_manifest(destination)!=payload_manifest(temporary/'unpacked')):
                raise ValueError('Existing update payload differs from the verified download')
        else:
            os.replace(temporary/'unpacked',destination)
    executable=destination/relative
    atomic_json(root/'application/active.json',dict(version=release['tag'],executable=relative,executable_sha256=hashlib.sha256(executable.read_bytes()).hexdigest(),archive_sha256=expected))
    return executable


def startup(root=None,current=VERSION):
    root=Path(root or settings_dir())
    try:
        target=active(root,current)
        if target:
            return target
        release=release_info(current)
        return stage(root,release) if release else None
    except Exception as error:
        # Diagnostic contains no credentials, process arguments or personal state.
        atomic_json(root/'update-status.json',dict(status='Using installed version',reason=type(error).__name__))
        return None
