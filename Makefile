.DEFAULT_GOAL := help
.PHONY: help setup build run test lint count holdout

help: ## list the targets
	@grep -E '^[a-zA-Z_-]+:.*## ' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "  %-12s %s\n", $$1, $$2}'

setup: ## fetch the crates
	cargo fetch --locked

build: ## build target/release/wtt
	cargo build --release --locked -j 2

run: build ## run wtt, for example make run ARGS="list --size"
	@./target/release/wtt $(ARGS)

test: build ## run the checks in check/, or only the matching ones: make test ONLY=busy
	@python3 check/run.py $(ONLY)

holdout: build ## run the checks that the builder does not see
	@python3 holdout/run.py

lint: ## formatting, clippy, and the list of what may not be borrowed
	@for n in $$(grep '^- \*\*' FORBIDDEN.md | grep -o '`[^`]*`' | tr -d '`' | sed 's/\*/.*/'); do \
		if grep -x "name = \"$$n\"" Cargo.lock; then echo "FORBIDDEN.md does not allow this crate"; exit 1; fi; done
	cargo fmt --check
	cargo clippy --release --locked -j 2 -- -D warnings

count: ## commits to the product, to its checks and to records
	@git log --format=%x00 --name-only | awk 'BEGIN { RS = "\0" } NF { \
		p = c = r = 0; \
		for (i = 1; i <= NF; i++) if ($$i ~ /^(src\/|Cargo\.)/) p = 1; else if ($$i ~ /^(check|holdout)\//) c = 1; else r = 1; \
		product += p; checks += c; records += r; all++ } \
		END { printf "%d commits without merges: product %d, checks %d, records %d. One that touches two counts in both.\n", all, product, checks, records }'
