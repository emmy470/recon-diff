# Security policy

## Supported versions

| Version | Supported |
| --- | --- |
| 0.5.x | Yes (current release) |
| 0.4.x | No (superseded; upgrade to 0.5.x) |

## Reporting a vulnerability

Please report suspected vulnerabilities privately through
[GitHub Security Advisory](https://github.com/emmy470/recon-diff/security/advisories/new).
Do not open a public issue with secrets, real report data, internal hosts, or
exploit details.

Include the `recon-diff --version`, operating system and Python version, a
minimal synthetic reproduction, and the expected versus actual impact.

## Scope and boundaries

- The core CLI is offline: `compare`, `explain`, `init`, `multi`, `baseline`,
  `weekly`, and `batch` only read and write the files explicitly passed on the
  command line and make no network requests. Custom attribution rules are
  loaded only from already-installed Python packages that the user explicitly
  enables via `explain.plugins`; no third-party plugin is discovered or loaded
  by default.
- The desktop GUI and the Windows / Linux / macOS standalone executables are
  offline as well: they only read and write files the user selects and make no
  network requests or telemetry calls.
- The composite GitHub Action writes a job summary, uploads artifacts, and,
  when `comment: true`, sends the generated Markdown report body to the current
  repository's pull request comment API. Reports, artifacts, and comments are
  visible to repository readers; this is documented behavior, not a
  vulnerability by itself.
- Before starting the reconciliation subprocess, the Action removes workflow
  credentials such as `GITHUB_TOKEN` from the child environment. Log redaction
  is not an erasure guarantee; redact sensitive fields before running on a
  public repository.
- Attribution output is a candidate explanation, not an automatic verdict. A
  wrong attribution on a synthetic case is a normal bug unless it bypasses the
  documented exit-code contract or exposes data unexpectedly.
- This is a volunteer-run open-source project; responses are best effort and
  there is no bug bounty program.
