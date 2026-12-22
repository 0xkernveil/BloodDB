BLOOD ?= $(if $(wildcard build/toolchain/bin/blood),$(CURDIR)/build/toolchain/bin/blood,blood)
PYTHON ?= python3
export PATH := $(CURDIR)/build/toolchain/bin:$(PATH)
.PHONY: build bootstrap check test demo probes benchmark

build:
	@mkdir -p build
	$(BLOOD) build -o build/blooddb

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
