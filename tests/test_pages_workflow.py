"""Checks on the site build that would otherwise fail without a message."""

from __future__ import annotations

from pathlib import Path

import yaml

from csodata.ingest.bathing_waters import BATHING_WATER_LISTS

WORKFLOW = Path(__file__).parents[1] / ".github" / "workflows" / "pages.yml"


def _steps() -> list[dict]:
    jobs = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]
    return jobs["build-and-deploy"]["steps"]


def test_every_saved_cache_is_restored_from_the_same_paths() -> None:
    """A cache is found only by the exact list of paths it was saved with."""
    restored: dict[str, str] = {}
    saved: list[str] = []
    for step in _steps():
        uses, options = step.get("uses", ""), step.get("with", {})
        if uses.startswith("actions/cache/restore@"):
            restored[options["path"]] = options["restore-keys"].strip()
        elif uses.startswith("actions/cache/save@"):
            assert options["path"] in restored, f"{step['name']}: no restore step has these paths"
            saved.append(options["path"])
            # Keys named by an earlier step cannot be checked here.
            if "steps." not in options["key"]:
                assert options["key"].startswith(restored[options["path"]])
    assert sorted(saved) == sorted(restored)


def test_grades_are_synced_after_the_models_and_cannot_stop_the_build() -> None:
    script = next(s["run"] for s in _steps() if "csodata export-web" in s.get("run", ""))
    commands = [line for line in script.replace("\\\n", " ").splitlines() if "csodata" in line]
    names = [c.split("csodata ", 1)[1].split()[0] for c in commands if "uv run csodata" in c]
    sync = names.index("sync-protected-waters")
    assert names.index("sync-rivers") < names.index("model-transport") < sync
    assert sync < names.index("export-web")
    assert "--max-age-hours 24" in commands[sync] and "|| echo \"::warning" in commands[sync]


def test_every_bathing_water_list_is_cached() -> None:
    cached = " ".join(s["with"]["path"] for s in _steps() if "actions/cache/save@" in s.get("uses", ""))
    keys = " ".join(s["with"]["key"] for s in _steps() if "actions/cache/save@" in s.get("uses", ""))
    for lst in BATHING_WATER_LISTS:
        assert f"data/cache/{lst.file}" in cached and f"data/cache/{lst.file}" in keys
def test_a_failed_coastal_study_is_not_hidden() -> None:
    script = next(s["run"] for s in _steps() if "csodata coastal-study" in s.get("run", ""))
    line = next(x for x in script.replace("\\\n", " ").splitlines() if "csodata coastal-study" in x)
    assert '|| echo "::warning' in line
