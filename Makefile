BLOOD_VERSION := 0.0.28
BLOOD ?= $(if $(wildcard build/toolchain/bin/blood),$(CURDIR)/build/toolchain/bin/blood,blood)
PYTHON ?= python3
NODE ?= node
TSC ?= tsc
export PATH := $(CURDIR)/build/toolchain/bin:$(PATH)
.PHONY: build bootstrap check test demo probes benchmark sanitize

build:
	sh scripts/build-native.sh "$(BLOOD)" blooddb

bootstrap:
	sh scripts/bootstrap.sh
	$(CURDIR)/build/toolchain/bin/blood --version | grep -F "$(BLOOD_VERSION)"
	$(CURDIR)/build/toolchain/bin/blood pkg fetch

check:
	$(BLOOD) check
	$(BLOOD) lint

test: check build
	$(BLOOD) test --engine native
	$(PYTHON) -m unittest discover -s tests
	@set -e; for seed in 13 42 129; do \
		$(PYTHON) reference/conformance.py --target cli --bin ./build/blooddb --diff --steps 1000 --seed $$seed; \
	done

demo: build
	./examples/demo_walkthrough.sh
	$(PYTHON) examples/agent_memory.py

.PHONY: demo-memory benchmark-memory benchmark-history benchmark-get-many benchmark-retrieval
demo-memory: build
	$(PYTHON) examples/agent_memory.py

benchmark-history: build
	$(PYTHON) benchmarks/run_history.py --compiler "$(BLOOD)"

.PHONY: benchmark-branch-space
benchmark-branch-space: build
	$(PYTHON) benchmarks/run_branch_space.py

benchmark-get-many: build
	$(PYTHON) benchmarks/run_get_many.py --compiler "$(BLOOD)"

benchmark-retrieval: build bindings
	$(PYTHON) benchmarks/run_retrieval.py

benchmark-memory: build
	$(PYTHON) benchmarks/run_memory.py --compiler "$(BLOOD)"

probes:
	$(PYTHON) research/probes/run.py

# Keep the frozen v0.1 and admission evidence intact. Re-runs go in build/.
benchmark: build
	$(PYTHON) benchmarks/run_v4.py --compiler "$(BLOOD)"

# Apple clang 17's ASan runtime may stall before main on macOS 26.
# Limit the alternate compiler to the diagnostic builds.
ifeq ($(shell uname -s),Darwin)
LLVM_PREFIX ?= /opt/homebrew/opt/llvm@22
else
LLVM_PREFIX ?= /usr
endif
sanitize:
	@test -x "$(LLVM_PREFIX)/bin/clang" || { echo "Set LLVM_PREFIX to an installed LLVM prefix" >&2; exit 1; }
	CC="$(LLVM_PREFIX)/bin/clang" PATH="$(LLVM_PREFIX)/bin:$$PATH" sh scripts/build-native.sh "$(BLOOD)" blooddb-asan --asan
	BLOODDB_BIN=build/blooddb-asan $(PYTHON) -m unittest discover -s tests -p 'test_*.py'
	sh scripts/build-native.sh "$(BLOOD)" blooddb-ubsan --ubsan
	BLOODDB_BIN=build/blooddb-ubsan $(PYTHON) -m unittest discover -s tests -p 'test_*.py'

.PHONY: bindings wasm test-bindings test-wasm test-playground test-node test-node-types test-mcp test-mcp-binary test-all

bindings:
	sh scripts/build-bindings.sh "$(BLOOD)" native

wasm:
	LLVM_PREFIX="$(LLVM_PREFIX)" sh scripts/build-bindings.sh "$(BLOOD)" memory
	$(PYTHON) scripts/playground.py

test-bindings: build bindings
	PYTHON="$(PYTHON)" sh scripts/test-bindings.sh

test-wasm: build wasm
	$(NODE) --no-warnings tests/wasm.mjs
	$(NODE) --no-warnings --test tests/playground_guides.test.mjs

# Optional browser QA. See docs/embedding.md for the pinned Playwright setup.
test-playground: test-wasm
	$(NODE) --no-warnings tests/playground.mjs

test-node: build wasm
	$(NODE) --no-warnings --test tests/node_sdk.test.mjs

test-node-types:
	$(TSC) --noEmit --strict --module NodeNext --moduleResolution NodeNext --target ES2022 --lib ES2022 tests/node_sdk.types.mts

test-mcp: test-mcp-binary
	$(PYTHON) -m unittest tests/test_mcp.py

test-mcp-binary: build bindings
	$(PYTHON) scripts/mcp_catalog.py --check
	BLOODDB_MCP_SERVER=binary $(PYTHON) -m unittest tests/test_mcp.py

# Optional Linux client check. See mcp/README.md for prerequisites.
.PHONY: test-mcp-codex
test-mcp-codex: bindings
	$(PYTHON) tests/codex_mcp.py

# Build the native and WASM adapters before Python discovery so a clean
# checkout runs both the MCP ABI and cross-backend search tests.
test-all: test-bindings test-wasm test test-node test-mcp-binary
	$(PYTHON) tests/indexed_history.py
