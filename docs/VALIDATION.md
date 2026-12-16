# Validation ledger

This is an incomplete research prerelease, not the requested level 1–10 milestone.
No level 1–30 completion claim is made. Live action controls are disabled.

## Existing source inspection

Inspected read-only: AGENTS.md, Party command parser and chat history gate,
TeamSession barriers, inventory and shop readers, sales and refill transaction
logic, rope hints, build bindings, player stats, and release tooling.
No existing project file, publisher, runtime or release repository was changed.
No source code or game assets were copied. No LICENSE was found at the inspected
source root. Reimplementation avoids redistributing code of unclear licensing.

Findings: chat uses a scanned build-specific record table, baseline sequence
watermarks and self-echo checks. Team repot chooses one shop and waits for ready
reports, but does not establish an acknowledged, durable cross-PC message stream.
Use/ETC inventory support is narrower than the complete inventory requirement.
Rope hints include explicitly unverified spans. The old runtime depends on WSL
for its Windows path; Quartet does not use WSL in its Linux launcher.

## Implemented and independently testable

* Four-member identity configuration, HMAC authentication, session scoping,
  durable sequence rejection, duplicate acknowledgements, message expiration.
* Coordinator-owned shared-trip barrier, disconnected/failed member blocking,
  return map/channel checks, restoration of previous idle state.
* SQLite immutable build checkpoints and write-ahead irreversible-action journal.
  An uncertain confirmation is never blindly resent, including after restart.
* Budget/fare reservation, observed-price batch plans, Lemon maximum 100,
  protected-item sales, stack splitting and strict All-tab selection readback.
* Serialized action owner, bounded coherent observations, key release, transition
  detection, LD pause hook, cancellation and objective watchdog.
* Lowest-member route-stage selection, reviewed build contract, allocation/job
  readback helpers, spawn/reachability-constrained zone assignment.
* Optional HTTPS protocol relay and read-only process reader primitives. These
  are not connected to a live leveling engine.

## Exact remaining live gates

1. Fingerprint the installed client; establish and validate identity, level, EXP,
   job, HP/MP, AP/SP, equipment, all inventory categories, mesos, map/channel,
   menus, LD and connection state on Windows and native Ubuntu/Wine. No complete
   supported-build adapter exists in this release.
2. Verify maps 1→10→20→30→40, 40→41→42→50→1000→1010→1013,
   1000↔1004 and Southperry/Lith Harbor transit against the installed data.
   Measure the elevated east portal approach on 42, ropes, jump limits, portal
   loading and alternative transit paths. None is claimed proven here.
3. Observe Lucy NPC 21's catalog, actual purchase prices/limits, Apple and Red
   Potion effects, starting items/mesos and Shanks fare. Test affordable refill,
   budget recovery and fare protection from actual level-1 starting accounts.
4. Validate first-job level/prerequisites from current official rules and live
   instructor conversations for Thief, both Archer paths and Magician. Validate
   AP/SP schedules with exact current skill IDs, prerequisites and readback.
5. Implement and live-test Beginner/class combat, equipment, arrows/star recharge,
   recovery use and required dialogue actions through the serialized owner.
6. Connect authenticated coordination to verified local character observations,
   progression persistence and effects-checked commands. Test across four PCs
   on different networks; deploy the HTTPS relay with trusted certificate and
   per-member keys. Party chat alone has not met the transport reliability gate.
7. Measure EXP/min, kills, damage, travel, potion cost and activity on 1000 versus
   1004 for the slowest member. No fabricated rates or completion times shipped.
8. Live-test reconnect, crash restart, exhausted recovery, Stop and LD alerting.
   The safety core has an alarm callback; OS audible/flashing alerts and LD
   detection are not yet integrated. No LD solver is present.
9. Implement transactional startup installation/relaunch updates, preserving the
   separate settings directory. A repository URL is not an implemented updater.

Simulation passing establishes core invariants only. A Linux CI runner establishes
native Linux packaging/tests, not a native Ubuntu/Wine live game run.
