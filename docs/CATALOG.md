# Installed-client factual catalog

`quartet/data/world.json` contains static geometry, portals, ropes, spawn
positions, names and numeric recovery effects exported from the supported
Classic World installation. It contains 395 maps and 8994 life/spawn records.
It includes no game images, audio, executable code, character profiles, inventory,
credentials, recordings, logs or memory dumps. Shop prices are excluded;
transactions must read actual merchant quotes and limits.

The four original WZ file hashes are recorded in `sources`. `World.verify_sources`
checks the running executable's own Data directory against them before actions.
An executable fingerprint is a separate required check. Static graph edges are
candidate approaches and have to be tested by the closed-loop navigator. This
catalog does not prove the beginner route, job conversations or hunting results.

The extractor starts with an empty catalog. No map names, item effects, prices
or requirements are inherited from an old controller catalog. Names with invalid
Unicode encoding are marked `unsupported_encoding` and displayed as Unknown
with their ID. Those labels must never authorize an automatic sale.

To rebuild, install the MIT-licensed `libwz` tool separately, then run:

```
node tools/extract_world.mjs --module /path/to/libwz/dist/index.js --data /path/to/the/running/game/appdata/Data --output quartet/data/world.json
```

The tested parser is libwz 0.1.1, Copyright (c) 2021-present Toyobayashi, MIT
License. It is used as an external extraction tool; its code is not vendored
in this project. Raw WZ files remain private and are never included in packages.
`tools/snapshot_data.py` can make hash-checked private copies if the parser cannot
open a network/UNC game directory. It must not copy those files into the source
catalog directory.
