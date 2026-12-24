.DEFAULT_GOAL := help
.PHONY: help setup build run test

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
