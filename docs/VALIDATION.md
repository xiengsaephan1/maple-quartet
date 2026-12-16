# Validation ledger

Alpha.3 enables a limited Go/Stop session: one Beginner on map 40, target level
at most 10, reused hunting/navigation, pickup reconciliation and Assassin AP.
This is not the complete island route or four-account milestone. No level 1–30
completion claim is made. Other class paths and team progression are not enabled.

## Existing source inspection

Inspected read-only: AGENTS.md, Party command parser and chat history gate,
TeamSession barriers, inventory and shop readers, sales and refill transaction
logic, rope hints, build bindings, player stats, and release tooling.
No existing project file, publisher, runtime or release repository was changed.
Owner-authorized algorithm ports now live under `quartet/owner/`, with source
hashes and exclusions documented in OWNER-REUSE.md. No LICENSE was found at the
inspected source root; explicit project-owner authorization is the reuse basis.
No raw game assets, private profiles or learned movement were copied into releases.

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

1. Readers fingerprint the installed client and observe identity, level, EXP,
   job, HP/MP, AP/SP, equipment, all inventory categories, mesos, map/channel,
   menus and LD under Wine/WSL. Native Windows and native Ubuntu/Wine live game
   runs remain pending. LD classification has tests; a real prompt/clearance run
   has not been performed. The adapter accepts one exact executable fingerprint.
2. Verify maps 1→10→20→30→40, 40→41→42→50→1000→1010→1013,
   1000↔1004 and Southperry/Lith Harbor transit against the installed data.
   Measure the elevated east portal approach on 42, ropes, jump limits, portal
   loading and alternative transit paths. Opening movement through map 30 and
   entry to map 40 have live evidence. Other listed world hops remain unverified.
3. Observe Lucy NPC 21's catalog, actual purchase prices/limits, Apple and Red
   Potion effects, starting items/mesos and Shanks fare. Test affordable refill,
   budget recovery and fare protection from actual level-1 starting accounts.
4. Validate first-job level/prerequisites from current official rules and live
   instructor conversations for Thief, both Archer paths and Magician. Validate
   AP/SP schedules with exact current skill IDs, prerequisites and readback.
5. Beginner basic attacks, HP reduction, death/EXP readback and loot pickup have
   live evidence. Class combat, equipment changes, arrows/star recharge, recovery
   use and required advancement dialogues remain unfinished.
6. Connect authenticated coordination to verified local character observations,
   progression persistence and effects-checked commands. Test across four PCs
   on different networks; deploy the HTTPS relay with trusted certificate and
   per-member keys. Party chat alone has not met the transport reliability gate.
7. Measure EXP/min, kills, damage, travel, potion cost and activity on 1000 versus
   1004 for the slowest member. No fabricated rates or completion times shipped.
8. Live-test reconnect, crash restart, Stop and LD alerting across both platforms.
   Monitoring is integrated with input release and audible/desktop alerts. Native
   Linux window-manager attention behavior and actual LD interruption remain
   unverified. No LD solver is present.
9. Transactional startup update staging/version probes preserve separate settings
   and progress in tests. Production-feed upgrade/relaunch validation remains
   outstanding. Worker and broker entry points bypass startup updates.

AP: the reviewed Assassin rule is DEX target = character level, remainder LUK.
LUK allocation, exact per-point AP/stat readback, stat-window opening, cooldown
suppression and quiescent-state recovery have live Wine/WSL evidence. The DEX
button identity was observed; DEX allocation remains simulated and requires
explicit experimental opt-in. Detailed character progress stays private.

The available live game has an external Auto-MISS debugger at the user's request.
Quartet does not attach or modify it. Damage taken, free recovery sustainability
and potion cost cannot be validated from these sessions. The Go session pauses
at low HP because verified automatic recovery/potion use is not connected.

Simulation passing establishes core invariants only. A Linux CI runner establishes
native Linux packaging/tests, not a native Ubuntu/Wine live game run.
