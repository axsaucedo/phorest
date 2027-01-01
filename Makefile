.DEFAULT_GOAL := help
.PHONY: help setup build run picture walkthrough test test-all lint count holdout clean install start serve tests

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

# test-all is every check of check/ and holdout/, JOBS at a time: first check/, then holdout/ in one part for each command, and last and alone the
# check that measures time. What a part printed is in tmp/all/PART.log. Not in it: make picture and make walkthrough, which draw and judge nothing.
JOBS ?= 4
LONG := remove screen land list
WORDS := $(LONG) $(filter-out $(LONG),$(shell sed -n 's/^@check."\([a-z-]*\)".*/\1/p' holdout/*.py | sort -u))
PARTS := check $(WORDS:%=holdout-%) timed
all-check: RUN = TIMED=0 JOBS=$(JOBS) $(PYTHON) check/run.py
all-timed: RUN = TIMED=1 $(PYTHON) check/run.py
all-holdout-%: RUN = $(PYTHON) holdout/run.py $(@:all-holdout-%=%)
# How many there are, asked apart from the runs: the marks in check/, and what the files of holdout/ register.
THERE = $$(( $$(cat check/*.py | grep -c '^@check(') + $$($(PYTHON) -B -c 'import pathlib, sys; sys.path.insert(0, "holdout"); import lib; \
	  [__import__(f.stem) for f in pathlib.Path("holdout").glob("*.py") if f.stem != "run"]; print(len(lib.CHECKS))') ))

# Inside a run of ph heavy, what judges time waits until nothing else runs on this Mac. Anywhere else it just runs.
BY_ITSELF := $(if $(HEAVY_HELD),env HEAVY_SUITE=1 ph heavy)
test-all: build $(PYTHON) ## every check there is, those of the holdout too, and how many passed: before a merge
	@for tool in git lsof du zsh; do command -v $$tool > /dev/null || { echo "make test-all needs $$tool, which is not on this machine"; exit 1; }; done
	@mkdir -p tmp/all && for p in $(PARTS); do echo none > tmp/all/$$p.code; : > tmp/all/$$p.log; done
	@$(MAKE) --no-print-directory all-check || true
	@$(MAKE) --no-print-directory -k -j $(JOBS) $(WORDS:%=all-holdout-%) || true
	@$(BY_ITSELF) $(MAKE) --no-print-directory all-timed || true
	@cat $(PARTS:%=tmp/all/%.log) | awk -v all=$(THERE) -v bad="$$(cat $(PARTS:%=tmp/all/%.code) | grep -vcx 0)" ' \
	  /^[0-9]+ were red beside the others/ { beside = $$1 } \
	  /^[0-9]+ checks, [0-9]+ failed/ { ok += $$1 - $$3; red += $$3; if (beside) alone += beside - $$3; beside = 0 } \
	  /^commands: / { for (i = 2; i <= NF; i++) { if ($$i == "passed") ok += $$(i - 1); if ($$i ~ /^failed/) red += $$(i - 1) } } \
	  END { none = all - ok - red; printf "test-all: %d of %d checks passed, %d of them only alone, %d failed, %d did not run\n", ok, all, alone, red, none; exit bad != 0 || none != 0 || !all }'

.PHONY: $(PARTS:%=all-%)
$(PARTS:%=all-%):
	@log=tmp/all/$(@:all-%=%).log; begun=$$(date +%s); $(RUN) > $$log 2>&1; code=$$?; echo $$code > $${log%.log}.code; \
	echo "$(@:all-%=%): exit code $$code, $$(($$(date +%s) - begun)) s"; [ $$code = 0 ] || { grep -E -A4 '^(FAIL|BROKEN CHECK|failed:|Traceback)' $$log; false; }

# ruff reads the Python of the project, and not holdout/, which somebody else writes.
lint: ## formatting, clippy, ruff, and the list of what may not be borrowed
	@command -v ruff > /dev/null || { echo "make lint needs ruff, which reads the Python"; exit 1; }
	@ruff check --quiet --isolated --no-cache --select F,E9 check docs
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
