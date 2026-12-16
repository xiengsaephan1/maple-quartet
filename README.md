# Maple Quartet

**0.1.0-alpha.2 is a research prerelease. Live leveling is disabled.**
It does not implement the complete level 1–10 milestone or hands-off progression.
Do not install expecting four characters to train. See [the validation ledger](docs/VALIDATION.md)
for exact implemented components and missing live gates.

The main branch contains additional current-build readers, navigation, shop
controls and update work. See [the active implementation record](docs/WORK-IN-PROGRESS.md)
for live evidence and remaining implementation. These components are not yet
connected to a complete leveling worker; Start remains disabled.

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
allowlist in `tools/package.py` excludes local state. Startup auto-update is not
available in the published alpha.2. The main branch wires versioned startup
updates, separate broker startup and runtime ZIP packaging. Actual Windows and
Linux payload staging/version probes preserved test settings and progress;
production-feed upgrade/relaunch validation remains outstanding.

The main branch includes a [factual installed-client catalog](docs/CATALOG.md).
Its original game-file hashes must match the running installation before actions.
It contains geometry and spawn data, not live transit proof or shop prices.

No class/build configuration is required for this diagnostic prerelease because
it cannot start a live session. A future live release must bind a reviewed build
to each verified character, establish team membership/coordinator and validate
all observation gates before enabling Start.
