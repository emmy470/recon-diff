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
VALID_COMMANDS = ("compare", "multi", "baseline", "weekly", "batch")
REPORT_FILENAMES = ("report.md", "report.html", "diff.xlsx", "diff-result.json")
REPORT_FILENAMES_BY_COMMAND: dict[str, tuple[str, ...]] = {
    "compare": REPORT_FILENAMES,
    "multi": ("multi-report.md", "multi-report.html", "multi-result.json"),
    "baseline": ("baseline-report.md", "baseline-report.html", "baseline-result.json"),
    "weekly": ("weekly-report.md", "weekly-report.html", "weekly-result.json"),
    "batch": ("batch-report.md", "batch-report.html", "batch-result.json"),
}
PRIMARY_REPORT_BY_COMMAND: dict[str, str] = {
    command: names[0] for command, names in REPORT_FILENAMES_BY_COMMAND.items()
}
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
    command: str = "compare",
    left: str = "",
    right: str = "",
    config: str = "",
    key: str = "",
    value: str = "",
    out_dir: str | Path,
    inputs: str = "",
    previous: str = "",
    current: str = "",
    directory: str = "",
    batch_file: str = "",
    fail_fast: bool = False,
    left_block: str = "",
    right_block: str = "",
    blocks: str = "",
    by_block: bool = False,
    block_key: str = "",
    block_value: str = "",
) -> list[str]:
    """Build the CLI invocation used by the Action for the selected command."""
    invocation = [sys.executable, "-m", "recon_diff"]
    if command == "compare":
        invocation.extend(["compare", "--left", left, "--right", right])
        if config:
            invocation.extend(["--config", config])
        if key:
            invocation.extend(["--key", key])
        if value:
            invocation.extend(["--value", value])
        if left_block:
            invocation.extend(["--left-block", left_block])
        if right_block:
            invocation.extend(["--right-block", right_block])
    elif command == "multi":
        invocation.append("multi")
        for item in _input_lines(inputs):
            invocation.extend(["--input", item])
        if key:
            invocation.extend(["--key", key])
        if value:
            invocation.extend(["--value", value])
        for item in _input_lines(blocks):
            invocation.extend(["--block", item])
        if by_block:
            invocation.append("--by-block")
        for item in _input_lines(block_key):
            invocation.extend(["--block-key", item])
        for item in _input_lines(block_value):
            invocation.extend(["--block-value", item])
    elif command == "baseline":
        invocation.extend(["baseline", "--previous", previous, "--current", current])
    elif command == "weekly":
        invocation.append("weekly")
        for item in _input_lines(inputs):
            invocation.extend(["--input", item])
        if directory:
            invocation.extend(["--dir", directory])
    elif command == "batch":
        invocation.extend(["batch", "--file", batch_file])
        if fail_fast:
            invocation.append("--fail-fast")
    else:
        raise ValueError(f"unsupported command: {command}")
    invocation.extend(["--format", "md", "--out", str(out_dir)])
    return invocation


def _input_lines(raw: str) -> list[str]:
    """Split a newline-separated NAME=PATH / LABEL=PATH input into non-empty entries."""
    return [line.strip() for line in raw.splitlines() if line.strip()]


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
    command_name = env.get("RECON_DIFF_COMMAND", "").strip() or "compare"
    fail_on = env.get("RECON_DIFF_FAIL_ON", "").strip() or "difference"
    out_dir = _resolve_out_dir(env)
    report_path = out_dir / PRIMARY_REPORT_BY_COMMAND.get(command_name, "report.md")
    left = env.get("RECON_DIFF_LEFT", "").strip()
    right = env.get("RECON_DIFF_RIGHT", "").strip()
    inputs = env.get("RECON_DIFF_INPUTS", "")
    previous = env.get("RECON_DIFF_PREVIOUS", "").strip()
    current = env.get("RECON_DIFF_CURRENT", "").strip()
    directory = env.get("RECON_DIFF_DIR", "").strip()
    batch_file = env.get("RECON_DIFF_BATCH_FILE", "").strip()
    fail_fast = _truthy(env.get("RECON_DIFF_FAIL_FAST"), default=False)
    left_block = env.get("RECON_DIFF_LEFT_BLOCK", "").strip()
    right_block = env.get("RECON_DIFF_RIGHT_BLOCK", "").strip()
    blocks = env.get("RECON_DIFF_BLOCKS", "")
    by_block = _truthy(env.get("RECON_DIFF_BY_BLOCK"), default=False)
    block_key = env.get("RECON_DIFF_BLOCK_KEY", "")
    block_value = env.get("RECON_DIFF_BLOCK_VALUE", "")

    problem: str | None = None
    if fail_on not in VALID_FAIL_ON:
        problem = f"unsupported fail_on value: {fail_on}（可选 difference 或 never）"
    elif command_name not in VALID_COMMANDS:
        problem = (
            f"unsupported command value: {command_name}"
            "（可选 compare / multi / baseline / weekly / batch）"
        )
    elif command_name == "compare":
        if not left:
            problem = "missing required input: left"
        elif not right:
            problem = "missing required input: right"
    elif command_name == "multi":
        if not _input_lines(inputs):
            problem = "missing required input: inputs"
        elif not env.get("RECON_DIFF_KEY", "").strip():
            problem = "missing required input: key"
    elif command_name == "baseline":
        if not previous:
            problem = "missing required input: previous"
        elif not current:
            problem = "missing required input: current"
    elif command_name == "weekly":
        if not _input_lines(inputs) and not directory:
            problem = "missing required input: inputs or directory"
    elif command_name == "batch" and not batch_file:
        problem = "missing required input: batch_file"

    raw_exit = 2
    if problem is not None:
        report = _diagnostic_report(2, problem)
        print(problem, file=sys.stderr)
    else:
        command_line = build_command(
            command=command_name,
            left=left,
            right=right,
            config=env.get("RECON_DIFF_CONFIG", "").strip(),
            key=env.get("RECON_DIFF_KEY", "").strip(),
            value=env.get("RECON_DIFF_VALUE", "").strip(),
            out_dir=out_dir,
            inputs=inputs,
            previous=previous,
            current=current,
            directory=directory,
            batch_file=batch_file,
            fail_fast=fail_fast,
            left_block=left_block,
            right_block=right_block,
            blocks=blocks,
            by_block=by_block,
            block_key=block_key,
            block_value=block_value,
        )
        try:
            completed = command_runner(command_line)
            raw_exit = completed.returncode if completed.returncode in {0, 1, 2} else 2
            if completed.stderr.strip():
                print(completed.stderr.rstrip(), file=sys.stderr)
            if raw_exit in {0, 1}:
                report = _report_from_outputs(completed, report_path)
            elif (
                command_name == "batch" and report_path.is_file() and report_path.stat().st_size > 0
            ):
                report = _normalize_report(
                    report_path.read_text(encoding="utf-8", errors="replace")
                )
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
