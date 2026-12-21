"""PyInstaller entry point for the standalone ``recon-diff`` console executable."""

from __future__ import annotations

from recon_diff.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
