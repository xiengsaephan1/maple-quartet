# Automatic AP allocation

`quartet.ap` implements an explicitly reviewed, character-bound Assassin rule:
raise base DEX to character level, then put remaining AP into LUK. Existing DEX
above the target is preserved. STR, INT, HP, MP and SP cannot be selected by this
rule. The private database stores the rule independently of progression;
replacing it requires explicit migration.

Every point is a separate durable journal request. The adapter verifies the
stat window's types and dimensions, hovers the candidate control without
clicking, checks that the actual hovered enabled button belongs to that window
and has the intended control ID, and rechecks character identity and stats.
Only then does it send one ordinary mouse click. It checks AP decreasing by
one, the intended stat increasing by one, and all other recorded stats staying
unchanged before continuing.

The installed client's AP request handler checks a shared action lock and a
500 ms cooldown. The adapter reads that lock and waits for a stable idle state
past the cooldown. A lost acknowledgement is reconciled against the stat
readback. An unchanged outcome can be marked unapplied only after checking the
client has no pending request and remains quiescent with exact unchanged stats.
The original request stays in the journal; it is never dispatched again.
Incoherent, changed or still-pending outcomes stop allocation.

Live validation under Wine/WSL verified LUK allocations, point-by-point stat/AP
readback, cooldown suppression, reconciliation and completion at zero AP.
DEX control identity was observed without clicking it; the DEX-then-LUK branch
has simulation coverage and awaits a live character below its configured DEX
target. Native Windows and native Ubuntu gameplay validation remain pending.
Opening the stat window through the configured key was also verified live.
The current adapter requires the observed 1366x768 layout and the stat window
in the tested position. Unsupported layouts refuse allocation.

This module is not yet connected to a complete four-account leveling session.
Its existence does not make the full level 1–10 milestone complete. Private AP
journals, build bindings and character snapshots are excluded from releases.
