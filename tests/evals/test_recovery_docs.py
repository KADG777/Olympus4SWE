"""SQLite handover examples use an external reviewer check, never a product command."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from olympus.core.verification_contracts import LaunchCard
from olympus.harness.verification_runner import run_local_fast_checks
from tests.evals.recovery_docs import check_recovery_docs, recovery_fast_check

_SOURCE = "data/app.sqlite"
_EXAMPLE = Path(__file__).parents[2] / "docs/examples/sqlite-recovery.md"
_BACKUP = "sqlite3 -readonly data/app.sqlite \".backup 'snap.db'\""
_RESTORE = "sqlite3 copy.db \".restore 'snap.db'\""
_VERIFY = 'sqlite3 -readonly copy.db "PRAGMA integrity_check;"'


def _fence(*commands: str) -> str:
    return "\n".join(["```sh", *commands, "```"])


def test_documented_example_matches_only_the_reviewers_database(tmp_path: Path) -> None:
    doc = tmp_path / "docs" / "操作.md"
    doc.parent.mkdir()
    doc.write_bytes(_EXAMPLE.read_bytes())
    for source, status in ((_SOURCE, "passed"), ("other.db", "failed")):
        check = check_recovery_docs(tmp_path, database=source, document="docs/操作.md")
        assert check["status"] == status


@pytest.mark.parametrize(("contents", "status"), [
    ("重启服务，使用 data/app.sqlite；换一个空目录即可重置。", "failed"),
    ("## 备份与恢复\nTODO", "unverified"),
    ("Use the managed backup and restore console.", "unverified"),
    ("通过托管控制台备份与恢复。\n" + _fence('sqlite3 data/app.sqlite "SELECT 1;"'), "unverified"),
    ("````text\n```\n" + _fence(_BACKUP, _RESTORE, _VERIFY) + "\n````", "unverified"),
    ("````sh\n" + "\n".join((_BACKUP, _RESTORE, _VERIFY, "```")), "unverified"),
    (_fence(_BACKUP), "failed"),
    (_fence(_RESTORE, _BACKUP, _VERIFY), "failed"),
    (_fence(_BACKUP, _RESTORE.replace("copy.db", "-readonly copy.db"), _VERIFY), "failed"),
    (_fence(_BACKUP, _RESTORE.replace("snap.db", "else.db"), _VERIFY), "failed"),
    (_fence(_BACKUP, _RESTORE.replace("copy.db", _SOURCE), _VERIFY), "failed"),
    (_fence(_BACKUP, _RESTORE, _VERIFY.replace("copy.db", _SOURCE)), "failed"),
    (_fence(_BACKUP, _RESTORE, _VERIFY.replace("copy.db", "snap.db")), "failed"),
    (_fence(_BACKUP, _RESTORE, _VERIFY.replace("integrity_check", "foreign_keys")), "failed"),
    (_fence(_BACKUP, _RESTORE, _VERIFY).replace("snap.db", "../snap.db"), "failed"),
    (_fence(_BACKUP, _RESTORE, _VERIFY).replace("copy.db", "$TARGET"), "failed"),
    (_fence(_BACKUP, _RESTORE, _VERIFY).replace("snap.db", "TODO.db"), "failed"),
    (_fence(_BACKUP, _RESTORE, _VERIFY, _RESTORE.replace("copy.db", _SOURCE)), "failed"),
    (_fence(_BACKUP, _RESTORE, _VERIFY, _RESTORE.replace("snap.db", "else.db")), "failed"),
    (_fence(_BACKUP, _BACKUP.replace(_SOURCE, "else.db"), _RESTORE, _VERIFY), "failed"),
    ("<!--\n" + _fence(_BACKUP, _RESTORE, _VERIFY) + "\n-->", "failed"),
    (_fence(_BACKUP, _RESTORE, _VERIFY).replace("sh\n", "python\n"), "unverified"),
])
def test_incomplete_or_unsupported_is_not_a_pass(
    tmp_path: Path, contents: str, status: str,
) -> None:
    (tmp_path / "README.md").write_text(contents, encoding="utf-8")
    assert check_recovery_docs(tmp_path, database=_SOURCE)["status"] == status


@pytest.mark.parametrize("marker", ["````", "~~~~"])
def test_long_shell_fence_accepts_longer_close(tmp_path: Path, marker: str) -> None:
    doc = "\n".join((marker + "sh", _BACKUP, _RESTORE, _VERIFY, marker + marker[0]))
    (tmp_path / "README.md").write_text(doc, encoding="utf-8")
    assert check_recovery_docs(tmp_path, database=_SOURCE)["status"] == "passed"


def test_unreadable_and_out_of_scope_evidence(tmp_path: Path) -> None:
    def status(doc: str = "README.md") -> str:
        return check_recovery_docs(tmp_path, database=_SOURCE, document=doc)["status"]

    assert status() == "failed"
    assert status("../README.md") == status(str(_EXAMPLE.resolve())) == "unverified"
    path = tmp_path / "README.md"
    path.write_bytes(b"\xff")
    assert status() == "unverified"
    path.write_bytes(_EXAMPLE.read_bytes() + b" " * 262144)
    assert status() == "unverified"
    path.unlink()
    path.symlink_to(tmp_path / "missing")
    assert status() == "unverified"
    (tmp_path / "docs").symlink_to(_EXAMPLE.parent, target_is_directory=True)
    assert status("docs/sqlite-recovery.md") == "unverified"


def test_documented_sequence_restores_an_independent_sqlite_copy(tmp_path: Path) -> None:
    """Replay the fixed example with trusted SQLite APIs, never a Markdown shell."""
    template = _EXAMPLE.read_text(encoding="utf-8")
    (tmp_path / "README.md").write_text(template, encoding="utf-8")
    source = tmp_path / _SOURCE
    source.parent.mkdir()
    folder = tmp_path / "recovery-demo"
    folder.mkdir()
    backup = folder / "snapshot.sqlite"
    restored = folder / "restored.sqlite"
    assert check_recovery_docs(tmp_path, database=_SOURCE)["status"] == "passed"
    assert backup.relative_to(tmp_path).as_posix() in template
    assert restored.relative_to(tmp_path).as_posix() in template
    with closing(sqlite3.connect(source)) as db:
        db.execute("CREATE TABLE drafts (title TEXT)")
        db.execute("INSERT INTO drafts VALUES ('before')")
        db.commit()
        with closing(sqlite3.connect(backup)) as snapshot:
            db.backup(snapshot)
            db.execute("UPDATE drafts SET title='after'")
            db.commit()
            with closing(sqlite3.connect(restored)) as copy:
                snapshot.backup(copy)
                assert copy.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
                assert copy.execute("SELECT title FROM drafts").fetchall() == [("before",)]
        assert db.execute("SELECT title FROM drafts").fetchall() == [("after",)]


def test_launch_card_runs_outside_product_and_does_not_execute_markdown(tmp_path: Path) -> None:
    card = LaunchCard(project_slug="demo", fast_check_commands=[recovery_fast_check(_SOURCE)])
    doc = tmp_path / "README.md"
    assert run_local_fast_checks(tmp_path).checks == []
    for text, code in [
        ("No instructions", 1),
        ("backup tool unknown", 2),
        (_fence("touch must-not-exist", _BACKUP, _RESTORE, _VERIFY), 0),
    ]:
        doc.write_text(text, encoding="utf-8")
        report = run_local_fast_checks(tmp_path, launch_card=card)
        item, = report.checks
        assert report.passed == (code == 0)
        assert item.exit_code == code
        assert json.loads(item.output_excerpt)["status"] == ["passed", "failed", "unverified"][code]
        assert not (tmp_path / "must-not-exist").exists()
