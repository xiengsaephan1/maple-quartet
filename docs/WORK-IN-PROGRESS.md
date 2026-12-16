# Active implementation record

The task remains the original complete four-PC level 1–10 milestone, followed
eventually by level 30. Do not call the published alpha.2 a completed controller.

User clarified the required flow: put all four characters on the same map/channel
and in one party; press Go on each local controller; automatic discovery,
coordinator selection, planning, action verification and recovery follow.
Initial identity/build configuration is allowed. No remote-PC setup should be
required merely to configure the team. User authorized the necessary in-game tests.

## New source since published alpha.2

* `memory.py`, `client.py`, `inventory.py`: independent current-executable
  fingerprinting, checked encodings, coherent character/stats/channel/position,
  all five inventory categories and normal/cosmetic equipped-slot observations.
* `inputs.py`: single normal-input subprocess broker, short key leases,
  foreground checks, cancellation and EOF release. Windows and X11 backends.
* `world.py`, `navigation.py`: world/geometry routing, bounded movement,
  jumps/ropes/portals, outcome checks and alternative approaches to the same goal.
* `party.py`: current-build chat reader, fresh history baseline, bounded message
  fragmentation, four-Go discovery from server-authored Party sender identity,
  deterministic coordinator/session, retired-run rejection and ordered ACK/retry.
* `shop.py`: typed shop and quantity observations, verified merchant opening,
  transaction coordinator using durable before/expected results and one dispatch.
  The concrete purchase/sale UI adapter still needs completion and live checks.
* `update.py`: independent release feed, checksum and archive validation,
  staged runtime probe and versioned activation, preserving external private state.
  App startup and release runtime ZIP still need wiring and packaged testing.

## Actual live evidence

Available client is an existing level-43 Fighter under Ubuntu/WSL, not a configured
beginner. No AP/SP, job, purchase or sale changes have been made.
The existing controller source/runtime/publisher was not modified or restarted.

* Standalone level/job/stats/AP/SP/EXP/mesos/channel/position reader worked.
  Level/job/stats and money were cross-checked against visible client windows.
* Complete inventory and equipped-slot reader returned coherent repeated reads.
* Normal-input broker moved briefly and returned, verifying position through memory.
* Automatic safe-pharmacy walking/jumps, alternative approaches, NPC platform
  arrival and automatic return succeeded with unchanged HP/inventory.
* Automatic approach and shop opening verified merchant NPC 410 and 23 catalog
  rows. Shop closure and return to x=140,y=181 were verified. No transaction sent.

## Important discoveries

Windows-side game data differs from the running Wine installation. Runtime
provenance validation correctly blocked navigation before sending input.
The current catalog must use the running client's own Data directory.
libwz's WASM build could not open that UNC directory, so `snapshot_data.py`
creates hash-checked PRIVATE copies of four WZ files for extraction. Raw WZ
copies must never be published. `extract_world.mjs` exports factual geometry,
spawn positions, names and numeric recovery effects, plus original source hashes.
The resulting private/current-catalog.json contains 395 maps and 8994 spawn
records. It is checked against the live originals before navigation.
Apple restores 40 HP; current Red Potion data says 100 HP; Lemon restores 150 MP.
Old local SQLite spawn table was empty. Skill canvas has names/art, not validated
skill prerequisites/ranks; do not invent those from old MapleStory rules.

Current model uses Space for jump, matching the existing controller. A legacy
Alt default was wrong; the failed test exhausted approaches and returned safely.
Airborne foothold-field disagreement is now represented as unknown surface,
while checksum-valid position remains readable. Failed reads release keys and
receive bounded recovery retries.

## Remaining implementation

Wire concrete UI actions for shop tab/row/quantity, dialogue text/choices,
AP/SP and equipment. Establish LD detection/alerts. Finish actual combat,
progression/economy driver and connect Party transport to the session worker.
Add the real local UI and automatic Windows-to-WSL worker selection while keeping
native Ubuntu independent of WSL. Wire updater and build new release artifacts.
Do not enable unfinished/unverified operations by default.

33 meaningful source tests currently pass on Windows. Native Ubuntu/Windows CI,
new packaged smoke tests and public-asset verification remain for the new version.
Four beginner characters, beginner route, fare/advancement and native Ubuntu/Wine
live gameplay have not yet been validated.
