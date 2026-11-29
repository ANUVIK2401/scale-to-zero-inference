"""Smoke test: every tool module imports."""

import importlib

import pytest


@pytest.mark.parametrize("name", ["measure_cold_start", "load_test", "chaos", "analyze"])
def test_module_imports(name: str) -> None:
    assert importlib.import_module(name).__doc__
