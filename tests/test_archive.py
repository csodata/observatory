import json
import zipfile
from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

from csodata.cli import app
from csodata.export import archive
from csodata.export.archive import build_archive, deposit_to_zenodo, zenodo_metadata


def _site(request: httpx.Request) -> httpx.Response:
    name = request.url.path.split("/data/", 1)[1]
    if name == "summary_stats.json":
        return httpx.Response(200, json={"dataset_version": "20270101T0000Z-abc1234", "companies": [{"company": "x_water"}]})
    if name in ("uk_outfalls.geojson", "history/x_water.json"):
        return httpx.Response(200, content=b"{}")
    return httpx.Response(404)


def test_build_archive_zips_served_files(tmp_path: Path) -> None:
    with httpx.Client(transport=httpx.MockTransport(_site)) as client:
        res = build_archive("https://example.test/data", "2027-01", tmp_path, client)
    assert res.dataset_version == "20270101T0000Z-abc1234"
    assert set(res.files) == {"summary_stats.json", "uk_outfalls.geojson", "history/x_water.json"}
    names = zipfile.ZipFile(res.zip_path).namelist()
    assert "csodata-data-2027-01/README.txt" in names
    assert "csodata-data-2027-01/history/x_water.json" in names
    readme = zipfile.ZipFile(res.zip_path).read("csodata-data-2027-01/README.txt").decode()
    assert archive.DATA_LICENCE_URL in readme


def test_metadata_uses_citation_authors() -> None:
    meta = zenodo_metadata(
        "2027-01",
        "v1",
        {"authors": [{"family-names": "Ford", "given-names": "Alex T.", "affiliation": "Uni"}], "license": "MIT"},
    )["metadata"]
    assert meta["creators"] == [{"name": "Ford, Alex T.", "affiliation": "Uni"}]
    assert meta["upload_type"] == "dataset" and meta["license"] == "cc-by-sa-4.0"


def test_new_version_replaces_inherited_files(tmp_path: Path) -> None:
    calls: list[tuple[str, str]] = []
    api = "https://zenodo.test/api"

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, str(request.url)))
        url = str(request.url)
        if url.endswith("/depositions/10/actions/newversion"):
            return httpx.Response(201, json={"links": {"latest_draft": f"{api}/deposit/depositions/11"}})
        if request.method == "GET" and url.endswith("/depositions/11"):
            return httpx.Response(200, json={"id": 11, "files": [{"id": "old"}], "links": {"bucket": "https://zenodo.test/b/1"}})
        if url.endswith("/actions/publish"):
            return httpx.Response(202, json={"id": 11, "doi": "10.5281/zenodo.11", "conceptdoi": "10.5281/zenodo.9"})
        return httpx.Response(200, json={})

    zip_path = tmp_path / "a.zip"
    zip_path.write_bytes(b"zip")
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        rec = deposit_to_zenodo(zip_path, {"metadata": {}}, "t", "10", client, api=api)
    assert rec["doi"] == "10.5281/zenodo.11"
    assert ("DELETE", f"{api}/deposit/depositions/11/files/old") in calls
    assert ("PUT", "https://zenodo.test/b/1/a.zip") in calls
    assert json.dumps(rec)


@pytest.mark.parametrize(("confirmed", "deposits"), [("", 0), ("true", 1)])
def test_zenodo_is_held_until_licences_confirmed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, confirmed: str, deposits: int
) -> None:
    calls: list[str] = []

    def fake_build(url: str, month: str, out_dir: Path, client: httpx.Client) -> archive.ArchiveResult:
        out_dir.mkdir(parents=True, exist_ok=True)
        return archive.ArchiveResult(out_dir / "a.zip", "v1", ["a.json"])

    def fake_deposit(*args: object, **kwargs: object) -> dict[str, str]:
        calls.append("deposit")
        return {"id": "1", "doi": "10.5281/zenodo.1", "conceptdoi": "10.5281/zenodo.0"}

    monkeypatch.setattr(archive, "build_archive", fake_build)
    monkeypatch.setattr(archive, "deposit_to_zenodo", fake_deposit)
    monkeypatch.setenv("ZENODO_TOKEN", "t")
    monkeypatch.setenv("DATA_LICENCES_CONFIRMED", confirmed)
    args = ["archive-release", "--out-dir", str(tmp_path), "--latest-file", str(tmp_path / "z.json"), "--month", "2027-01"]
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 0, result.output
    assert len(calls) == deposits
    assert archive.DATA_LICENCE_URL in (tmp_path / "RELEASE_NOTES.md").read_text(encoding="utf-8")
