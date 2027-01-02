# Snapshot Parquet export

```sh
blooddb export notes.bdb --format parquet --snapshot baseline > notes.parquet
blooddb export notes.bdb --format parquet --branch draft --prefix docs/ --at 500 > draft.parquet
```

Choose one of `--branch`, `--snapshot` or `--commit`. The default is the active branch. A positive `--at` sets a revision ceiling within that tip's first-parent history. The global latest revision and retention floor apply. The selected view stays locked throughout the export. An empty view still produces a valid file with schema and metadata.

The stream contains one row per live document, ordered by UTF-8 ID. Tombstones, graph edges and vector records are omitted. Use `dump` to preserve the entire database. Parquet requires Format 2 and rejects `--all-revisions`. Redirect stdout to a fresh file separate from the source database. Discard partial output on any error.

| Column | Parquet logical value |
| --- | --- |
| `id` | Required UTF-8 string |
| `rev` | Required unsigned 64-bit visible revision |
| `type` | Required string, one of `json`, `text`, `bytes` |
| `doc` | Nullable JSON with original spelling |
| `text` | Nullable UTF-8 string |
| `bytes` | Nullable binary without Base64 encoding |

Exactly one payload is present, including for empty strings and empty blobs. Footer keys include `blooddb.commit`, `blooddb.rev` (ceiling) and `blooddb.prefix`. A named selector adds `blooddb.branch` or `blooddb.snapshot`. A commit-only selector has no implied branch. Repeated [`--where` predicates](query-engine.md#filtering-by-metadata) keep only matching JSON documents and add `blooddb.where`, a JSON array of the expressions.

The [exporter](../src/parquet_export.blood) walks verified pages and merges the sorted pending tail (at most 512 entries). The pure-Blood writer streams uncompressed groups of at most 512 rows and 2 MiB of payload. A larger document occupies a separate group, subject to the 16 MiB document limit. The writer retains group metadata up to its footer limit. Embedded hosts capture stdout and need room for the entire result. Use the CLI for streaming large exports.

[Round-trip tests](../tests/test_parquet.py) use PyArrow when available. Run `PYTHONPATH=tests python3 -m unittest tests/test_parquet.py` after building the CLI.
