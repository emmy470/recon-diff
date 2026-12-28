from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import tarfile
import tomllib
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


def _load_script(relative: str, name: str) -> ModuleType:
    path = ROOT / relative
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _workflow(name: str) -> dict[str, Any]:
    payload = yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8"))
    assert isinstance(payload, dict)
    return payload


def _triggers(workflow: dict[str, Any]) -> Any:
    return workflow.get("on", workflow.get(True))


def _step(workflow: dict[str, Any], job: str, name: str) -> dict[str, Any]:
    return next(step for step in workflow["jobs"][job]["steps"] if step.get("name") == name)


@pytest.fixture(scope="module")
def build_script() -> ModuleType:
    return _load_script("scripts/build-desktop.py", "recon_diff_build_desktop")


@pytest.fixture(scope="module")
def workflow_bash() -> str:
    if os.name == "nt":
        git = shutil.which("git")
        bash = shutil.which("bash.exe", path=str(Path(git).parents[1] / "usr/bin")) if git else None
    else:
        bash = shutil.which("bash")
    if not bash or not shutil.which("jq"):
        pytest.skip("needs Bash (Git Bash on Windows) and jq")
    return bash


class TestLogoAssets:
    def test_logo_and_icon_dimensions(self) -> None:
        logo = Image.open(ROOT / "assets" / "logo.png")
        assert logo.size == (512, 512)
        assert logo.mode == "RGBA"

        icon_png = Image.open(ROOT / "src" / "recon_diff" / "assets" / "icon.png")
        assert icon_png.size == (256, 256)
        assert icon_png.mode == "RGBA"

        for relative in ("src/recon_diff/assets/icon.ico", "packaging/recon-diff.ico"):
            icon = Image.open(ROOT / relative)
            assert icon.format == "ICO"
            assert icon.size == (256, 256)
            sizes = icon.info["sizes"]
            assert (256, 256) in sizes
            assert (16, 16) in sizes

    def test_icns_bundle_contains_retina_sizes(self) -> None:
        icns = Image.open(ROOT / "packaging" / "recon-diff.icns")
        assert icns.format == "ICNS"
        sizes = {(width, height) for width, height, _scale in icns.info["sizes"]}
        assert (512, 512) in sizes
        assert (256, 256) in sizes
        assert (16, 16) in sizes

    def test_render_mark_keeps_transparent_surround(self) -> None:
        module = _load_script("scripts/generate_logo.py", "generate_logo")
        mark = module.render_mark(48)
        assert mark.size == (48, 48)
        assert mark.mode == "RGBA"
        assert mark.getpixel((0, 0))[3] == 0
        assert mark.getpixel((47, 47))[3] == 0
        assert mark.getpixel((24, 24))[3] == 255

    def test_generator_rebuilds_every_asset_from_a_fresh_root(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        module = _load_script("scripts/generate_logo.py", "generate_logo_regenerate")
        monkeypatch.setattr(module, "ROOT", tmp_path)
        module.main()
        assert (tmp_path / "assets" / "logo.png").is_file()
        assert (tmp_path / "src" / "recon_diff" / "assets" / "icon.png").is_file()
        assert (tmp_path / "src" / "recon_diff" / "assets" / "icon.ico").is_file()
        assert (tmp_path / "packaging" / "recon-diff.ico").is_file()
        assert (tmp_path / "packaging" / "recon-diff.icns").is_file()


class TestPyInstallerSpec:
    def test_spec_is_valid_python_and_bundles_package_data(self) -> None:
        text = (ROOT / "packaging" / "recon-diff.spec").read_text(encoding="utf-8")
        compile(text, "recon-diff.spec", "exec")
        for expected in (
            "recon_diff/assets",
            "recon_diff/templates",
            "recon-diff.ico",
            "recon-diff.icns",
            "console=not gui",
            "console=False",
            "BUNDLE(",
            'bundle_identifier="io.github.emmy470.recon-diff"',
            "CFBundleShortVersionString",
            "NSHighResolutionCapable",
            'collect_submodules("recon_diff")',
        ):
            assert expected in text

    @pytest.mark.parametrize(
        ("relative", "module_name", "attribute"),
        [
            ("packaging/recon_diff_gui_entrypoint.py", "recon_diff.desktop", "main"),
            ("packaging/recon_diff_cli_entrypoint.py", "recon_diff.cli", "main"),
        ],
    )
    def test_entrypoint_scripts_import_and_guard_main(
        self, relative: str, module_name: str, attribute: str
    ) -> None:
        source = (ROOT / relative).read_text(encoding="utf-8")
        tree = ast.parse(source)
        imports = [
            node
            for node in tree.body
            if isinstance(node, ast.ImportFrom)
            and node.module == module_name
            and [alias.name for alias in node.names] == [attribute]
        ]
        assert len(imports) == 1
        assert 'if __name__ == "__main__":' in source
        assert f"raise SystemExit({attribute}())" in source


class TestBuildScript:
    @pytest.mark.parametrize(
        ("system", "machine", "expected"),
        [
            ("Windows", "AMD64", ("windows", "x86_64")),
            ("Windows", "x86_64", ("windows", "x86_64")),
            ("Linux", "x86_64", ("linux", "x86_64")),
            ("Linux", "amd64", ("linux", "x86_64")),
            ("Darwin", "arm64", ("macos", "arm64")),
            ("Darwin", "x86_64", ("macos", "x86_64")),
            ("Darwin", "aarch64", ("macos", "arm64")),
        ],
    )
    def test_host_mapping(
        self, build_script: ModuleType, system: str, machine: str, expected: tuple[str, str]
    ) -> None:
        assert build_script._host(system, machine) == expected

    @pytest.mark.parametrize(
        ("system", "machine"),
        [
            ("FreeBSD", "x86_64"),
            ("Linux", "arm64"),
            ("Linux", "aarch64"),
            ("Windows", "arm64"),
            ("Darwin", "ppc64"),
        ],
    )
    def test_host_rejects_unsupported_targets(
        self, build_script: ModuleType, system: str, machine: str
    ) -> None:
        with pytest.raises(SystemExit):
            build_script._host(system, machine)

    @pytest.mark.parametrize(
        ("subsystem", "constant"),
        [(2, "PE_SUBSYSTEM_WINDOWS_GUI"), (3, "PE_SUBSYSTEM_WINDOWS_CUI")],
    )
    def test_pe_subsystem_reads_optional_header(
        self, build_script: ModuleType, tmp_path: Path, subsystem: int, constant: str
    ) -> None:
        data = bytearray(0x40 + 24 + 70)
        data[0:2] = b"MZ"
        data[0x3C:0x40] = (0x40).to_bytes(4, "little")
        data[0x40:0x44] = b"PE\0\0"
        optional = 0x40 + 24
        data[optional + 68 : optional + 70] = subsystem.to_bytes(2, "little")
        target = tmp_path / "sample.exe"
        target.write_bytes(bytes(data))
        assert build_script._pe_subsystem(target) == subsystem
        assert getattr(build_script, constant) == subsystem

    def test_pe_subsystem_rejects_non_pe_files(
        self, build_script: ModuleType, tmp_path: Path
    ) -> None:
        not_mz = tmp_path / "not-mz.exe"
        not_mz.write_bytes(b"plain text")
        with pytest.raises(SystemExit):
            build_script._pe_subsystem(not_mz)

        no_signature = tmp_path / "no-signature.exe"
        payload = bytearray(0x40 + 8)
        payload[0:2] = b"MZ"
        payload[0x3C:0x40] = (0x40).to_bytes(4, "little")
        no_signature.write_bytes(bytes(payload))
        with pytest.raises(SystemExit):
            build_script._pe_subsystem(no_signature)

    def test_helpers_checksum_copy_and_archive(
        self, build_script: ModuleType, tmp_path: Path
    ) -> None:
        source = tmp_path / "source.bin"
        source.write_bytes(b"recon-diff")
        assert build_script._sha256(source) == hashlib.sha256(b"recon-diff").hexdigest()

        target = tmp_path / "copy.bin"
        build_script._copy_new(source, target)
        assert target.read_bytes() == b"recon-diff"
        with pytest.raises(FileExistsError):
            build_script._copy_new(source, target)

        archive = tmp_path / "bundle.tar.gz"
        build_script._archive(archive, [(target, "nested/copy.bin")])
        with tarfile.open(archive, "r:gz") as handle:
            assert handle.getnames() == ["nested/copy.bin"]
            member = handle.extractfile("nested/copy.bin")
            assert member is not None
            assert member.read() == b"recon-diff"

    def test_script_names_platform_artifacts(self) -> None:
        text = (ROOT / "scripts" / "build-desktop.py").read_text(encoding="utf-8")
        for expected in (
            "-gui.exe",
            "-gui.tar.gz",
            "SHA256SUMS-{system}-{arch}.txt",
            "recon-diff.app",
            "recon-diff-gui",
            "PE_SUBSYSTEM_WINDOWS_GUI",
            "PE_SUBSYSTEM_WINDOWS_CUI",
            "PYINSTALLER_CONFIG_DIR",
        ):
            assert expected in text


class TestDesktopWorkflows:
    def test_desktop_build_workflow_targets_four_artifacts(self) -> None:
        workflow = _workflow("desktop-build.yml")
        triggers = _triggers(workflow)
        assert triggers["push"] == {"tags": ["v*"]}
        assert "workflow_dispatch" in triggers
        assert workflow["permissions"] == {"contents": "read"}

        jobs = workflow["jobs"]
        assert set(jobs) == {"windows", "linux", "verify-linux", "macos"}
        assert jobs["windows"]["runs-on"] == "windows-latest"
        assert jobs["linux"]["runs-on"] == "ubuntu-22.04"
        assert jobs["verify-linux"]["needs"] == "linux"
        assert jobs["verify-linux"]["strategy"]["matrix"]["os"] == [
            "ubuntu-22.04",
            "ubuntu-24.04",
        ]
        include = jobs["macos"]["strategy"]["matrix"]["include"]
        assert {"arch": "arm64", "runner": "macos-15"} in include
        assert {"arch": "x86_64", "runner": "macos-15-intel"} in include

        def upload_names(job: dict[str, Any]) -> list[str]:
            return [
                step["with"]["name"]
                for step in job["steps"]
                if step.get("uses") == "actions/upload-artifact@v4"
            ]

        assert upload_names(jobs["windows"]) == ["desktop-windows-x86_64"]
        assert upload_names(jobs["linux"]) == ["desktop-linux-x86_64"]
        assert upload_names(jobs["macos"]) == ["desktop-macos-${{ matrix.arch }}"]

    def test_desktop_build_workflow_smoke_tests_real_binaries(self) -> None:
        text = (ROOT / ".github" / "workflows" / "desktop-build.yml").read_text(encoding="utf-8")
        for expected in (
            "scripts/build-desktop.py",
            "build-desktop.py",
            ".[exe,fuzzy,duckdb]",
            "--check-runtime",
            "--self-test",
            "& $cli.FullName gui --check-runtime",
            "& $cli.FullName gui --self-test",
            "-WindowStyle Hidden",
            "--version",
            "gmv-recon",
            "xvfb-run -a",
            "libtk8.6",
            "fonts-noto-cjk",
            "tar -tzf",
            "sha256sum -c",
        ):
            assert expected in text

    def test_attach_desktop_release_workflow_is_consistent(self) -> None:
        workflow = _workflow("attach-desktop-release.yml")
        triggers = _triggers(workflow)
        inputs = triggers["workflow_dispatch"]["inputs"]
        assert set(inputs) == {"tag", "desktop_run", "skip_queued_macos"}
        assert inputs["skip_queued_macos"]["type"] == "boolean"
        assert inputs["skip_queued_macos"]["default"] is False
        assert inputs["tag"]["required"] is True
        assert inputs["tag"]["type"] == "string"
        assert inputs["desktop_run"]["required"] is True
        assert inputs["desktop_run"]["type"] == "string"
        assert workflow["permissions"] == {"actions": "read", "contents": "write"}
        assert workflow["jobs"]["attach"]["if"] == "github.ref == 'refs/heads/main'"

        text = (ROOT / ".github" / "workflows" / "attach-desktop-release.yml").read_text(
            encoding="utf-8"
        )
        for target in ("windows-x86_64", "linux-x86_64", "macos-arm64", "macos-x86_64"):
            assert target in text
        for expected in (
            '"desktop-$target"',
            'repo="repos/$GH_REPO"',
            'gh release upload "$TAG"',
            "SHA256SUMS.txt",
            "sha256sum --check SHA256SUMS.txt",
            "sha256sum -c",
            "--clobber",
        ):
            assert expected in text
        assert "$repo_release_assets" not in text
        assert "releases/$RELEASE_ID/assets" in text

    def test_attach_steps_reference_defined_shell_variables(self) -> None:
        workflow = _workflow("attach-desktop-release.yml")
        source = _step(workflow, "attach", "Verify tag, build run, and release")
        attach = _step(workflow, "attach", "Verify manifests and attach to the release")
        assert "release_id=%s" in source["run"]
        assert "release_id" in source["run"]
        assert attach["env"]["RELEASE_ID"] == "${{ steps.source.outputs.release_id }}"
        assert "repo=" in attach["run"]
        assert "$repo/" in attach["run"]
        download = _step(workflow, "attach", "Download and verify desktop artifacts")
        for step in (download, attach):
            assert step["env"]["TARGETS"] == "${{ steps.source.outputs.targets }}"
            assert 'read -ra targets <<< "$TARGETS"' in step["run"]

    @pytest.mark.parametrize(
        ("opt_in", "job", "state", "expected"),
        [
            (False, "macos (arm64)", "success", "macos-arm64 macos-x86_64"),
            (False, "macos (arm64)", "queued", None),
            (True, "macos", "queued", ""),
            (True, "macos (arm64)", "queued", "macos-x86_64"),
            (True, "macos (x86_64)", "cancelled", "macos-arm64"),
            (True, "macos (arm64)", "assigned-cancelled", None),
            (True, "macos (arm64)", "failure", None),
            (True, "windows", "queued", None),
            (True, "verify linux (ubuntu-24.04)", "queued", None),
        ],
    )
    def test_attach_only_skips_unassigned_macos(
        self,
        tmp_path: Path,
        workflow_bash: str,
        opt_in: bool,
        job: str,
        state: str,
        expected: str | None,
    ) -> None:
        workflow = _workflow("attach-desktop-release.yml")
        source = _step(workflow, "attach", "Verify tag, build run, and release")
        assert source["env"]["SKIP_QUEUED_MACOS"] == "${{ inputs.skip_queued_macos }}"
        names = ["windows", "linux", "macos (arm64)", "macos (x86_64)"]
        names.extend(["verify linux (ubuntu-22.04)", "verify linux (ubuntu-24.04)"])
        conclusion = None if state == "queued" else state.removeprefix("assigned-")
        jobs = [{"name": name, "conclusion": "success"} for name in names]
        for item in jobs:
            if item["name"].startswith(job):
                item.update(
                    status="queued" if state == "queued" else "completed",
                    conclusion=conclusion,
                    runner_id=int(state.startswith("assigned-")),
                )
        run = {
            "path": ".github/workflows/desktop-build.yml",
            "event": "push",
            "head_branch": "v1.2.3",
            "head_sha": "a" * 40,
            "conclusion": conclusion,
        }
        mock = """
        gh() {
          case "$2" in
            */git/*) echo "$COMMIT" ;;
            */jobs*) echo "$JOBS" ;;
            */actions/runs/*) echo "$RUN" ;;
            */releases/tags/*) echo '{"id":1,"assets":[]}' ;;
            *) return 1 ;;
          esac
        }
        """
        if os.name == "nt":
            mock += 'jq() { command jq -b "$@"; }\n'
        result = subprocess.run(
            [workflow_bash, "-s"],
            cwd=tmp_path,
            env=dict(
                os.environ,
                GH_REPO="example/repo",
                TAG=run["head_branch"],
                BUILD_RUN="1",
                COMMIT=run["head_sha"],
                GITHUB_OUTPUT="output",
                SKIP_QUEUED_MACOS=str(opt_in).lower(),
                RUN=json.dumps(run),
                JOBS=json.dumps({"jobs": jobs}),
            ),
            input=(mock + source["run"]).encode(),
            capture_output=True,
            timeout=20,
        )
        output = tmp_path / "output"
        if expected is None:
            assert result.returncode != 0 and not output.exists()
        else:
            assert result.returncode == 0, (result.stdout, result.stderr)
            targets = f"targets=windows-x86_64 linux-x86_64 {expected}".rstrip()
            assert targets in output.read_text().splitlines()


class TestPackagingMetadata:
    def test_pyproject_declares_exe_extra_and_sdist_inputs(self) -> None:
        pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        extras = pyproject["project"]["optional-dependencies"]
        assert any(dep.startswith("pyinstaller") for dep in extras["exe"])
        assert any(dep.startswith("pillow") for dep in extras["exe"])
        assert any(dep.startswith("pillow") for dep in extras["dev"])
        include = pyproject["tool"]["hatch"]["build"]["targets"]["sdist"]["include"]
        for entry in ("/src/recon_diff", "/assets", "/packaging", "/scripts"):
            assert entry in include

    def test_desktop_doc_covers_platforms_and_limits(self) -> None:
        text = (ROOT / "docs" / "desktop.md").read_text(encoding="utf-8")
        for expected in (
            "# 桌面版（Windows / Linux / macOS）",
            "Windows",
            "Linux",
            "macOS",
            "--check-runtime",
            "--self-test",
            "scripts/build-desktop.py",
            "SHA256SUMS",
            "xattr",
            "SmartScreen",
            "Gatekeeper",
            ".[exe]",
            "scripts/generate_logo.py",
            "attach-desktop-release.yml",
        ):
            assert expected in text

    def test_readmes_link_desktop_guide(self) -> None:
        zh = (ROOT / "README.md").read_text(encoding="utf-8")
        en = (ROOT / "README.en.md").read_text(encoding="utf-8")
        for text in (zh, en):
            assert "docs/desktop.md" in text
            assert "recon-diff gui" in text
