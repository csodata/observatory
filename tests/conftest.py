"""Shared test setup."""

from __future__ import annotations

from pathlib import Path

import pytest

from csodata.ingest import bathing_waters


@pytest.fixture(autouse=True)
def no_packaged_bathing_waters(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Tests see only the waters they set up. Returns the real folder, to put back where wanted."""
    real = bathing_waters.PACKAGED_DIR
    monkeypatch.setattr(bathing_waters, "PACKAGED_DIR", tmp_path / "nothing-packaged")
    return real
