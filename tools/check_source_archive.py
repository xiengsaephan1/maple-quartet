"""Validate source packaging inputs without archiving personal workspace files."""
from package import ROOT,source_files


def main():
    files=[p.relative_to(ROOT).as_posix() for p in source_files()]
    required={'quartet/chat_ui.py','quartet/windows.py','quartet/data/world.json','tools/extract_world.mjs','tests/test_chat.py','quartet/owner/owner-source.json','quartet/owner/engine.py','quartet/owner_runtime.py','docs/OWNER-REUSE.md','worker_entry.py','quartet/session.py','quartet/desktop.py','quartet/ap.py'}
    if not required<=set(files):raise RuntimeError('Required independent source missing from archive allowlist')
    forbidden={'private','__pycache__','.venv','.git','dist','build'}
    if any(forbidden.intersection(p.split('/')) or p.endswith(('.sqlite','.log','.bin','.wz','.exe')) for p in files):
        raise RuntimeError('Private or binary game data entered source packaging inputs')
    print(f'Validated {len(files)} explicitly allowed source files; no private state or game binaries')


if __name__=='__main__':main()
