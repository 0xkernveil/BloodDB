# BloodDB v0.5.0 draft · Agent & Cross-Platform Breakout

**Unreleased.** An agent can now fork a private database, propose a change and apply it only while both reviewed branch heads still match. The CLI, C ABI and WASM module all use the same Blood storage sources. The file format and sync policy are unchanged.

## Try it

- **[MCP](../mcp/README.md)** · Run `make build bindings` after bootstrap. Connect OpenCode, Claude Code, Codex or Cursor to a private `.bdb` file. The Python standard-library server offers 19 tools over newline-delimited stdio. It prefers the C ABI, selects the CLI at startup if needed and never replays an uncertain write.
- **[Playground](embedding.md#offline-playground)** · Run `make wasm` and open `site/index.html`. Drop a rogue branch or merge just its useful edit, restore an earlier key revision, or compare exact cosine search and graph links after an atomic change. The self-contained HTML works without a server.
- **[Node.js and TypeScript](../bindings/node/README.md)** · Use `openCli(path)` for a local file or `await openWasm()` for an in-memory image. The checkout-local ESM module ships declarations and needs no npm dependencies. WASM accepts literal keys and branches named `--file` while still rejecting file input.
- **[Hosts and automation](platforms.md)** · One installer pins Blood 0.0.19 for Apple Silicon and two Linux architectures. CI targets all three natively. A separate workflow can publish the tested HTML from `main`. The [updated agent skill](../skills/blooddb/SKILL.md) covers the review and recovery workflows.

## Local verification

Checked on macOS 26.6.2 arm64, APFS, with Blood `0.0.19 (#54f5e63e, store vintage #c0ae8ad1)`, Python 3.14.5 and Node 22.22.3. All test data was synthetic.

| Check | Result |
| --- | --- |
| `make bootstrap` and `make test-all` | Passed including a clean Git archive. Zero lint findings, 17 native tests, 90 Python tests including MCP, 3,000 differential operations and 25,583 indexed-history revisions. Both C linkage modes and 20 rounds of eight competing writers passed. |
| `python3 -m unittest tests/test_mcp.py` | 15 passed on both Python 3.9.6 and 3.14.5. Includes real subprocesses, both backends, stale source and target commits, lost responses and rollback. |
| [Official TypeScript MCP clients](https://github.com/modelcontextprotocol/typescript-sdk) | One-off interoperability checks passed with `@modelcontextprotocol/sdk` 1.32.3 and `@modelcontextprotocol/client` 2.6.0 in default, automatic and pinned 2026-07-28 modes. All 19 input schemas compiled with strict Ajv. The four documented client commands completed a handshake and listed tools. |
| `make test-wasm` | Native interchange, 500 lookups and six page checks passed. Node exercised the bundled module with simulated controls and real WASM. The offline and Pages outputs matched byte for byte. |
| `node --test tests/node_sdk.test.mjs` | 12 passed. Strict NodeNext declaration checks passed with TypeScript 5.9.3. |
| `make sanitize` | 90 Python tests passed with each diagnostic CLI. The native MCP library is a separate build. Blood 0.0.19 limits UBSan instrumentation to C and Objective-C sources. |
| Linux and workflows | Both release archives matched the published sums. CLI, shared and static libraries and C clients cross-linked as x86_64 and ARM64 ELF. Both workflow files passed `actionlint` 1.7.12. |

### Review follow-up

After the initial checks above, `make test-all` passed again on macOS arm64 with 96 Python tests and 14 Node SDK tests. The 21 MCP tests passed separately on Python 3.9.6 and 3.14.5. They cover lossless number handling on both backends and negotiation away from MCP 2025-03-26. The Node tests exercise a source write between diff and preview on CLI and WASM. `make test-node-types` passed with TypeScript 6.0.3 and only the ES2022 library.

## Before publishing

1. Confirm the three hosted CI results, including actual Linux execution. Cross-linking alone cannot validate runtime locking, file sync or crash recovery.
2. Check both themes and mobile layout in a browser, then smoke-test the four agent applications. These checks are still open. To deploy, enable **Settings → Pages → GitHub Actions** and review the Pages run.
3. Choose release versions and packaging. The MCP and private Node modules identify as `0.5.0-dev`. No tag, npm package or public page was issued during this validation.

Files and history remain plaintext. Use a trusted directory, authorize each write and keep independent backups. WASM data is ephemeral until exported. Physical power-loss durability remains unverified. See the [security model](security-model.md) and [previous validation records](validation.md).
