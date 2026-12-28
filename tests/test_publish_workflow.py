from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import Any

import yaml

from recon_diff import __version__

ROOT = Path(__file__).resolve().parents[1]


def _publish_workflow() -> dict[str, Any]:
    payload = yaml.safe_load(
        (ROOT / ".github" / "workflows" / "publish.yml").read_text(encoding="utf-8")
    )
    assert isinstance(payload, dict)
    return payload


def _triggers(workflow: dict[str, Any]) -> Any:
    return workflow.get("on", workflow.get(True))


def test_publish_workflow_triggers_on_release_and_manual_dispatch() -> None:
    workflow = _publish_workflow()

    assert workflow["name"] == "publish-pypi"
    triggers = _triggers(workflow)
    assert triggers["release"] == {"types": ["published"]}
    tag_input = triggers["workflow_dispatch"]["inputs"]["tag"]
    assert tag_input["required"] is True
    assert tag_input["type"] == "string"
    assert workflow["permissions"] == {"contents": "read"}
    concurrency = workflow["concurrency"]
    assert concurrency["cancel-in-progress"] is False
    assert "inputs.tag" in concurrency["group"]
    assert "github.event.release.tag_name" in concurrency["group"]


def test_publish_workflow_build_job_checks_tag_and_artifacts() -> None:
    workflow = _publish_workflow()
    build = workflow["jobs"]["build"]

    assert build["runs-on"] == "ubuntu-latest"
    assert build["timeout-minutes"] == 10
    checkout = next(step for step in build["steps"] if step.get("uses") == "actions/checkout@v4")
    assert "inputs.tag" in checkout["with"]["ref"]
    assert "refs/tags/{0}" in checkout["with"]["ref"]
    assert checkout["with"]["persist-credentials"] is False
    setup = next(step for step in build["steps"] if step.get("uses") == "actions/setup-python@v5")
    assert setup["with"]["python-version"] == "3.11"

    step = next(s for s in build["steps"] if s.get("name") == "Build and verify distributions")
    assert step["env"]["RELEASE_TAG"] == "${{ inputs.tag || github.event.release.tag_name }}"
    run = step["run"]
    assert 'test "$RELEASE_TAG" = "v$version"' in run
    assert "python -m build" in run
    assert "recon_diff-$version.tar.gz" in run
    assert "recon_diff-$version-py3-none-any.whl" in run
    assert '"recon-diff $version"' in run
    assert 'recon-diff" --help' in run

    upload = next(s for s in build["steps"] if s.get("uses") == "actions/upload-artifact@v4")
    assert upload["with"]["name"] == "dist"
    assert upload["with"]["path"] == "dist/recon_diff-*"
    assert upload["with"]["if-no-files-found"] == "error"


def test_publish_workflow_publish_job_uses_trusted_publishing_and_release_assets() -> None:
    workflow = _publish_workflow()
    publish = workflow["jobs"]["publish"]

    assert publish["needs"] == "build"
    assert publish["environment"] == {
        "name": "pypi",
        "url": "https://pypi.org/project/recon-diff/",
    }
    assert publish["permissions"] == {"id-token": "write", "contents": "write"}
    steps = publish["steps"]
    download = next(s for s in steps if s.get("uses") == "actions/download-artifact@v4")
    assert download["with"] == {"name": "dist", "path": "dist/"}
    pypi = next(s for s in steps if s.get("uses") == "pypa/gh-action-pypi-publish@release/v1")
    assert pypi["name"] == "Publish to PyPI"
    upload_release = next(
        s for s in steps if s.get("name") == "Upload distributions to the GitHub Release"
    )
    assert upload_release["env"]["GH_TOKEN"] == "${{ github.token }}"
    assert upload_release["env"]["GH_REPO"] == "${{ github.repository }}"
    assert upload_release["env"]["RELEASE_TAG"] == (
        "${{ inputs.tag || github.event.release.tag_name }}"
    )
    assert 'gh release upload "$RELEASE_TAG" dist/* --clobber' in upload_release["run"]


def test_release_metadata_is_in_sync() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    version = pyproject["project"]["version"]

    assert version == __version__ == "0.5.1"
    assert pyproject["project"]["license"] == "Apache-2.0"
    assert pyproject["project"]["requires-python"] == ">=3.11"
    assert pyproject["project"]["optional-dependencies"]["duckdb"]
    assert "/action.yml" in pyproject["tool"]["hatch"]["build"]["targets"]["sdist"]["include"]
    assert pyproject["project"]["urls"]["Homepage"] == "https://github.com/emmy470/recon-diff"

    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert re.search(
        rf"^## \[{re.escape(version)}\] - \d{{4}}-\d{{2}}-\d{{2}}$", changelog, re.MULTILINE
    )
    assert (
        f"[{version}]: https://github.com/emmy470/recon-diff/releases/tag/v{version}" in changelog
    )
    assert (
        f"[Unreleased]: https://github.com/emmy470/recon-diff/compare/v{version}...HEAD"
        in changelog
    )


def test_readmes_document_published_release_status_and_action_version() -> None:
    zh = (ROOT / "README.md").read_text(encoding="utf-8")
    en = (ROOT / "README.en.md").read_text(encoding="utf-8")

    assert f"v{__version__} 已发布" in zh
    assert f"v{__version__} is published" in en
    for text in (zh, en):
        assert "pipx install recon-diff" in text
        assert "pip install recon-diff" in text
        assert 'pip install "recon-diff[duckdb]"' in text
        assert "img.shields.io/pypi/v/recon-diff.svg" in text
        assert f"uses: emmy470/recon-diff@v{__version__}" in text
        assert "https://pypi.org/project/recon-diff/" in text
        assert f"https://github.com/emmy470/recon-diff/releases/tag/v{__version__}" in text
