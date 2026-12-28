"""Opt-in LaunchCard check for a handover using the SQLite CLI recovery template.

The project supplies Markdown only. The database name and document path are
selected by the reviewer. No command, link, SQL or database in the delivery is run.
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import sys
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from olympus.core.verification_contracts import FastCheckSpec

_LIMIT = 256 * 1024
_NAME = "database_recovery_docs"
_HINT = "Document SQLite .backup, .restore to a new path and PRAGMA integrity_check on that copy."


def _relative(value: str) -> str:
    # Template paths are literal, never a URI, environment variable or placeholder.
    path = PurePosixPath(value)
    if (
        not path.name or path.is_absolute() or ".." in path.parts
        or not re.fullmatch(r"[\w./-]+", value)
        or any(
            part.split(".")[0].lower() in {"todo", "tbd"} or part == "..."
            for part in path.parts
        )
        or path.as_posix().startswith("-")
    ):
        raise ValueError("expected a relative literal path")
    return path.as_posix()


def _read(root: Path, document: str) -> str:
    if root.is_symlink() or root.is_junction() or not root.is_dir():
        raise ValueError("invalid workspace")
    path = root
    for part in PurePosixPath(_relative(document)).parts:
        path /= part
        if path.is_symlink() or path.is_junction():
            raise ValueError("linked document")
    if path.suffix.lower() != ".md":
        raise ValueError("expected Markdown")
    if not path.exists():
        raise FileNotFoundError(document)
    if not path.is_file():
        raise ValueError("not a regular document")
    with path.open("rb") as stream:
        raw = stream.read(_LIMIT + 1)
    if len(raw) > _LIMIT or b"\0" in raw:
        raise ValueError("oversize or binary document")
    return raw.decode("utf-8-sig")


def _commands(text: str) -> Iterator[tuple[str, str]]:
    """Recognize only literal sqlite3 calls inside closed Markdown shell fences."""
    block = None
    lines: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if block is None:
            if opening := re.match(r"`{3,}|~{3,}", line):
                block = opening[0]
                shell = line[len(block):].strip().lower() in ("", "sh", "bash", "shell", "console")
                lines = []
        elif line.startswith(block) and not line.strip(block[0]):
            block = None
            for command in lines:
                try:
                    words = shlex.split(command, comments=True)
                except ValueError:
                    continue
                if not words or words[0] != "sqlite3":
                    continue
                readonly = words[1:2] == ["-readonly"]
                if readonly:
                    words.pop(1)
                if len(words) != 3 or (readonly and words[2].lstrip().startswith(".restore")):
                    continue
                yield words[1], words[2].strip()
        elif shell and line.startswith("sqlite3 "):
            lines.append(line)


def check_recovery_docs(
    root: Path, *, database: str, document: str = "README.md",
) -> dict[str, str]:
    """Check evidence in order, without accepting a restore over the original."""
    def result(status: str, detail: str) -> dict[str, str]:
        return {"name": _NAME, "status": status, "detail": detail}

    try:
        source = _relative(database)
        text = re.sub(r"<!--.*?(?:-->|\Z)", "", _read(root, document), flags=re.S)
    except FileNotFoundError:
        return result("failed", "Required recovery document missing. " + _HINT)
    except (ValueError, OSError):
        return result("unverified", "Cannot safely inspect the selected document or path.")

    archives: set[str] = set()
    copies: set[str] = set()
    verified: set[str] = set()
    seen_recovery = False
    for target, statement in _commands(text):
        if not re.match(r"(?:\.(?:backup|restore)\b|PRAGMA\s+integrity_check\b)", statement, re.I):
            continue
        seen_recovery = True
        try:
            target = _relative(target)
            if re.fullmatch(r"PRAGMA\s+integrity_check\s*;?", statement, re.I):
                if target in copies:
                    verified.add(target)
                continue
            words = shlex.split(statement)
            if len(words) != 2 or words[0] not in (".backup", ".restore"):
                continue
            archive = _relative(words[1])
        except ValueError:
            continue
        if words[0] == ".backup":
            if archive == source:
                return result("failed", "Backup must not overwrite the source.")
            copies.discard(archive)
            verified.discard(archive)
            if target == source:
                archives.add(archive)
            else:
                archives.discard(archive)
        else:
            if target == source or target in archives:
                return result("failed", "Restore must not overwrite the source or its backup.")
            verified.discard(target)
            if archive in archives:
                copies.add(target)
            else:
                copies.discard(target)

    if verified:
        return result("passed", "SQLite instructions match. Static check only.")
    if not seen_recovery and re.search(r"备份|恢复|backup|restore", text, re.I):
        return result("unverified", "Recovery text needs manual review. " + _HINT)
    if not archives:
        return result("failed", f"Missing .backup of {source}. " + _HINT)
    if not copies:
        return result("failed", "Missing .restore from that backup into a new file.")
    return result("failed", "Missing PRAGMA integrity_check on the restored file.")


def recovery_fast_check(database: str, document: str = "README.md") -> FastCheckSpec:
    """Build an opt-in check pinned to the reviewer's interpreter and script."""
    from olympus.core.verification_contracts import FastCheckSpec

    command = shlex.join([
        sys.executable, "-I", str(Path(__file__).resolve()),
        "--database", _relative(database), "--document", _relative(document),
    ])
    return FastCheckSpec(name=_NAME, command=command, timeout_s=10, remediation_hint=_HINT)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True)
    parser.add_argument("--document", default="README.md")
    parser.add_argument("--workspace", type=Path, default=Path.cwd())
    args = parser.parse_args()
    result = check_recovery_docs(args.workspace, database=args.database, document=args.document)
    print(json.dumps(result, ensure_ascii=False))
    return {"passed": 0, "failed": 1, "unverified": 2}[result["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
