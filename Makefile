SHELL := /bin/bash
.DEFAULT_GOAL := test

.PHONY: build test fmt fmt-check lint cargo-test pytest up-compose down-compose

build:
	cargo build --workspace

fmt:
	cargo fmt --all

fmt-check:
	cargo fmt --all -- --check

lint:
	cargo clippy --workspace --all-targets -- -D warnings

cargo-test:
	cargo test --workspace

pytest:
	cd tools && uv run pytest -q

test: fmt-check lint cargo-test pytest

up-compose:
	docker compose up -d --build

down-compose:
	docker compose down
