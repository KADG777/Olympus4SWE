"""Evidence checks and disposable build isolation for Stage 2."""

from __future__ import annotations

import hashlib
import os
import stat
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from olympus.core.contracts import CheckKind, TaskKind, TaskNode
from olympus.core.dag import scopes_overlap
from olympus.tools.aci import WorkspacePolicy


@dataclass(frozen=True)
class RepairRejection:
    reason: str


def integration_gap(task: TaskNode, workspace: Path, changed: Sequence[str]) -> str | None:
    """Only concrete in-scope paths are machine-checkable. Deliverables can also be prose."""
    if task.kind != TaskKind.INTEGRATE:
        return None
    policy = WorkspacePolicy(allowed_write_scope=task.write_scope)
    required = []
    for item in task.deliverables:
        path = PurePosixPath(item)
        if (
            not path.is_absolute() and ".." not in path.parts
            and not any(char in item for char in "*?[]\\")
            and (item in task.write_scope or path.suffix or "/" in item)
            and policy.allows_relative_path(item)
        ):
            required.append(item)

    def present(rel: str) -> bool:
        target = workspace / rel
        try:
            if target.is_symlink() or target.resolve() != workspace.resolve() / rel:
                return False
            if target.is_dir():
                return any(target.iterdir())
            return target.is_file() and target.stat().st_size > 0
        except OSError:
            return False

    missing = [rel for rel in required if not present(rel)]
    if missing:
        return "Integration deliverables missing or empty: " + ", ".join(missing)
    changed_in_scope = any(policy.allows_relative_path(rel) for rel in changed)
    has_commands = any(c.kind == CheckKind.COMMAND for c in task.acceptance_checks)
    if not changed_in_scope and not (required and has_commands):
        return (
            "Integration has no in-scope changes or verifiable existing deliverables. "
            "Complete the approved integration work including its required tests and docs. "
            "A generic test run alone cannot establish completion."
        )
    return None


def can_stage_build(root: Path, scope: Sequence[str], forbidden: Sequence[str]) -> bool:
    """Reserve disposable scratch only for an absent, previously ignored root build tree."""
    ignore = root / ".gitignore"
    if (
        os.path.lexists(root / "dist") or ignore.is_symlink() or not ignore.is_file()
        or scopes_overlap(["dist/"], [*scope, *forbidden])
    ):
        return False
    try:
        if ignore.stat().st_size > 1024 * 1024:
            return False
        rules = ignore.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return False
    return any(rule in ("dist/", "/dist/") for rule in rules) and not any(
        rule.startswith("!") for rule in rules
    )


def build_manifest(root: Path, forbidden: Sequence[str]) -> dict[str, str]:
    """Only fresh regular outputs can be compared to a clean rebuild. Never follow links."""
    policy = WorkspacePolicy(forbidden_write_scope=list(forbidden))
    manifest: dict[str, str] = {}

    build = root / "dist"
    if not os.path.lexists(build):
        return manifest
    if not build.is_dir():
        raise OSError("Expected dist/ to be a build directory")
    pending = [build]
    while pending:
        entry = pending.pop()
        rel = entry.relative_to(root).as_posix()
        info = entry.lstat()
        if policy.forbidden_match(rel) or entry.is_symlink() or entry.is_junction():
            raise OSError(f"Forbidden build path or link: {rel}")
        if stat.S_ISDIR(info.st_mode):
            pending.extend(entry.iterdir())
        elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
            with entry.open("rb") as stream:
                manifest[rel] = hashlib.file_digest(stream, "sha256").hexdigest()
        else:
            raise OSError(f"Unexpected build path: {rel}")

    return manifest
