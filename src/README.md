# BloodDB v0.1 source

Build with Blood 0.0.19 from the project root using `make build`. The output is `build/blooddb`.

- [codec](codec.blood) handles pure little-endian v0 encoding, CRC32C and bounds checks.
- [document](document.blood) validates strict JSON, decoded duplicate keys, numeric bounds and import IDs.
- [storage](storage.blood) reads windows, validates full logs and writes at the checked logical end. [files](files.blood) owns creation, locking and prefix recovery.
- [index](index.blood) holds only per-key heads, revision and end offset. Each open uses a fresh random map key.
- [api](api.blood) implements document operations including historical resolution and append-only restore.
- [main](main.blood), [streams](streams.blood) and [output](output.blood) handle command parsing, JSONL and output.
- [fault tests](fault_tests.blood) exercise real storage functions on SimDisk via substitutable filesystem layers.

There is no C or SQLite dependency in the database. The native SQLite comparison is confined to the benchmark directory.
