"""
Synchronization logic between a local directory tree and the MariaDB database.

Expected directory layout:
    <root>/
        <GroupName>/
            <script-name>.js
            <script-name>.vbs
            ...

Folder name  = EA group name
File stem    = EA script name
Extension    = determines language (.js → JavaScript, .vbs → VBScript)
"""
import hashlib
from datetime import datetime, timezone
from pathlib import Path

from .db import Database
from .local_db import LocalDB
from .models import LANG_MAP, EXT_MAP, SyncEntry


# ── Helpers ────────────────────────────────────────────────────────────────────

def normalize_line_endings(content: str) -> str:
    """
    Normalize all line endings to LF (\\n).

    EA stores scripts with CRLF (\\r\\n).  Without normalization, writing
    CRLF content via Python's text-mode write on Windows would translate
    every \\n to \\r\\n, turning \\r\\n into \\r\\r\\n and producing doubled
    blank lines in the saved file.  Stripping the CR first prevents this.
    """
    return content.replace('\r\n', '\n').replace('\r', '\n')


def checksum(content: str) -> str:
    """Return the SHA-256 hex digest of a UTF-8 string."""
    return hashlib.sha256(content.encode('utf-8')).hexdigest()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def scan_directory(directory: str) -> dict[tuple[str, str], Path]:
    """
    Walk *directory* and collect all script files.

    Returns a dict mapping (group_name, script_name) → Path.
    Only files with extensions listed in LANG_MAP are included.
    Non-directory entries at the top level are ignored.
    """
    result: dict[tuple[str, str], Path] = {}
    base = Path(directory)
    if not base.is_dir():
        return result
    for group_dir in sorted(base.iterdir()):
        if not group_dir.is_dir():
            continue
        for script_file in sorted(group_dir.iterdir()):
            if script_file.suffix.lower() in LANG_MAP:
                result[(group_dir.name, script_file.stem)] = script_file
    return result


# ── Status ─────────────────────────────────────────────────────────────────────

def sync_status(directory: str, db: Database) -> list[SyncEntry]:
    """
    Compare all scripts found on disk and in the database.

    Returns a list of SyncEntry objects, each with a ``status`` field:

    ``in-sync``     Both exist and content is identical.
    ``modified``    Both exist but content differs.
    ``local-only``  File on disk, no matching DB record.
    ``db-only``     DB record exists, no matching file on disk.
    """
    local_files = scan_directory(directory)
    db_scripts = {(s.group_name, s.name): s for s in db.list_scripts()}

    all_keys = sorted(set(local_files) | set(db_scripts))
    result: list[SyncEntry] = []

    for group_name, script_name in all_keys:
        key = (group_name, script_name)
        entry = SyncEntry(group_name=group_name, script_name=script_name)

        in_local = key in local_files
        in_db    = key in db_scripts

        if in_local:
            content = local_files[key].read_text(encoding='utf-8')
            entry.local_checksum = checksum(content)
            entry.file_path = str(local_files[key])

        if in_db:
            entry.db_checksum = checksum(db_scripts[key].content)

        if in_local and in_db:
            entry.status = 'in-sync' if entry.local_checksum == entry.db_checksum else 'modified'
        elif in_local:
            entry.status = 'local-only'
        else:
            entry.status = 'db-only'

        result.append(entry)

    return result


# ── Push ───────────────────────────────────────────────────────────────────────

def sync_push(
    directory: str,
    db: Database,
    local_db: LocalDB,
    dry_run: bool = False,
) -> list[tuple[str, str, str]]:
    """
    Upload out-of-sync local scripts to the database.

    Only scripts that differ from the DB (or are missing from it) are pushed.
    In-sync scripts are skipped.  Groups are created automatically when they
    do not yet exist.  Sync state is recorded in the local SQLite DB after
    each successful push.

    Returns a list of (group_name, script_name, action) tuples where action is
    ``'insert'`` or ``'update'``.  When *dry_run* is True no changes are made.
    """
    local_files = scan_directory(directory)
    db_scripts  = {(s.group_name, s.name): s for s in db.list_scripts()}
    actions: list[tuple[str, str, str]] = []

    for (group_name, script_name), path in sorted(local_files.items()):
        lang    = LANG_MAP[path.suffix.lower()]
        content = path.read_text(encoding='utf-8')

        existing = db_scripts.get((group_name, script_name))
        if existing and checksum(content) == checksum(existing.content):
            continue

        action = 'update' if existing else 'insert'

        if not dry_run:
            db.push_script(group_name, script_name, lang, content)
            cs = checksum(content)
            local_db.upsert(SyncEntry(
                group_name=group_name,
                script_name=script_name,
                file_path=str(path),
                db_checksum=cs,
                local_checksum=cs,
                last_synced=_now_iso(),
            ))

        actions.append((group_name, script_name, action))

    return actions


# ── Pull ───────────────────────────────────────────────────────────────────────

def sync_pull(
    directory: str,
    db: Database,
    local_db: LocalDB,
    dry_run: bool = False,
) -> list[tuple[str, str, str]]:
    """
    Download every script from the database into *directory*.

    - Creates the group sub-directory if it does not exist.
    - Overwrites existing files.
    - Sync state is recorded in the local SQLite DB after each successful pull.

    Returns a list of (group_name, script_name, action) tuples where action is
    ``'create'`` or ``'overwrite'``.  When *dry_run* is True no files are written.
    """
    base    = Path(directory)
    scripts = db.list_scripts()
    actions: list[tuple[str, str, str]] = []

    for script in scripts:
        ext        = EXT_MAP.get(script.language.lower(), '.js')
        file_path  = base / script.group_name / f"{script.name}{ext}"
        normalized = normalize_line_endings(script.content)

        if file_path.exists() and checksum(file_path.read_text(encoding='utf-8')) == checksum(normalized):
            continue

        action = 'overwrite' if file_path.exists() else 'create'

        if not dry_run:
            file_path.parent.mkdir(parents=True, exist_ok=True)
            file_path.write_text(normalized, encoding='utf-8')
            cs = checksum(normalized)
            local_db.upsert(SyncEntry(
                group_name=script.group_name,
                script_name=script.name,
                file_path=str(file_path),
                db_checksum=cs,
                local_checksum=cs,
                last_synced=_now_iso(),
            ))

        actions.append((script.group_name, script.name, action))

    return sorted(actions)
