# ADR-004: Pure Codec Layer Isolated from File/Clock Effects

**Accepted.** Effect substitution and compile-fail cases verified in [Stage B](../../research/blood-capabilities.md).
**Date:** 2026-12-13  

## Context
One of Blood's headline claimed features is typed effects (`needs { Fs, Clock }` / `fails`) allowing pure logic to be statically isolated from I/O and enabling in-memory effect handlers (`MemFs`, `FixedClock`) for deterministic fault injection. Even if Blood's effect system has initial rough edges at launch, separating pure serialization/validation from filesystem side effects is sound storage engineering.

## Decision
Enforce a hard architectural boundary between:
- **`codec` (Pure):** Encodes/decodes file headers and record frames, enforces size/bounds checks, validates JSON structure and UTF-8, and computes/verifies checksums on byte slices — declaring **zero** I/O or clock effects.
- **`storage` (Effectful):** Owns all file handles, seeks, writes, syncs, and OS error translation behind a single replaceable `Fs` boundary.

If Stage B confirms Blood typed effects support custom `Fs` handlers:
- Add compile-fail evidence that `codec` cannot invoke `Fs` or `Net`.
- Build deterministic in-memory fault-injection tests (short writes, `EIO` mid-frame, `EIO` on sync, crash before flush) running in milliseconds without temporary files.

If Stage B shows custom `Fs` handlers are `PARTIAL` or `UNAVAILABLE`:
- Keep the exact same module separation via explicit trait/interface abstraction and test fault injection via synthetic corrupted byte buffers + temp-dir process-kill harnesses.

## Consequences
- **Positive:** Directly tests and showcases Blood's unique engineering proposition if available, while remaining 100% clean and portable even if Blood's effect handlers have early limitations.
- **Negative:** Slight extra boilerplate at the codec/storage boundary — negligible compared to testability and safety gains.
