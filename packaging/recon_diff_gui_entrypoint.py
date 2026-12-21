"""Windowed PyInstaller entry point for the standalone recon-diff desktop window."""

from recon_diff.desktop import main

if __name__ == "__main__":
    raise SystemExit(main())
