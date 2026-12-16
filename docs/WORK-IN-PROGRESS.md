# Active implementation record

The task remains the original complete four-PC level 1–10 milestone, followed
eventually by level 30. Do not call the published alpha.2 a completed controller.

Alpha.3 adds an actual Go/Stop desktop and serialized session worker for one
Beginner on map 40, with target-level stop (at most 10), automatic AP, pickup,
checkpointing and LD monitoring. A desktop Go run recovered from a ladder,
hunted to its selected next-level target, allocated the new AP and stopped.
The Stop control released input and position remained stable afterward.
Native Windows gameplay, native Ubuntu gameplay and the complete island/team
progression milestone remain unvalidated or unfinished. See VALIDATION.md.

AP update: `ap.py` now provides reviewed, immutable, identity-bound Assassin AP
allocation (DEX target = character level; remaining points to LUK). Normal
mouse inputs, typed hovered-control checks, durable requests, stat readback and
the installed client's 500 ms request gate were tested. LUK allocation and
cooldown recovery worked live; the DEX branch remains simulated. See [AP.md](AP.md).
Detailed character progress and AP journals remain private. Full session wiring
and the complete progression milestone remain unfinished.

User clarified the required flow: put all four characters on the same map/channel
and in one party; press Go on each local controller; automatic discovery,
coordinator selection, planning, action verification and recovery follow.
Initial identity/build configuration is allowed. No remote-PC setup should be
required merely to configure the team. User authorized the necessary in-game tests.

## New source since published alpha.2

### Owner engine reuse (December 16)

The active movement/combat adapter is now `owner_runtime.py`, using selected
original Hunter and Follower methods in `quartet/owner/`. The independently built
`navigation.py` remains historical/experimental and is not the chosen movement
engine. See [OWNER-REUSE.md](OWNER-REUSE.md) for provenance and exclusions.

Live Beginner evidence: the original engine traversed map 30 to the high eastern
exit at approximately (1429.5, -925), including ropes and jumps. HP remained 50.
The portal loaded map 40, verified by geometry and its monster pool. A loading
read interrupted the portal harness after entry; destination reconciliation was
then added and regression-tested. The initial Ctrl-based combat attempt approached
Snails and submitted inputs, but neither monster HP loss nor EXP gain was
verified. Scheduler start timeouts showed those inputs did not establish attacks;
the later A-binding test below resolved that mismatch.

The first combat attempt was blocked: `/proc` confirmed an external debugger
attached to the game, and its process uses the original controller's Always-MISS
mode. No external worker was stopped or altered. A read-only preflight now refuses
OwnerRuntime actions by default while a debugger is attached, on Linux and
Windows. The user subsequently directed leaving Auto-MISS active for attack
tests. An explicit `external_debugger_test` constructor option permits those
supervised tests and labels their reports as unsuitable for normal damage and
potion-economy validation. Maple Quartet never attaches, detaches or modifies
that debugger or its owning application.

Further live evidence: the test character's basic-attack binding differed from
the old saved controller profile. Using the actual binding produced an attack
animation; the reused hunter then verified monster HP reduction, its death
marker and EXP gain. Repeated hunting verified a level-up, EXP wrapping and AP
readback. Normal pickup inputs were reconciled against money and inventory.
Detailed character progress and inventory snapshots remain private and are
excluded from source/release packages. No AP/SP allocation, key setting change
or job change occurred. A pickup travel timeout was observed; objective timeouts
are now distinct from Stop/LD interruptions, allowing bounded recovery.

Current local suite: 104 tests (including session/entry-point lifecycle, AP journaling/build rules, owner bridge, loading reconciliation,
input lease, monster read retry, identity and debugger-status regressions).
Native Ubuntu gameplay and four simultaneous accounts remain unvalidated.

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
* `shop.py`, `shop_ui.py`, `windows.py`: typed shop/quantity/tab observations,
  verified merchant opening and concrete 1366x768 controls, durable transaction
  dispatch and separate once-only quantity confirmation, inventory/money readback.
* `chat_ui.py`: experimental typed chat edit input and durable draft cleanup.
  Exact typed text was verified live, but Party delivery was NOT verified.
  It is not connected to the app or enabled for team actions.
* `update.py`: independent release feed, checksum and archive validation,
  staged runtime probe and versioned activation, preserving external private state.
  Frozen app startup and Windows runtime ZIP packaging are now wired. Broker,
  version and diagnostics entry points skip updates. A crash between version
  directory rename and activation reuses only an identical verified payload.
  New packaged and end-to-end update validation remain outstanding.

## Actual live evidence

Earlier shop validation used a level-43 Fighter under Ubuntu/WSL. A new Beginner
is now logged in for the Assassin path, as described above. No AP/SP or job
changes have been made. One Apple was bought for
20 mesos and sold back for 2 mesos as an explicitly authorized transaction test.
The existing controller source/runtime/publisher was not modified or restarted.

* Standalone level/job/stats/AP/SP/EXP/mesos/channel/position reader worked.
  Level/job/stats and money were cross-checked against visible client windows.
* Complete inventory and equipped-slot reader returned coherent repeated reads.
* Normal-input broker moved briefly and returned, verifying position through memory.
* Automatic safe-pharmacy walking/jumps, alternative approaches, NPC platform
  arrival and automatic return succeeded with unchanged HP/inventory.
* Automatic approach and shop opening verified merchant NPC 410 and 23 catalog
  rows. Shop closure and return to x=140,y=181 were verified.
* Apple purchase: exact inventory +1 and mesos -20 verified. Sale: exact inventory
  -1 and mesos +2 verified. Both were journaled; an interrupted sale resumed its
  existing quantity confirmation without repeating the initial request.
  This current one-item sale DID open a quantity prompt; immediate one-item
  completion remains a simulated scenario, not a live observed behavior.
* The game switched to Buy Back after the sale, retaining a stale removed-row
  index. This is represented as unselected. Automatic Buy Back -> All and shop
  closure were then verified live without another transaction.
* UI manager +0x268 is keyboard focus; +0x270 is a separate mouse handler and
  cannot authorize quantity confirmation. The quantity edit's own parent and
  exact keyboard focus are checked before normal input.
* Direct chat-manager vector observation replaced the whole-heap scan. 100 live
  polls of an EMPTY Party vector averaged 0.361 ms, maximum 1.965 ms. This does
  not validate delivery, real traffic latency, or cross-PC coordination.
* Chat tests exposed truncation of the former 101-character /p probe. Protocol
  fragments now stay below 65 characters including /p. Per-character readback
  and controller-owned draft recovery were implemented. A short frame's edit
  readback matched before submission, but no Party server echo was observed.
  The old controller's /p assumption remains unverified. No team work is enabled.

## Important discoveries

Windows-side game data differs from the running Wine installation. Runtime
provenance validation correctly blocked navigation before sending input.
The current catalog must use the running client's own Data directory.
libwz's WASM build could not open that UNC directory, so `snapshot_data.py`
creates hash-checked PRIVATE copies of four WZ files for extraction. Raw WZ
copies must never be published. `extract_world.mjs` exports factual geometry,
spawn positions, names and numeric recovery effects, plus original source hashes.
The rebuilt standalone `quartet/data/world.json` contains 395 maps and 8994 spawn
records. Export now starts empty, so no old item effects, names or requirements
are inherited. Invalidly encoded names are explicitly Unknown. This factual JSON
is included in source/package allowlists; raw WZ files remain private. It is
checked against the live originals before navigation.
Apple restores 40 HP; current Red Potion data says 100 HP; Lemon restores 150 MP.
Old local SQLite spawn table was empty. Skill canvas has names/art, not validated
skill prerequisites/ranks; do not invent those from old MapleStory rules.

Current model uses Space for jump, matching the existing controller. A legacy
Alt default was wrong; the failed test exhausted approaches and returned safely.
Airborne foothold-field disagreement is now represented as unknown surface,
while checksum-valid position remains readable. Failed reads release keys and
receive bounded recovery retries.

## Remaining implementation

Finish dialogue text/choices, AP/SP, equipment and ammunition/recharge controls.
LD capture/OCR monitoring and alerts exist, but actual prompt interruption and
audible/flashing alerts need live validation. Finish actual combat,
progression/economy driver and connect Party transport to the session worker.
Add the real local UI and automatic Windows-to-WSL worker selection while keeping
native Ubuntu independent of WSL. Validate the wired updater and build new release artifacts.
Do not enable unfinished/unverified operations by default.

57 meaningful source tests currently pass locally on Windows. Revision 432b4e9
passed all 57 on native Windows and Ubuntu in source CI run 49859203355. Package
run 49859288969 built both platforms and loaded the bundled catalog in each
frozen runtime's diagnostics. Both artifact sets were downloaded, checksummed,
and inspected for the expected catalog/source/launchers and absence of private
files. No release was published from that workflow dispatch.

Earlier revision 3456e50
passed 52 tests on native Windows 2022 and Ubuntu 22.04 CI, plus package builds,
bundled executable smoke checks and Windows installer execution. Both CI artifact
sets were downloaded and checksummed; archive contents excluded private data.
Their actual Windows and Linux runtimes passed local updater extraction, version
probes and activation while preserving test settings/progress. This used verified
local artifacts, not a production-feed upgrade test. These are research builds;
no new public release was published.
CI is not a Wine/gameplay validation.
Four beginner characters, beginner route, fare/advancement and native Ubuntu/Wine
live gameplay have not yet been validated.
