from __future__ import annotations

import io
import subprocess
import sys
import urllib.error
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
import yaml
from scripts import github_action as action

ROOT = Path(__file__).resolve().parents[1]
GMV = ROOT / "examples" / "gmv-recon"


def _completed(
    code: int, *, stdout: str = "", stderr: str = ""
) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(["recon-diff"], code, stdout, stderr)


def _env(tmp_path: Path, **overrides: str) -> dict[str, str]:
    env = {
        "RECON_DIFF_LEFT": str(GMV / "left.csv"),
        "RECON_DIFF_RIGHT": str(GMV / "right.csv"),
        "RECON_DIFF_CONFIG": str(GMV / "config.yaml"),
        "RECON_DIFF_OUT_DIR": "out",
        "RECON_DIFF_COMMENT": "false",
        "RECON_DIFF_FAIL_ON": "difference",
        "GITHUB_WORKSPACE": str(tmp_path),
        "GITHUB_OUTPUT": str(tmp_path / "github-output.txt"),
        "GITHUB_STEP_SUMMARY": str(tmp_path / "summary.md"),
        "GITHUB_EVENT_NAME": "push",
    }
    env.update(overrides)
    return env


def _outputs(tmp_path: Path) -> dict[str, str]:
    raw = (tmp_path / "github-output.txt").read_text(encoding="utf-8")
    return dict(line.split("=", 1) for line in raw.splitlines() if "=" in line)


def _workflow(name: str) -> dict[str, Any]:
    payload = yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8"))
    assert isinstance(payload, dict)
    return payload


def _triggers(workflow: dict[str, Any]) -> Any:
    return workflow.get("on", workflow.get(True))


def test_action_metadata_exposes_composite_contract() -> None:
    metadata = yaml.safe_load((ROOT / "action.yml").read_text(encoding="utf-8"))

    assert metadata["name"] == "recon-diff"
    assert metadata["runs"]["using"] == "composite"
    inputs = metadata["inputs"]
    assert inputs["left"]["required"] is True
    assert inputs["right"]["required"] is True
    assert inputs["config"]["default"] == ""
    assert inputs["key"]["default"] == ""
    assert inputs["value"]["default"] == ""
    assert inputs["out_dir"]["default"] == "recon-diff-out"
    assert inputs["comment"]["default"] == "true"
    assert inputs["fail_on"]["default"] == "difference"
    assert inputs["upload_artifacts"]["default"] == "true"
    assert inputs["artifact_name"]["default"] == "recon-diff-reports"
    assert inputs["python_version"]["default"] == "3.11"

    outputs = metadata["outputs"]
    for name in ("exit_code", "has_differences", "report_path", "out_dir"):
        assert outputs[name]["value"] == f"${{{{ steps.reconcile.outputs.{name} }}}}"

    steps = metadata["runs"]["steps"]
    assert "actions/setup-python@v5" in [step.get("uses") for step in steps]
    install = next(step for step in steps if step.get("name") == "Install recon-diff")
    assert install["shell"] == "python"
    assert 'os.environ["RECON_DIFF_ACTION_PATH"] + "[fuzzy,duckdb]"' in install["run"]
    assert "Parquet" in inputs["left"]["description"]
    assert "Parquet" in inputs["right"]["description"]
    run_step = next(step for step in steps if step.get("id") == "reconcile")
    assert run_step["shell"] == "python"
    assert "runpy.run_path" in run_step["run"]
    assert run_step["env"]["GITHUB_TOKEN"] == "${{ github.token }}"
    assert run_step["env"]["RECON_DIFF_PR_NUMBER"] == "${{ github.event.pull_request.number }}"

    upload = next(step for step in steps if step.get("uses") == "actions/upload-artifact@v4")
    assert "always()" in upload["if"]
    assert "inputs.upload_artifacts == 'true'" in upload["if"]
    assert upload["with"]["name"] == "${{ inputs.artifact_name }}"
    assert upload["with"]["path"] == "${{ steps.reconcile.outputs.out_dir }}"


def test_action_self_test_workflow_covers_smoke_failure_and_comment() -> None:
    workflow = _workflow("action-self-test.yml")
    triggers = _triggers(workflow)
    assert "push" in triggers
    assert "pull_request" in triggers
    assert workflow["permissions"] == {"contents": "read"}

    jobs = workflow["jobs"]
    smoke = jobs["cross-platform-smoke"]
    assert set(smoke["strategy"]["matrix"]["os"]) == {
        "ubuntu-latest",
        "windows-latest",
        "macos-latest",
    }
    smoke_action = next(step for step in smoke["steps"] if step.get("uses") == "./")
    assert smoke_action["with"]["fail_on"] == "difference"
    assert smoke_action["with"]["comment"] == "false"
    assert "${{ matrix.os }}" in smoke_action["with"]["artifact_name"]
    smoke_assert = next(
        step for step in smoke["steps"] if step.get("name") == "Assert outputs and report bundle"
    )
    assert "diff-result.json" in smoke_assert["run"]
    assert "upload_artifacts" not in smoke_action["with"]

    expected = jobs["expected-difference"]
    expected_steps = expected["steps"]
    strict = next(step for step in expected_steps if step.get("id") == "strict")
    assert strict["continue-on-error"] is True
    assert strict["with"]["fail_on"] == "difference"
    assert strict["with"]["upload_artifacts"] == "false"
    relaxed = next(step for step in expected_steps if step.get("id") == "relaxed")
    assert relaxed["with"]["fail_on"] == "never"
    run_text = "\n".join(str(step.get("run", "")) for step in expected_steps)
    assert "filter_membership" in run_text
    assert "currency" in run_text

    comment = jobs["pull-request-comment"]
    assert "github.event_name == 'pull_request'" in comment["if"]
    assert "github.event.pull_request.head.repo.full_name == github.repository" in comment["if"]
    assert comment["permissions"] == {"contents": "read", "pull-requests": "write"}
    comment_text = "\n".join(str(step.get("run", "")) for step in comment["steps"])
    assert action.COMMENT_MARKER in comment_text
    assert "github-actions[bot]" in comment_text
    comment_action = next(step for step in comment["steps"] if step.get("uses") == "./")
    assert comment_action["with"]["comment"] == "true"
    assert comment_action["with"]["fail_on"] == "never"


def test_build_command_places_options_and_overrides(tmp_path: Path) -> None:
    out_dir = tmp_path / "out"
    minimal = action.build_command(left="left.csv", right="right.csv", out_dir=out_dir)
    assert minimal == [
        sys.executable,
        "-m",
        "recon_diff",
        "compare",
        "--left",
        "left.csv",
        "--right",
        "right.csv",
        "--format",
        "md",
        "--out",
        str(out_dir),
    ]

    full = action.build_command(
        left="l.csv",
        right="r.csv",
        config="cfg.yaml",
        key="id,region",
        value="amount,fee",
        out_dir="out",
    )
    assert full == [
        sys.executable,
        "-m",
        "recon_diff",
        "compare",
        "--left",
        "l.csv",
        "--right",
        "r.csv",
        "--config",
        "cfg.yaml",
        "--key",
        "id,region",
        "--value",
        "amount,fee",
        "--format",
        "md",
        "--out",
        "out",
    ]


def test_action_environment_strips_tokens_and_workflow_files() -> None:
    env = {
        "PATH": "/usr/bin",
        "GITHUB_TOKEN": "secret",
        "github_token": "secret-lowercase",
        "GITHUB_ENV": "env-file",
        "GITHUB_OUTPUT": "output-file",
        "GITHUB_PATH": "path-file",
        "GITHUB_STEP_SUMMARY": "summary-file",
        "ACTIONS_RUNTIME_TOKEN": "runtime",
        "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "id-token",
        "ACTIONS_ID_TOKEN_REQUEST_URL": "id-url",
        "ACTIONS_CACHE_URL": "cache-url",
        "ACTIONS_RESULTS_URL": "results-url",
        "RECON_DIFF_LEFT": "left.csv",
    }

    assert action.action_environment(env) == {
        "PATH": "/usr/bin",
        "RECON_DIFF_LEFT": "left.csv",
    }


def test_run_command_filters_token_before_spawning(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    def fake_run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        captured["command"] = command
        captured.update(kwargs)
        return _completed(0)

    monkeypatch.setattr(action.subprocess, "run", fake_run)
    monkeypatch.setenv("GITHUB_TOKEN", "secret")
    monkeypatch.setenv("RECON_DIFF_TEST_MARKER", "keep")

    result = action.run_command(["recon-diff", "compare"])

    assert result.returncode == 0
    assert captured["command"] == ["recon-diff", "compare"]
    assert captured["check"] is False
    assert captured["capture_output"] is True
    assert captured["encoding"] == "utf-8"
    assert captured["errors"] == "replace"
    assert "GITHUB_TOKEN" not in captured["env"]
    assert captured["env"]["RECON_DIFF_TEST_MARKER"] == "keep"


def test_run_action_clean_comparison_writes_report_summary_and_outputs(tmp_path: Path) -> None:
    env = _env(tmp_path)
    out_dir = (tmp_path / "out").resolve()
    out_dir.mkdir(parents=True)
    (out_dir / "report.md").write_text("# 对账报告\n\n两表无差异。\n", encoding="utf-8")
    calls: list[list[str]] = []
    published: list[str] = []

    def runner(command: list[str]) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        return _completed(0, stdout="ignored because report.md exists")

    def publisher(report: str, published_env: Mapping[str, str]) -> None:
        published.append(report)

    code = action.run_action(env, command_runner=runner, comment_publisher=publisher)

    assert code == 0
    assert published == []
    assert len(calls) == 1
    assert calls[0] == action.build_command(
        left=str(GMV / "left.csv"),
        right=str(GMV / "right.csv"),
        config=str(GMV / "config.yaml"),
        out_dir=out_dir,
    )
    outputs = _outputs(tmp_path)
    assert outputs["exit_code"] == "0"
    assert outputs["has_differences"] == "false"
    assert outputs["out_dir"] == out_dir.as_posix()
    assert outputs["report_path"] == (out_dir / "report.md").as_posix()
    assert "两表无差异" in (tmp_path / "summary.md").read_text(encoding="utf-8")
    assert (out_dir / "report.md").read_text(encoding="utf-8").startswith("# 对账报告")


def test_run_action_falls_back_to_stdout_when_report_file_is_missing(tmp_path: Path) -> None:
    code = action.run_action(
        _env(tmp_path),
        command_runner=lambda command: _completed(0, stdout="# stdout report\n"),
        comment_publisher=lambda report, env: None,
    )

    assert code == 0
    assert (tmp_path / "out" / "report.md").read_text(encoding="utf-8") == "# stdout report\n"
    assert (tmp_path / "summary.md").read_text(encoding="utf-8") == "# stdout report\n\n"


def test_run_action_difference_returns_one_and_publishes_pr_comment(tmp_path: Path) -> None:
    env = _env(
        tmp_path,
        GITHUB_EVENT_NAME="pull_request",
        RECON_DIFF_COMMENT="true",
        RECON_DIFF_PR_NUMBER="15",
    )
    published: list[tuple[str, dict[str, str]]] = []

    def publisher(report: str, published_env: Mapping[str, str]) -> None:
        published.append((report, dict(published_env)))

    code = action.run_action(
        env,
        command_runner=lambda command: _completed(1, stdout="# 对账报告\n\n差异 -4830.00\n"),
        comment_publisher=publisher,
    )

    assert code == 1
    outputs = _outputs(tmp_path)
    assert outputs["exit_code"] == "1"
    assert outputs["has_differences"] == "true"
    assert len(published) == 1
    report, comment_env = published[0]
    assert "-4830.00" in report
    assert comment_env["RECON_DIFF_PR_NUMBER"] == "15"
    assert (tmp_path / "out" / "report.md").read_text(encoding="utf-8").endswith("-4830.00\n")


def test_run_action_skips_pr_comment_when_disabled(tmp_path: Path) -> None:
    env = _env(tmp_path, GITHUB_EVENT_NAME="pull_request", RECON_DIFF_COMMENT="false")
    published: list[str] = []

    def publisher(report: str, published_env: Mapping[str, str]) -> None:
        published.append(report)

    code = action.run_action(
        env,
        command_runner=lambda command: _completed(1, stdout="# report\n"),
        comment_publisher=publisher,
    )

    assert code == 1
    assert published == []


def test_run_action_fail_on_never_masks_difference_exit_only(tmp_path: Path) -> None:
    env = _env(tmp_path, RECON_DIFF_FAIL_ON="never")

    code = action.run_action(
        env,
        command_runner=lambda command: _completed(1, stdout="# 对账报告\n"),
        comment_publisher=lambda report, env: None,
    )

    assert code == 0
    outputs = _outputs(tmp_path)
    assert outputs["exit_code"] == "0"
    assert outputs["has_differences"] == "true"


def test_run_action_config_error_is_diagnostic_and_never_masked(tmp_path: Path) -> None:
    env = _env(tmp_path, RECON_DIFF_FAIL_ON="never")

    code = action.run_action(
        env,
        command_runner=lambda command: _completed(
            2, stderr="错误：缺少主键列：请通过 --key 指定，或在配置文件的 key.columns 中声明"
        ),
        comment_publisher=lambda report, env: None,
    )

    assert code == 2
    report = (tmp_path / "out" / "report.md").read_text(encoding="utf-8")
    assert "退出码 `2`" in report
    assert "缺少主键列" in report
    outputs = _outputs(tmp_path)
    assert outputs["exit_code"] == "2"
    assert outputs["has_differences"] == "false"
    assert "缺少主键列" in (tmp_path / "summary.md").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("overrides", "expected_text"),
    [
        ({"RECON_DIFF_FAIL_ON": "sometimes"}, "unsupported fail_on value: sometimes"),
        ({"RECON_DIFF_LEFT": ""}, "missing required input: left"),
        ({"RECON_DIFF_RIGHT": "   "}, "missing required input: right"),
    ],
)
def test_run_action_rejects_invalid_inputs_without_running_cli(
    tmp_path: Path, overrides: dict[str, str], expected_text: str
) -> None:
    env = _env(tmp_path, **overrides)

    def runner(command: list[str]) -> subprocess.CompletedProcess[str]:
        raise AssertionError(f"runner should not be called: {command}")

    code = action.run_action(env, command_runner=runner, comment_publisher=lambda report, env: None)

    assert code == 2
    report = (tmp_path / "out" / "report.md").read_text(encoding="utf-8")
    assert expected_text in report
    outputs = _outputs(tmp_path)
    assert outputs["exit_code"] == "2"
    assert outputs["has_differences"] == "false"


def test_run_action_normalizes_unexpected_exit_codes_and_start_failures(tmp_path: Path) -> None:
    unexpected = action.run_action(
        _env(tmp_path),
        command_runner=lambda command: _completed(9, stderr="killed"),
        comment_publisher=lambda report, env: None,
    )
    assert unexpected == 2
    assert "killed" in (tmp_path / "out" / "report.md").read_text(encoding="utf-8")

    def broken_runner(command: list[str]) -> subprocess.CompletedProcess[str]:
        raise OSError("permission denied")

    failed = action.run_action(
        _env(tmp_path, RECON_DIFF_OUT_DIR="out-oserror"),
        command_runner=broken_runner,
        comment_publisher=lambda report, env: None,
    )
    assert failed == 2
    report = (tmp_path / "out-oserror" / "report.md").read_text(encoding="utf-8")
    assert "failed to start recon-diff: permission denied" in report


def test_comment_failure_warns_without_changing_exit_code(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = _env(tmp_path, GITHUB_EVENT_NAME="pull_request", RECON_DIFF_COMMENT="true")

    def publisher(report: str, published_env: Mapping[str, str]) -> None:
        raise action.GitHubApiError("HTTP 403: Resource not accessible by integration")

    code = action.run_action(
        env,
        command_runner=lambda command: _completed(1, stdout="# report\n"),
        comment_publisher=publisher,
    )

    assert code == 1
    captured = capsys.readouterr()
    assert "warning: could not publish the pull-request comment" in captured.err
    assert "HTTP 403" in captured.err
    assert _outputs(tmp_path)["has_differences"] == "true"


def test_comment_text_truncates_long_reports_with_marker() -> None:
    short = action._comment_text("# 报告\n")
    assert short == f"{action.COMMENT_MARKER}\n# 报告\n"

    long_text = action._comment_text("差异" * action.MAX_COMMENT_CHARS)
    assert long_text.startswith(action.COMMENT_MARKER + "\n")
    assert len(long_text) <= action.MAX_COMMENT_CHARS
    assert "评论中已截断" in long_text


def test_summary_text_truncates_by_utf8_bytes() -> None:
    assert action._summary_text("# 小报告\n") == "# 小报告\n"

    summary = action._summary_text("报表差异" * 200_000)
    assert len(summary.encode("utf-8")) <= action.MAX_SUMMARY_BYTES
    assert "Job Summary 中已截断" in summary
    assert summary.endswith("_\n")


def test_publish_pull_request_comment_creates_when_marker_comment_is_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, str, str, dict[str, object] | None]] = []

    def fake_api(
        method: str,
        endpoint: str,
        *,
        token: str,
        body: dict[str, object] | None = None,
    ) -> object:
        calls.append((method, endpoint, token, body))
        if method == "GET":
            return [
                {
                    "id": 1,
                    "user": {"login": "someone-else"},
                    "body": action.COMMENT_MARKER,
                },
                {
                    "id": 2,
                    "user": {"login": action.GITHUB_ACTIONS_LOGIN},
                    "body": "bot comment without marker",
                },
            ]
        return {"id": 3}

    monkeypatch.setattr(action, "_api_request", fake_api)
    env = {
        "GITHUB_TOKEN": "token",
        "GITHUB_REPOSITORY": "emmy470/recon-diff",
        "RECON_DIFF_PR_NUMBER": "15",
    }

    action.publish_pull_request_comment("# 报告\n", env)

    assert calls[0][0] == "GET"
    assert calls[0][1] == "/repos/emmy470/recon-diff/issues/15/comments?per_page=100&page=1"
    assert calls[1][0] == "POST"
    assert calls[1][1] == "/repos/emmy470/recon-diff/issues/15/comments"
    assert calls[1][2] == "token"
    assert calls[1][3] == {"body": f"{action.COMMENT_MARKER}\n# 报告\n"}


def test_publish_pull_request_comment_updates_existing_bot_comment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, str, str, dict[str, object] | None]] = []

    def fake_api(
        method: str,
        endpoint: str,
        *,
        token: str,
        body: dict[str, object] | None = None,
    ) -> object:
        calls.append((method, endpoint, token, body))
        if method == "GET":
            return [
                {
                    "id": 77,
                    "user": {"login": action.GITHUB_ACTIONS_LOGIN},
                    "body": action.COMMENT_MARKER + "\nold report",
                }
            ]
        return {"id": 77}

    monkeypatch.setattr(action, "_api_request", fake_api)
    env = {
        "GITHUB_TOKEN": "token",
        "GITHUB_REPOSITORY": "emmy470/recon-diff",
        "RECON_DIFF_PR_NUMBER": "15",
    }

    action.publish_pull_request_comment("new report", env)

    assert [call[0] for call in calls] == ["GET", "PATCH"]
    assert calls[1][1] == "/repos/emmy470/recon-diff/issues/comments/77"
    assert calls[1][3] == {"body": f"{action.COMMENT_MARKER}\nnew report"}


def test_publish_pull_request_comment_requires_token_repository_and_pr_number(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_api(
        method: str,
        endpoint: str,
        *,
        token: str,
        body: dict[str, object] | None = None,
    ) -> object:
        raise AssertionError("API should not be called without context")

    monkeypatch.setattr(action, "_api_request", fake_api)
    with pytest.raises(action.GitHubApiError):
        action.publish_pull_request_comment("# report\n", {})
    with pytest.raises(action.GitHubApiError):
        action.publish_pull_request_comment(
            "# report\n",
            {
                "GITHUB_TOKEN": "t",
                "GITHUB_REPOSITORY": "emmy470/recon-diff",
                "RECON_DIFF_PR_NUMBER": "x",
            },
        )


def test_api_request_wraps_http_and_network_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    def http_error(request: object, timeout: int) -> object:
        raise urllib.error.HTTPError(
            "https://api.github.com/x",
            403,
            "Forbidden",
            hdrs=None,
            fp=io.BytesIO(b'{"message":"Resource not accessible"}'),
        )

    monkeypatch.setattr(action.urllib.request, "urlopen", http_error)
    with pytest.raises(action.GitHubApiError, match="HTTP 403"):
        action._api_request("POST", "/repos/x/y/issues/1/comments", token="t", body={"body": "x"})

    def network_error(request: object, timeout: int) -> object:
        raise urllib.error.URLError("boom")

    monkeypatch.setattr(action.urllib.request, "urlopen", network_error)
    with pytest.raises(action.GitHubApiError, match="failed: boom"):
        action._api_request("GET", "/repos/x/y/issues/1/comments", token="t")


def test_run_action_real_cli_on_gmv_example_writes_four_files(tmp_path: Path) -> None:
    env = _env(tmp_path)

    code = action.run_action(env, comment_publisher=lambda report, published_env: None)

    assert code == 1
    out_dir = tmp_path / "out"
    for name in action.REPORT_FILENAMES:
        path = out_dir / name
        assert path.is_file() and path.stat().st_size > 0, (name, path)
    report = (out_dir / "report.md").read_text(encoding="utf-8")
    assert "filter_membership" in report
    assert "currency" in report
    assert "-4830.00" in report
    outputs = _outputs(tmp_path)
    assert outputs["exit_code"] == "1"
    assert outputs["has_differences"] == "true"
    assert outputs["report_path"] == (out_dir / "report.md").resolve().as_posix()
    assert outputs["out_dir"] == out_dir.resolve().as_posix()
    assert "filter_membership" in (tmp_path / "summary.md").read_text(encoding="utf-8")
