.DEFAULT_GOAL := help
.PHONY: help setup build run picture walkthrough test lint count holdout clean install start serve tests

install: setup
start serve: run
tests: test

help: ## list the targets
	@grep -E '^[a-zA-Z_-]+:.*## ' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "  %-12s %s\n", $$1, $$2}'

PYTHON := .venv/bin/python

setup: $(PYTHON) ## fetch the crates, and into ./.venv the terminal emulator that the checks read the screen with
	cargo fetch --locked

$(PYTHON):
	uv venv --quiet .venv
	uv pip install --quiet --python $(PYTHON) pyte==0.8.2 wcwidth==0.2.13

build: ## build target/release/phorest
	cargo build --release --locked -j 2

run: build ## run phorest: alone it opens the screen, or for example make run ARGS="list --size"
	@./target/release/phorest $(ARGS)

picture: build $(PYTHON) ## draw the screen in several states into ./tmp/pictures, as SVG
	@$(PYTHON) check/picture.py $(ONLY)

walkthrough: build $(PYTHON) ## draw the pictures of WALKTHROUGH.md and the films of the README again, or only ONLY=film
	@$(PYTHON) docs/walkthrough/render.py $(ONLY)

test: build $(PYTHON) ## run the checks in check/, or only the matching ones: make test ONLY=busy
	@$(PYTHON) check/run.py $(ONLY)

holdout: build $(PYTHON) ## run the checks in holdout/, which are written apart from the code
	@$(PYTHON) holdout/run.py

lint: ## formatting, clippy, and the list of what may not be borrowed
	@for n in $$(grep '^- \*\*' FORBIDDEN.md | grep -o '`[^`]*`' | tr -d '`' | sed 's/\*/.*/'); do \
		if grep -x "name = \"$$n\"" Cargo.lock; then echo "FORBIDDEN.md does not allow this crate"; exit 1; fi; done
	cargo fmt --check
	cargo clippy --release --locked -j 2 -- -D warnings

clean: ## remove what was built, but not ./tmp or ./.venv
	@cargo clean --quiet

count: ## commits to the product, to its checks and to records
	@git log --format=%x00 --name-only | awk 'BEGIN { RS = "\0" } NF { \
		p = c = r = 0; \
		for (i = 1; i <= NF; i++) if ($$i ~ /^(src\/|Cargo\.)/) p = 1; else if ($$i ~ /^(check|holdout)\//) c = 1; else r = 1; \
		product += p; checks += c; records += r; all++ } \
		END { printf "%d commits without merges: product %d, checks %d, records %d. One that touches two counts in both.\n", all, product, checks, records }'
