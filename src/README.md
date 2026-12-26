# BloodDB source map

Run `make build` from the project root using Blood 0.0.23. The executable is `build/blooddb`. Product code is Blood. The [bindings](../bindings/blood/) adapt the same command implementation to native C callers and WebAssembly. Python and JavaScript provide host adapters and tests.

## Storage

| Layer | Files | Responsibility |
| --- | --- | --- |
| Pure decoding | [codec](codec.blood), [format2](format2.blood), [document](document.blood) | Little-endian frames, CRC32C, slot and seal decoding, ID and strict JSON validation |
| Files | [storage](storage.blood), [files](files.blood) | Windowed reads, short I/O, locking with optional busy timeout, sync and file creation |
| Primary and secondary indexes | [pages](pages.blood), [scalar](scalar.blood) | Checked 4 KiB pages, path copying, prefix scans and top-level JSON equality |
| Open and read | [open2](open2.blood), [query](query.blood) | Header, latest roots, bounded edit overlay, typed reads and selected first-parent history |
| Write | [transaction](transaction.blood), [stream2](stream2.blood) | Stage changes, build pages, publish with a linear permit, batch and grouped import |
| Recovery | [replay2](replay2.blood), [recovery2](recovery2.blood), [archive](archive.blood), [compact](compact.blood) | Deterministic replay, verification, repair, migration and retention |
| Format 1 compatibility | [index](index.blood), [api](api.blood), [streams](streams.blood) | Original RAM index, operations, whole-file validation and shared JSONL parsing |

## Views and adapters

- [graph](graph.blood), [diff](diff.blood), [merge](merge.blood) and [merge_json](merge_json.blood) traverse commits, compare visible data and reconcile two histories.
- [get_many](get_many.blood) pins multiple branch heads for ordered point reads. [search](search.blood) scores document tokens with BM25 and optionally fuses exact cosine ranks.
- [memory](memory.blood), [memory_cli](memory_cli.blood), [vector](vector.blood) and [vector_math](vector_math.blood) encode reserved keys, validate packed embeddings, traverse edges and score candidates.
- [main](main.blood), [cli2](cli2.blood), [session_cmd](session_cmd.blood) and [output](output.blood) dispatch commands, route old formats and format replies. Session commands reuse a verified view only while the locked file identity and publication slot still match.
- Native tests live next to their modules. [FaultFs](fault_tests.blood) and [publication tests](publication_tests.blood) exercise production code on SimDisk. [External tests](../tests/) run compiled artifacts. The [oracle](../reference/model.py) is only a comparison target.
