# Maple Quartet

**0.1.0-alpha.4 provides a runnable Go/Stop session for one Beginner on Snail Hunting
Ground I (map 40).** It hunts using the reused owner engine, verifies kills/EXP,
collects nearby loot, follows an identity-bound Assassin AP build and stops at
the selected level, up to 10. It is not the complete island or four-account
milestone. Travel stages, repotting, advancement and team coordination are not
connected to this Go session. Low HP, unsupported observations, LD or exhausted
recovery pause it. No level 1–30 completion claim is made.

Put the Beginner on map 40, launch Maple Quartet, identify the character, bind
the Assassin rule (DEX target = character level; remaining AP to LUK), verify
Attack/Pickup/Stats bindings, select a target and press Go. The tested new
character used `a`, `z`, `s`. Controls are configurable per character.
Existing external debugger testing requires explicit opt-in; Quartet never
starts or changes Auto-MISS. Normal damage/potion economy is not validated in
that mode. DEX increases require a separate experimental opt-in because their
actual button was identified but that allocation branch awaits live validation.
See [the validation ledger](docs/VALIDATION.md) for remaining limits.

Independent application, repository, installer and private state. No dependency
on the existing MapleStory Controller and no shared publisher or update feed.
Technology: ordinary read-only process memory primitives and a serialized input
contract. No hardware DMA, game-memory writes, code injection or LD solving.

## Run source

Python 3.10+ with Tcl/Tk. Windows Python installer includes Tk. Ubuntu:
`sudo apt-get install python3 python3-tk`; native Ubuntu needs no WSL.

```
python launch.py
python launch.py --diagnostics
python -m unittest discover -s tests -v
```

Windows release: run `MapleQuartet-Setup.exe`, then Maple Quartet from Start.
Runtime dependencies are bundled. Linux release: extract `MapleQuartet-Linux.tar.gz`
and run `./maple-quartet`; bundled CPython/Tk, glibc 2.35+ (Ubuntu 22.04+), x86_64,
graphical X11/XWayland session. `install-dependencies.sh` installs the OS libraries
on Ubuntu using apt and sudo. Console diagnostics work without a desktop.

The Windows installer bundles Python/Tk and an unmodified, checksum-pinned
upstream Tesseract installer for LD monitoring when OCR is absent. Existing OCR
installations are left alone. Native Windows games use **Native**. For an
existing game in Ubuntu WSL/Wine, select **Ubuntu Wine (WSL)**; Python 3 and the
Linux OCR/X11 dependencies must already be available in that game distribution.
The Linux package uses native Ubuntu/Wine directly and does not require WSL.

Private Windows state: `%LOCALAPPDATA%\MapleQuartet`.
Linux: `${XDG_STATE_HOME:-~/.local/state}/maple-quartet`.
These paths are never included in source or packages. No personal characters,
logs, credentials, recordings, memory dumps or progress are shipped.

## Core library

`quartet.team` provides signed state snapshots and trip barriers; `quartet.relay`
is an optional HTTPS endpoint. Deploy it on a reachable host with a valid TLS
certificate. Configure exactly four opaque world/character identities and four
different random 32-byte keys in a private JSON file, plus `cert`, `key`, `bind`
and `port`. Start `python -m quartet.relay --config /private/relay.json`.
The relay prints a fresh session identifier on restart. Clients must be given
that identifier out of band. There is no production discovery/client enrollment
flow yet. Never expose an HTTP test endpoint publicly.

`quartet.store` persists immutable build checkpoints and irreversible requests.
Prepare, dispatch once, then reconcile observed state. An unchanged inventory
does not authorize a second confirmation. Unresolved actions block further
irreversible actions for that character.

`quartet.economy` is a planner, not a shop automation adapter. Prices, healing,
limits and fare must come from validated current observations. The proposed
route and refill targets are not represented as live-tested game data.

## Release and updates

Source and downloads use only `xiengsaephan1/maple-quartet`.
The independent GitHub Actions workflow tests native Windows and Ubuntu, bundles
CPython with PyInstaller, builds a per-user Windows installer and creates the
Linux launcher package. Alpha releases are explicitly prereleases. The source
allowlist in `tools/package.py` excludes local state. Startup updates use
versioned payloads and separate broker/worker entry points. Actual Windows and
Linux payload staging/version probes preserved test settings and progress;
production-feed upgrade/relaunch validation remains outstanding.

The main branch includes a [factual installed-client catalog](docs/CATALOG.md).
Its original game-file hashes must match the running installation before actions.
It contains geometry and spawn data, not live transit proof or shop prices.

Four-account protocols remain an independently tested library, not an enabled
team session. Class combat, skills and job advancement are not enabled in this
Beginner-only release. Settings, build bindings, journals and checkpoints remain
outside the install directory and survive replacement or startup updates.
