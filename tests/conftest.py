"""Shared fixtures. All data is the fictional synthetic dataset; no network is used."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from compliance_investigator.service import Workspace
from compliance_investigator.synthetic import write_dataset

FIXED_TIME = "2026-01-15T09:00:00+00:00"


@pytest.fixture(scope="session")
def synthetic_dir(tmp_path_factory) -> Path:
    d = tmp_path_factory.mktemp("synthetic")
    write_dataset(d)
    return d


@pytest.fixture(scope="session")
def loaded_ws(tmp_path_factory, synthetic_dir):
    """A workspace with the whole synthetic dataset ingested. Treat as read-only."""
    ws = Workspace(tmp_path_factory.mktemp("ws_shared"))
    reports = ws.ingest_manifest(synthetic_dir / "manifest.json")
    assert all(r.status == "IMPORTED" for r in reports), [r.render() for r in reports if r.status != "IMPORTED"]
    ws.engine.clock = lambda: FIXED_TIME
    yield ws
    ws.close()


@pytest.fixture
def fresh_ws(tmp_path):
    ws = Workspace(tmp_path / "ws")
    yield ws
    ws.close()


@pytest.fixture
def data_copy(tmp_path, synthetic_dir) -> Path:
    d = tmp_path / "data"
    shutil.copytree(synthetic_dir, d)
    return d
