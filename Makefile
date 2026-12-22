BLOOD ?= $(if $(wildcard build/toolchain/bin/blood),$(CURDIR)/build/toolchain/bin/blood,blood)
PYTHON ?= python3
export PATH := $(CURDIR)/build/toolchain/bin:$(PATH)
.PHONY: build bootstrap check test demo probes benchmark sanitize

build:
	sh scripts/build-native.sh "$(BLOOD)" blooddb

bootstrap:
	sh scripts/bootstrap-macos.sh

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

probes:
	$(PYTHON) research/probes/run.py

benchmark: build
	$(PYTHON) benchmarks/run_native.py
	$(PYTHON) benchmarks/summarize_native.py

# Apple clang 17's ASan runtime may stall before main on macOS 26.
# Limit the alternate compiler to the diagnostic builds.
LLVM_PREFIX ?= /opt/homebrew/opt/llvm@22
sanitize:
	@test -x "$(LLVM_PREFIX)/bin/clang" || { echo "Set LLVM_PREFIX to the installed LLVM 22 prefix" >&2; exit 1; }
	CC="$(LLVM_PREFIX)/bin/clang" PATH="$(LLVM_PREFIX)/bin:$$PATH" sh scripts/build-native.sh "$(BLOOD)" blooddb-asan --asan
	BLOODDB_BIN=build/blooddb-asan $(PYTHON) -m unittest discover -s tests -p test_cli.py
	sh scripts/build-native.sh "$(BLOOD)" blooddb-ubsan --ubsan
	BLOODDB_BIN=build/blooddb-ubsan $(PYTHON) -m unittest discover -s tests -p test_cli.py
