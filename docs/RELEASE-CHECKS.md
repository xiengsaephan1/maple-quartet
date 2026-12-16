# Release checks, 2026-12-16 UTC

## alpha.1 published artifact verification

Independent public repository: `xiengsaephan1/maple-quartet`.
Native CI run: https://github.com/xiengsaephan1/maple-quartet/actions/runs/49726755158

18 core tests passed on Windows Python 3.10, Ubuntu/WSL Python 3.14, and native
GitHub Windows 2022 / Ubuntu 22.04 runners using Python 3.12.
CI built bundled CPython/Tk applications and a per-user Inno Setup installer.
Installed Windows runtime passed version and diagnostic execution in CI.

All three assets were downloaded back from the public release, not reused from
the build directory. SHA256SUMS matched. Source ZIP paths and required files,
Linux TAR paths/links, bundled libpython, launcher and dependency script passed
inspection using `tools/verify_downloads.py`. Downloaded Windows EXE installed
silently to an isolated validation folder, then passed version/diagnostic runs.
Downloaded Linux archive extracted and passed launcher version/diagnostics in
the installed Ubuntu/WSL environment. No native Ubuntu live game was tested.

## Limited live read-only probe

One running Wine game process was available under Ubuntu/WSL. The independently
implemented LinuxReader successfully read it. The executable hash was
`0ed9420ee4a7722763ebbc5d97de1ad54b47a18efaea9e984a1557bce923aefb`.
Three runtime code fingerprints were checked against old research evidence.
Three character-identity snapshots agreed; HP/MP range checks passed using the
existing read-only stat reader as a cross-check. No character names, IDs, HP/MP
values, process arguments or personal state are included here or in packages.
No keys, mouse inputs, debugger attachment or game-memory writes were used.

This probe is not a validated Quartet observation adapter. It did not establish
level, EXP, job, AP/SP, equipment, complete inventory, mesos, map/channel, menu
or LD observations, nor validate any combat, navigation, shop or job action.
Four level-1 characters were not identified or exercised.

## alpha.2 changes

Preserve a training member's intent when it reports low supplies before a trip.
Reject departure when a required member is off the agreed map/channel.
Add a regression test for both. No live functionality is enabled by these fixes.
