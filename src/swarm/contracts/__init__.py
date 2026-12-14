"""Shared contract suites, one per module type. Every module that declares a type must pass its suite."""

from pathlib import Path

SUITES_DIR = Path(__file__).parent


def suite_for(module_type: str) -> Path:
    return SUITES_DIR / f"test_{module_type}.py"
