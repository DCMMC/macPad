#!/usr/bin/env python3
"""Prepare/build the complete, pinned optional MacPad MoltenVK source profile."""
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
    patch = HERE / "macpad-runtime.patch"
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
    parser.add_argument("--build", type=Path)
    parser.add_argument("--cmake", default="cmake")
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    if not args.verify_only and not args.prepare_only and not args.build:
        parser.error("--build is required unless verifying/preparing only")
    manifest = json.loads((HERE / "manifest.json").read_text())
    source = args.source.resolve()
    if args.verify_only:
        verify(source, manifest, "after_sha256")
    else:
        prepare(source, manifest)
    print(f"Verified {len(manifest['files'])} optional runtime source files")
    if args.verify_only or args.prepare_only:
        return
    build = args.build.resolve()
    subprocess.run([args.cmake, "-S", str(source), "-B", str(build), "-G", "Ninja",
                    "-DCMAKE_BUILD_TYPE=Release", "-DCMAKE_OSX_ARCHITECTURES=arm64",
                    "-DCMAKE_OSX_DEPLOYMENT_TARGET=12.0", "-DBUILD_TESTS=OFF",
                    "-DMVK_BUILD_SHADER_CONVERTER_TOOL=OFF", "-DMVK_CONFIG_LOG_LEVEL=error"],
                   check=True)
    subprocess.run([args.cmake, "--build", str(build), "--target", "MoltenVK",
                    "--parallel", str(args.jobs)], check=True)


if __name__ == "__main__":
    main()
