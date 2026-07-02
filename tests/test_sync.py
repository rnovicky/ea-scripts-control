"""Tests for ea_scripts/sync.py -- directory scanning and push/pull/status logic."""
from pathlib import Path

from ea_scripts.sync import (
    scan_directory,
    checksum,
    normalize_line_endings,
    sync_status,
    sync_push,
    sync_pull,
)
from tests.conftest import write_script


# ── normalize_line_endings / checksum ───────────────────────────────────────

def test_normalize_line_endings_converts_crlf_to_lf():
    assert normalize_line_endings("a\r\nb\r\nc") == "a\nb\nc"


def test_normalize_line_endings_converts_bare_cr_to_lf():
    assert normalize_line_endings("a\rb") == "a\nb"


def test_normalize_line_endings_leaves_lf_untouched():
    assert normalize_line_endings("a\nb\nc") == "a\nb\nc"


def test_checksum_is_deterministic_and_content_sensitive():
    a = checksum("hello")
    b = checksum("hello")
    c = checksum("hello!")
    assert a == b
    assert a != c


def test_checksum_matches_after_line_ending_normalization():
    crlf = "line1\r\nline2"
    lf = "line1\nline2"
    assert checksum(normalize_line_endings(crlf)) == checksum(lf)


# ── scan_directory ───────────────────────────────────────────────────────────

def test_scan_directory_missing_root_returns_empty(tmp_path: Path):
    assert scan_directory(str(tmp_path / "does-not-exist")) == {}


def test_scan_directory_finds_group_scripts(scripts_dir: Path):
    write_script(scripts_dir, "JustADev", "my-helper", "content", ".js")
    write_script(scripts_dir, "JustADev", "legacy", "content", ".vbs")
    write_script(scripts_dir, "Reporting", "generate", "content", ".js")

    result = scan_directory(str(scripts_dir))

    assert set(result.keys()) == {
        ("JustADev", "my-helper"),
        ("JustADev", "legacy"),
        ("Reporting", "generate"),
    }


def test_scan_directory_ignores_unsupported_extensions(scripts_dir: Path):
    write_script(scripts_dir, "JustADev", "my-helper", "content", ".js")
    (scripts_dir / "JustADev" / "notes.txt").write_text("not a script")

    result = scan_directory(str(scripts_dir))

    assert set(result.keys()) == {("JustADev", "my-helper")}


def test_scan_directory_ignores_top_level_files(scripts_dir: Path):
    write_script(scripts_dir, "JustADev", "my-helper", "content", ".js")
    (scripts_dir / "top-level.js").write_text("ignored")

    result = scan_directory(str(scripts_dir))

    assert set(result.keys()) == {("JustADev", "my-helper")}


# ── sync_status ──────────────────────────────────────────────────────────────

def test_sync_status_in_sync(scripts_dir, fake_db):
    write_script(scripts_dir, "G", "s", "same content")
    fake_db.push_script("G", "s", "JavaScript", "same content")

    entries = sync_status(str(scripts_dir), fake_db)

    assert len(entries) == 1
    assert entries[0].status == 'in-sync'


def test_sync_status_modified(scripts_dir, fake_db):
    write_script(scripts_dir, "G", "s", "local content")
    fake_db.push_script("G", "s", "JavaScript", "db content")

    entries = sync_status(str(scripts_dir), fake_db)

    assert entries[0].status == 'modified'


def test_sync_status_local_only(scripts_dir, fake_db):
    write_script(scripts_dir, "G", "s", "content")

    entries = sync_status(str(scripts_dir), fake_db)

    assert entries[0].status == 'local-only'


def test_sync_status_db_only(scripts_dir, fake_db):
    fake_db.push_script("G", "s", "JavaScript", "content")

    entries = sync_status(str(scripts_dir), fake_db)

    assert entries[0].status == 'db-only'


def test_sync_status_empty_when_nothing_on_either_side(scripts_dir, fake_db):
    assert sync_status(str(scripts_dir), fake_db) == []


# ── sync_push ────────────────────────────────────────────────────────────────

def test_sync_push_inserts_new_script(scripts_dir, fake_db, local_db):
    write_script(scripts_dir, "G", "s", "content")

    actions = sync_push(str(scripts_dir), fake_db, local_db)

    assert actions == [("G", "s", "insert")]
    assert fake_db.get_script("G", "s").content == "content"


def test_sync_push_updates_modified_script(scripts_dir, fake_db, local_db):
    fake_db.push_script("G", "s", "JavaScript", "old content")
    write_script(scripts_dir, "G", "s", "new content")

    actions = sync_push(str(scripts_dir), fake_db, local_db)

    assert actions == [("G", "s", "update")]
    assert fake_db.get_script("G", "s").content == "new content"


def test_sync_push_skips_in_sync_script(scripts_dir, fake_db, local_db):
    fake_db.push_script("G", "s", "JavaScript", "same content")
    write_script(scripts_dir, "G", "s", "same content")

    actions = sync_push(str(scripts_dir), fake_db, local_db)

    assert actions == []


def test_sync_push_leaves_db_only_script_untouched(scripts_dir, fake_db, local_db):
    fake_db.push_script("G", "leftover", "JavaScript", "content")
    write_script(scripts_dir, "G", "new-one", "content")

    actions = sync_push(str(scripts_dir), fake_db, local_db)

    assert actions == [("G", "new-one", "insert")]
    assert fake_db.get_script("G", "leftover") is not None


def test_sync_push_creates_missing_group_automatically(scripts_dir, fake_db, local_db):
    write_script(scripts_dir, "NewGroup", "s", "content")

    sync_push(str(scripts_dir), fake_db, local_db)

    assert fake_db.get_group("NewGroup") is not None


def test_sync_push_dry_run_makes_no_changes(scripts_dir, fake_db, local_db):
    write_script(scripts_dir, "G", "s", "content")

    actions = sync_push(str(scripts_dir), fake_db, local_db, dry_run=True)

    assert actions == [("G", "s", "insert")]
    assert fake_db.get_group("G") is None
    assert fake_db.list_scripts() == []


def test_sync_push_mixed_batch_only_reports_changed(scripts_dir, fake_db, local_db):
    fake_db.push_script("G", "unchanged", "JavaScript", "same")
    fake_db.push_script("G", "stale", "JavaScript", "old")
    write_script(scripts_dir, "G", "unchanged", "same")
    write_script(scripts_dir, "G", "stale", "fresh")
    write_script(scripts_dir, "G", "brand-new", "content")

    actions = sync_push(str(scripts_dir), fake_db, local_db)

    assert sorted(actions) == [("G", "brand-new", "insert"), ("G", "stale", "update")]


# ── sync_pull ────────────────────────────────────────────────────────────────

def test_sync_pull_creates_new_file(scripts_dir, fake_db, local_db):
    fake_db.push_script("G", "s", "JavaScript", "content")

    actions = sync_pull(str(scripts_dir), fake_db, local_db)

    assert actions == [("G", "s", "create")]
    assert (scripts_dir / "G" / "s.js").read_text(encoding='utf-8') == "content"


def test_sync_pull_uses_correct_extension_per_language(scripts_dir, fake_db, local_db):
    fake_db.push_script("G", "s", "VBScript", "content")

    sync_pull(str(scripts_dir), fake_db, local_db)

    assert (scripts_dir / "G" / "s.vbs").exists()


def test_sync_pull_overwrites_modified_file(scripts_dir, fake_db, local_db):
    write_script(scripts_dir, "G", "s", "old local content")
    fake_db.push_script("G", "s", "JavaScript", "new db content")

    actions = sync_pull(str(scripts_dir), fake_db, local_db)

    assert actions == [("G", "s", "overwrite")]
    assert (scripts_dir / "G" / "s.js").read_text(encoding='utf-8') == "new db content"


def test_sync_pull_skips_in_sync_file(scripts_dir, fake_db, local_db):
    write_script(scripts_dir, "G", "s", "same content")
    fake_db.push_script("G", "s", "JavaScript", "same content")

    actions = sync_pull(str(scripts_dir), fake_db, local_db)

    assert actions == []


def test_sync_pull_skips_in_sync_file_across_line_endings(scripts_dir, fake_db, local_db):
    write_script(scripts_dir, "G", "s", "line1\nline2")
    fake_db.push_script("G", "s", "JavaScript", "line1\r\nline2")

    actions = sync_pull(str(scripts_dir), fake_db, local_db)

    assert actions == []


def test_sync_pull_leaves_local_only_file_untouched(scripts_dir, fake_db, local_db):
    write_script(scripts_dir, "G", "local-only", "content")
    fake_db.push_script("G", "db-script", "JavaScript", "content")

    sync_pull(str(scripts_dir), fake_db, local_db)

    assert (scripts_dir / "G" / "local-only.js").read_text(encoding='utf-8') == "content"


def test_sync_pull_dry_run_writes_nothing(scripts_dir, fake_db, local_db):
    fake_db.push_script("G", "s", "JavaScript", "content")

    actions = sync_pull(str(scripts_dir), fake_db, local_db, dry_run=True)

    assert actions == [("G", "s", "create")]
    assert not (scripts_dir / "G").exists()


def test_sync_pull_normalizes_crlf_from_db(scripts_dir, fake_db, local_db):
    fake_db.push_script("G", "s", "JavaScript", "line1\r\nline2\r\n")

    sync_pull(str(scripts_dir), fake_db, local_db)

    written = (scripts_dir / "G" / "s.js").read_text(encoding='utf-8')
    assert '\r' not in written
