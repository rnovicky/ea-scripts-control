"""Tests for ea_scripts/local_db.py -- the SQLite sync-state store."""
from pathlib import Path

from ea_scripts.local_db import LocalDB
from ea_scripts.models import SyncEntry


def _checksum_for(db: LocalDB, group_name: str, script_name: str) -> str | None:
    row = db.conn.execute(
        "SELECT db_checksum FROM sync_state WHERE group_name = ? AND script_name = ?",
        (group_name, script_name),
    ).fetchone()
    return row[0] if row else None


def test_upsert_inserts_new_entry(tmp_path: Path):
    db = LocalDB(str(tmp_path / "state.db"))
    db.upsert(SyncEntry(
        group_name='G', script_name='s', file_path='scripts/G/s.js',
        db_checksum='abc', local_checksum='abc', last_synced='2026-01-01T00:00:00+00:00',
    ))
    assert _checksum_for(db, 'G', 's') == 'abc'
    db.close()


def test_upsert_replaces_existing_entry(tmp_path: Path):
    db = LocalDB(str(tmp_path / "state.db"))
    db.upsert(SyncEntry(group_name='G', script_name='s', db_checksum='old'))
    db.upsert(SyncEntry(group_name='G', script_name='s', db_checksum='new'))

    rows = db.conn.execute("SELECT db_checksum FROM sync_state").fetchall()

    assert len(rows) == 1
    assert rows[0][0] == 'new'
    db.close()


def test_upsert_keeps_distinct_group_script_pairs(tmp_path: Path):
    db = LocalDB(str(tmp_path / "state.db"))
    db.upsert(SyncEntry(group_name='G', script_name='a', db_checksum='1'))
    db.upsert(SyncEntry(group_name='G', script_name='b', db_checksum='2'))

    rows = db.conn.execute("SELECT * FROM sync_state").fetchall()

    assert len(rows) == 2
    db.close()


def test_schema_is_idempotent_across_reconnects(tmp_path: Path):
    path = str(tmp_path / "state.db")
    db1 = LocalDB(path)
    db1.upsert(SyncEntry(group_name='G', script_name='s', db_checksum='x'))
    db1.close()

    db2 = LocalDB(path)  # re-opening must not fail or wipe data
    assert _checksum_for(db2, 'G', 's') == 'x'
    db2.close()
