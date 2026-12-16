# Original controller reuse

The project owner explicitly authorized inspection, reuse and publication of
relevant original-controller code for this separate application. No LICENSE
file was found in the inspected original repository. That authorization is the
basis for these ports; this document does not invent a third-party license.

`quartet/owner/owner-source.json` records the original relative source paths,
SHA-256 hashes, selected methods and exclusions. `tools/import_owner_engine.py`
reads the original without importing or launching it, selects named algorithms
using Python's AST, changes local imports to package-relative imports, and checks
the source hashes again afterward. Formatting changes result from AST output.

The reused algorithms cover foothold graph routing, patrol regions, chase and
attack timing, jump launch and landing, ropes, drops, failed-route cooldowns,
and geometry matching. `quartet/owner_runtime.py` supplies this application's
read-only observations and serialized normal-input broker. Geometry caches use
this application's settings directory. The original application's publisher,
updater, input workers, memory writers, profiles, learned routes and logs are
excluded. The standalone process does not depend on the original checkout.

Wine keyboard receiver discovery and normal window-addressed keyboard events
also reuse `background_input.py`. The serialized standalone broker retains its
foreground checks, short leases and key release on EOF. No debugger or injected
input transport is used by Maple Quartet.

Only Beginner basic combat is enabled in this adapter. Requested first-job
class skills and full progression are not yet validated or enabled. A port and
passing simulation tests alone do not establish live support.

The repository's MIT notice describes newly authored Maple Quartet code. The
ported owner's files retain the provenance and authorization described here;
no broader relicensing claim is made for those files.
