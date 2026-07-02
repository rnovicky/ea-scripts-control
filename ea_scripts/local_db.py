"""
SQLite-backed store for sync state.

Records the checksums and timestamp of every push/pull as a local audit
trail. 'sync status' does not read from this store -- it recomputes
in-sync/modified/local-only/db-only directly from disk and DB content.
"""
import sqlite3

from .models import SyncEntry


class LocalDB:
    """Persistent sync-state store backed by a local SQLite file."""

    def __init__(self, path: str):
        self.conn = sqlite3.connect(path)
        self._init_schema()

    def _init_schema(self):
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS sync_state (
                group_name     TEXT    NOT NULL,
                script_name    TEXT    NOT NULL,
                file_path      TEXT,
                db_checksum    TEXT,
                local_checksum TEXT,
                last_synced    TEXT,
                PRIMARY KEY (group_name, script_name)
            )
        """)
        self.conn.commit()

    # ── CRUD ───────────────────────────────────────────────────────────────────

    def upsert(self, entry: SyncEntry):
        """Insert or replace a sync entry."""
        self.conn.execute(
            """
            INSERT INTO sync_state
                (group_name, script_name, file_path, db_checksum, local_checksum, last_synced)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(group_name, script_name) DO UPDATE SET
                file_path      = excluded.file_path,
                db_checksum    = excluded.db_checksum,
                local_checksum = excluded.local_checksum,
                last_synced    = excluded.last_synced
            """,
            (
                entry.group_name,
                entry.script_name,
                entry.file_path,
                entry.db_checksum,
                entry.local_checksum,
                entry.last_synced,
            ),
        )
        self.conn.commit()

    def close(self):
        self.conn.close()
