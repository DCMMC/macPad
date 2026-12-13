#!/usr/bin/env python3
"""Prepare and verify the complete, pinned optional macPad libmachook source profile."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent


def digest(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def verify(source: Path, manifest: dict, field: str) -> None:
    for name, hashes in manifest["files"].items():
        if digest(source / name) != hashes[field]:
            raise ValueError(f"{field} mismatch: {name}")


def prepare(source: Path, manifest: dict) -> None:
    revision = subprocess.check_output(
        ["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip()
    if revision != manifest["base_commit"]:
        raise ValueError("source HEAD is not the pinned upstream commit")
    dirty = subprocess.check_output(
        ["git", "-C", str(source), "status", "--porcelain"], text=True)
    if dirty.strip():
        raise ValueError("prepare requires a clean, disposable upstream worktree")
    verify(source, manifest, "before_sha256")
    patch = HERE / "game-input-runtime.patch"
    if digest(patch) != manifest["patch_sha256"]:
        raise ValueError("source patch hash mismatch")
    subprocess.run(["git", "-C", str(source), "apply", "--unidiff-zero", "--check", str(patch)], check=True)
    subprocess.run(["git", "-C", str(source), "apply", "--unidiff-zero", str(patch)], check=True)
    verify(source, manifest, "after_sha256")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--verify-only", action="store_true")
    action.add_argument("--prepare-only", action="store_true")
    args = parser.parse_args()
    manifest = json.loads((HERE / "manifest.json").read_text())
    source = args.source.resolve()
    if args.verify_only:
        verify(source, manifest, "after_sha256")
    else:
        prepare(source, manifest)
    print(f"Verified {len(manifest['files'])} optional runtime source files")
    return


if __name__ == "__main__":
    main()
