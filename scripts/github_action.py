"""Run the recon-diff composite GitHub Action without relying on Bash or the GitHub CLI."""

from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from pathlib import Path

COMMENT_MARKER = "<!-- recon-diff-report -->"
GITHUB_ACTIONS_LOGIN = "github-actions[bot]"
MAX_COMMENT_CHARS = 60_000
MAX_SUMMARY_BYTES = 900_000
VALID_FAIL_ON = {"difference", "never"}
REPORT_FILENAMES = ("report.md", "report.html", "diff.xlsx", "diff-result.json")
EXCLUDED_ACTION_ENV = {
    "GITHUB_TOKEN",
    "GITHUB_ENV",
    "GITHUB_OUTPUT",
    "GITHUB_PATH",
    "GITHUB_STEP_SUMMARY",
    "ACTIONS_RUNTIME_TOKEN",
    "ACTIONS_ID_TOKEN_REQUEST_TOKEN",
    "ACTIONS_ID_TOKEN_REQUEST_URL",
    "ACTIONS_CACHE_URL",
    "ACTIONS_RESULTS_URL",
}

CommandRunner = Callable[[list[str]], subprocess.CompletedProcess[str]]
CommentPublisher = Callable[[str, Mapping[str, str]], None]


class GitHubApiError(RuntimeError):
    """A GitHub REST API call did not complete successfully."""


def _truthy(value: str | None, *, default: bool = False) -> bool:
    if value is None or not value.strip():
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def build_command(
    *,
    left: str,
    right: str,
    config: str = "",
    key: str = "",
    value: str = "",
    out_dir: str | Path,
) -> list[str]:
    """Build the same CLI invocation used by the Action."""
    command = [sys.executable, "-m", "recon_diff", "compare", "--left", left, "--right", right]
    if config:
        command.extend(["--config", config])
    if key:
        command.extend(["--key", key])
    if value:
        command.extend(["--value", value])
    command.extend(["--format", "md", "--out", str(out_dir)])
    return command


def action_environment(env: Mapping[str, str]) -> dict[str, str]:
    """Keep credentials and workflow control files out of the comparison subprocess."""
    return {key: value for key, value in env.items() if key.upper() not in EXCLUDED_ACTION_ENV}


def run_command(command: list[str]) -> subprocess.CompletedProcess[str]:
    """Execute recon-diff and capture its Markdown report and diagnostics separately."""
    return subprocess.run(
        command,
        check=False,
        capture_output=True,
        env=action_environment(os.environ),
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def _diagnostic_report(code: int, detail: str) -> str:
    text = detail.strip() or "recon-diff 未输出错误详情。"
    return (
        "# recon-diff 对账报告\n\n"
        f"recon-diff 未生成可用的 Markdown 报告（退出码 `{code}`）。\n\n"
        "```text\n"
        f"{text}\n"
        "```\n"
    )


def _normalize_report(text: str) -> str:
    return text if text.endswith("\n") else text + "\n"


def _report_from_outputs(completed: subprocess.CompletedProcess[str], report_path: Path) -> str:
    try:
        text = report_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    if text.strip():
        return _normalize_report(text)
    stdout = completed.stdout.strip()
    if stdout:
        return _normalize_report(stdout)
    return _diagnostic_report(completed.returncode, completed.stderr)


def _append_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def _write_outputs(
    path: Path,
    *,
    exit_code: int,
    has_differences: bool,
    report_path: Path,
    out_dir: Path,
) -> None:
    lines = [
        f"exit_code={exit_code}",
        f"has_differences={'true' if has_differences else 'false'}",
        f"report_path={report_path.as_posix()}",
        f"out_dir={out_dir.as_posix()}",
    ]
    _append_text(path, "\n".join(lines) + "\n")


def _comment_text(report: str) -> str:
    available = MAX_COMMENT_CHARS - len(COMMENT_MARKER) - 2
    if len(report) > available:
        note = (
            "\n\n_报告较长，评论中已截断；完整内容见 workflow 的 Job Summary 与上传的 artifact。_\n"
        )
        report = report[: max(0, available - len(note))] + note
    return f"{COMMENT_MARKER}\n{report}"


def _truncate_utf8(text: str, max_bytes: int) -> str:
    raw = text.encode("utf-8")
    if len(raw) <= max_bytes:
        return text
    return raw[:max_bytes].decode("utf-8", errors="ignore")


def _summary_text(report: str) -> str:
    if len(report.encode("utf-8")) <= MAX_SUMMARY_BYTES:
        return report
    note = "\n\n_报告较长，Job Summary 中已截断；完整内容见 `report_path` 或上传的 artifact。_\n"
    budget = MAX_SUMMARY_BYTES - len(note.encode("utf-8"))
    return _truncate_utf8(report, budget) + note


def _api_request(
    method: str,
    endpoint: str,
    *,
    token: str,
    body: dict[str, object] | None = None,
) -> object:
    api_url = os.environ.get("GITHUB_API_URL", "https://api.github.com").rstrip("/")
    url = f"{api_url}/{endpoint.lstrip('/')}"
    data = None
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "User-Agent": "recon-diff-action",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            payload = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise GitHubApiError(f"{method} {url} returned HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise GitHubApiError(f"{method} {url} failed: {exc.reason}") from exc
    if not payload:
        return None
    return json.loads(payload)


def _find_comment(repository: str, pr_number: int, *, token: str) -> int | None:
    for page in range(1, 6):
        payload = _api_request(
            "GET",
            f"/repos/{repository}/issues/{pr_number}/comments?per_page=100&page={page}",
            token=token,
        )
        if not isinstance(payload, list):
            raise GitHubApiError("comments response was not a list")
        for item in payload:
            if not isinstance(item, dict):
                continue
            user = item.get("user")
            body = item.get("body")
            if (
                isinstance(user, dict)
                and user.get("login") == GITHUB_ACTIONS_LOGIN
                and isinstance(body, str)
                and COMMENT_MARKER in body
                and isinstance(item.get("id"), int)
            ):
                return item["id"]
        if len(payload) < 100:
            break
    return None


def publish_pull_request_comment(report: str, env: Mapping[str, str]) -> None:
    """Create or update the single Action-owned pull-request report comment."""
    token = env.get("GITHUB_TOKEN", "").strip()
    repository = env.get("GITHUB_REPOSITORY", "").strip()
    pr_number_text = env.get("RECON_DIFF_PR_NUMBER", "").strip()
    if not token or not repository or not pr_number_text.isdigit():
        raise GitHubApiError("pull-request comment context or token is unavailable")

    pr_number = int(pr_number_text)
    body = {"body": _comment_text(report)}
    existing = _find_comment(repository, pr_number, token=token)
    if existing is None:
        _api_request(
            "POST",
            f"/repos/{repository}/issues/{pr_number}/comments",
            token=token,
            body=body,
        )
    else:
        _api_request(
            "PATCH",
            f"/repos/{repository}/issues/comments/{existing}",
            token=token,
            body=body,
        )


def _resolve_out_dir(env: Mapping[str, str]) -> Path:
    raw = env.get("RECON_DIFF_OUT_DIR", "").strip() or "recon-diff-out"
    out_dir = Path(raw)
    if not out_dir.is_absolute():
        workspace = env.get("GITHUB_WORKSPACE", "").strip()
        out_dir = Path(workspace) / out_dir if workspace else Path.cwd() / out_dir
    return out_dir.resolve()


def run_action(
    env: Mapping[str, str],
    *,
    command_runner: CommandRunner = run_command,
    comment_publisher: CommentPublisher = publish_pull_request_comment,
) -> int:
    """Execute the Action contract and return the effective exit code."""
    fail_on = env.get("RECON_DIFF_FAIL_ON", "").strip() or "difference"
    out_dir = _resolve_out_dir(env)
    report_path = out_dir / "report.md"
    left = env.get("RECON_DIFF_LEFT", "").strip()
    right = env.get("RECON_DIFF_RIGHT", "").strip()

    problem: str | None = None
    if fail_on not in VALID_FAIL_ON:
        problem = f"unsupported fail_on value: {fail_on}（可选 difference 或 never）"
    elif not left:
        problem = "missing required input: left"
    elif not right:
        problem = "missing required input: right"

    raw_exit = 2
    if problem is not None:
        report = _diagnostic_report(2, problem)
        print(problem, file=sys.stderr)
    else:
        command = build_command(
            left=left,
            right=right,
            config=env.get("RECON_DIFF_CONFIG", "").strip(),
            key=env.get("RECON_DIFF_KEY", "").strip(),
            value=env.get("RECON_DIFF_VALUE", "").strip(),
            out_dir=out_dir,
        )
        try:
            completed = command_runner(command)
            raw_exit = completed.returncode if completed.returncode in {0, 1, 2} else 2
            if completed.stderr.strip():
                print(completed.stderr.rstrip(), file=sys.stderr)
            if raw_exit in {0, 1}:
                report = _report_from_outputs(completed, report_path)
            else:
                detail = completed.stderr.strip() or completed.stdout.strip()
                report = _diagnostic_report(raw_exit, detail)
        except OSError as exc:
            raw_exit = 2
            report = _diagnostic_report(2, f"failed to start recon-diff: {exc}")
            print(report.rstrip(), file=sys.stderr)

    try:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(report, encoding="utf-8", newline="\n")
    except OSError as exc:
        print(f"warning: could not write report to {report_path}: {exc}", file=sys.stderr)

    summary_path = env.get("GITHUB_STEP_SUMMARY", "").strip()
    if summary_path:
        try:
            _append_text(Path(summary_path), _summary_text(report) + "\n")
        except OSError as exc:
            print(f"warning: could not append the job summary: {exc}", file=sys.stderr)

    effective_exit = 0 if (raw_exit == 1 and fail_on == "never") else raw_exit
    has_differences = raw_exit == 1

    output_path = env.get("GITHUB_OUTPUT", "").strip()
    if output_path:
        try:
            _write_outputs(
                Path(output_path),
                exit_code=effective_exit,
                has_differences=has_differences,
                report_path=report_path,
                out_dir=out_dir,
            )
        except OSError as exc:
            print(f"warning: could not write Action outputs: {exc}", file=sys.stderr)

    should_comment = env.get("GITHUB_EVENT_NAME") == "pull_request" and _truthy(
        env.get("RECON_DIFF_COMMENT"), default=True
    )
    if should_comment:
        try:
            comment_publisher(report, env)
        except (GitHubApiError, OSError, json.JSONDecodeError) as exc:
            print(f"warning: could not publish the pull-request comment: {exc}", file=sys.stderr)

    return effective_exit


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            with contextlib.suppress(OSError, ValueError):
                reconfigure(encoding="utf-8", errors="replace")


def main() -> int:
    _configure_stdio()
    return run_action(os.environ)


if __name__ == "__main__":
    raise SystemExit(main())
