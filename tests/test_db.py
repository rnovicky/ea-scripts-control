"""
Tests for ea_scripts/db.py.

Two layers are tested:
  1. The pure Notes-XML helpers (_build_script_notes / _parse_script_notes) --
     no DB involved, these are exercised directly.
  2. The Database class's SQL layer, using a hand-written FakeCursor/
     FakeConnection pair that understands the small, fixed set of queries
     db.py issues (matched by substring, not a real SQL engine). This lets
     us verify insert/update/error-branch behaviour end-to-end without a
     live MariaDB connection, while keeping the fake dumb enough that it
     can't accidentally reimplement (and therefore mask bugs in) db.py's
     own decision logic.
"""
import pytest

from ea_scripts.db import (
    Database,
    _build_group_notes,
    _build_script_notes,
    _parse_script_notes,
)


# ── Notes XML helpers ────────────────────────────────────────────────────────

def test_build_group_notes():
    assert _build_group_notes() == '<Group Type="NORMAL" Notes=""/>'


def test_build_script_notes_basic():
    xml = _build_script_notes('my-script', 'JavaScript')
    name, stype, lang = _parse_script_notes(xml)
    assert (name, stype, lang) == ('my-script', 'Internal', 'JavaScript')


def test_build_script_notes_escapes_special_characters():
    tricky_name = 'a & b <c> "d" \'e\''
    xml = _build_script_notes(tricky_name, 'VBScript')
    assert '<Script' in xml  # well-formed element, not raw concatenation
    name, _, lang = _parse_script_notes(xml)
    assert name == tricky_name
    assert lang == 'VBScript'


def test_parse_script_notes_falls_back_on_invalid_xml():
    name, stype, lang = _parse_script_notes('not valid xml <<<')
    assert (name, stype, lang) == ('', 'Internal', 'JavaScript')


def test_parse_script_notes_missing_attributes_use_defaults():
    name, stype, lang = _parse_script_notes('<Script/>')
    assert name == ''
    assert stype == 'Internal'
    assert lang == 'JavaScript'


# ── Fake pymysql layer ───────────────────────────────────────────────────────

CATEGORY_GROUP = '3955A83E-9E54-4810-8053-FACC68CD4782'
CATEGORY_SCRIPT = '605A62F7-BCD0-4845-A8D0-7DC45B4D2E3F'


class FakeCursor:
    def __init__(self, conn):
        self.conn = conn
        self._results = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=()):
        s = ' '.join(sql.split())
        rows = self.conn.rows
        self._results = []

        if s.startswith("SELECT ScriptName, Script FROM t_script") and "ORDER BY Script" in s:
            (category,) = params
            self._results = sorted(
                ((r['ScriptName'], r['Script']) for r in rows if r['ScriptCategory'] == category),
                key=lambda t: t[1],
            )
        elif s.startswith("SELECT ScriptName, Script FROM t_script") and "AND Script = %s" in s:
            category, name = params
            self._results = [
                (r['ScriptName'], r['Script']) for r in rows
                if r['ScriptCategory'] == category and r['Script'] == name
            ]
        elif s.startswith("SELECT ScriptAuthor, COUNT(*) FROM t_script"):
            (category,) = params
            counts: dict[str, int] = {}
            for r in rows:
                if r['ScriptCategory'] == category:
                    counts[r['ScriptAuthor']] = counts.get(r['ScriptAuthor'], 0) + 1
            self._results = list(counts.items())
        elif s.startswith("SELECT ScriptName, ScriptAuthor, Notes, Script FROM t_script") and "AND ScriptAuthor = %s" in s:
            category, group_uuid = params
            self._results = [
                (r['ScriptName'], r['ScriptAuthor'], r['Notes'], r['Script']) for r in rows
                if r['ScriptCategory'] == category and r['ScriptAuthor'] == group_uuid
            ]
        elif s.startswith("SELECT ScriptName, ScriptAuthor, Notes, Script FROM t_script"):
            (category,) = params
            self._results = [
                (r['ScriptName'], r['ScriptAuthor'], r['Notes'], r['Script']) for r in rows
                if r['ScriptCategory'] == category
            ]
        elif s.startswith("INSERT INTO t_script"):
            category, uid, author, notes, content = params
            rows.append({
                'ScriptCategory': category, 'ScriptName': uid,
                'ScriptAuthor': author, 'Notes': notes, 'Script': content,
            })
        elif s.startswith("UPDATE t_script SET Script = %s, Notes = %s"):
            content, notes, uid = params
            for r in rows:
                if r['ScriptName'] == uid:
                    r['Script'], r['Notes'] = content, notes
        elif s.startswith("UPDATE t_script SET Script = %s"):
            new_name, category, old_name = params
            for r in rows:
                if r['ScriptCategory'] == category and r['Script'] == old_name:
                    r['Script'] = new_name
        elif s.startswith("DELETE FROM t_script WHERE ScriptCategory = %s AND ScriptAuthor = %s"):
            category, group_uuid = params
            self.conn.rows = [
                r for r in rows if not (r['ScriptCategory'] == category and r['ScriptAuthor'] == group_uuid)
            ]
        elif s.startswith("DELETE FROM t_script WHERE ScriptCategory = %s AND Script = %s"):
            category, name = params
            self.conn.rows = [
                r for r in rows if not (r['ScriptCategory'] == category and r['Script'] == name)
            ]
        elif s.startswith("DELETE FROM t_script WHERE ScriptName = %s"):
            (uid,) = params
            self.conn.rows = [r for r in rows if r['ScriptName'] != uid]
        else:
            raise AssertionError(f"FakeCursor: unhandled SQL: {s!r}")

    def fetchone(self):
        return self._results[0] if self._results else None

    def fetchall(self):
        return self._results


class FakeConnection:
    def __init__(self):
        self.rows: list[dict] = []
        self.commits = 0

    def cursor(self):
        return FakeCursor(self)

    def commit(self):
        self.commits += 1

    def close(self):
        pass


@pytest.fixture
def db(monkeypatch) -> Database:
    fake_conn = FakeConnection()
    monkeypatch.setattr('ea_scripts.db.pymysql.connect', lambda **kwargs: fake_conn)
    return Database(host='x', port=3306, user='u', password='p', database='d')


# ── Groups ───────────────────────────────────────────────────────────────────

def test_create_group_then_get_group(db):
    created = db.create_group('JustADev')
    fetched = db.get_group('JustADev')
    assert fetched.uuid == created.uuid
    assert fetched.name == 'JustADev'


def test_create_group_raises_if_already_exists(db):
    db.create_group('Dup')
    with pytest.raises(ValueError, match='already exists'):
        db.create_group('Dup')


def test_get_group_returns_none_when_missing(db):
    assert db.get_group('Nope') is None


def test_list_groups_sorted_by_name(db):
    db.create_group('Zeta')
    db.create_group('Alpha')
    names = [g.name for g in db.list_groups()]
    assert names == ['Alpha', 'Zeta']


def test_rename_group_updates_name_and_keeps_scripts(db):
    db.create_group('Old')
    db.push_script('Old', 's', 'JavaScript', 'content')

    db.rename_group('Old', 'New')

    assert db.get_group('Old') is None
    assert db.get_group('New') is not None
    assert db.get_script('New', 's').content == 'content'


def test_rename_group_raises_if_old_missing(db):
    with pytest.raises(ValueError, match='not found'):
        db.rename_group('Ghost', 'New')


def test_rename_group_raises_if_new_taken(db):
    db.create_group('A')
    db.create_group('B')
    with pytest.raises(ValueError, match='already exists'):
        db.rename_group('A', 'B')


def test_delete_group_refuses_when_non_empty_without_cascade(db):
    db.create_group('G')
    db.push_script('G', 's', 'JavaScript', 'content')
    with pytest.raises(ValueError, match='cascade'):
        db.delete_group('G')


def test_delete_group_cascade_removes_scripts_too(db):
    db.create_group('G')
    db.push_script('G', 's', 'JavaScript', 'content')

    db.delete_group('G', cascade=True)

    assert db.get_group('G') is None


def test_delete_group_raises_if_missing(db):
    with pytest.raises(ValueError, match='not found'):
        db.delete_group('Ghost')


def test_count_scripts_per_group(db):
    g = db.create_group('G')
    db.push_script('G', 's1', 'JavaScript', 'a')
    db.push_script('G', 's2', 'JavaScript', 'b')
    assert db.count_scripts_per_group() == {g.uuid: 2}


# ── Scripts ──────────────────────────────────────────────────────────────────

def test_push_script_inserts_when_new(db):
    script = db.push_script('G', 's', 'JavaScript', 'content')
    assert script.name == 's'
    assert db.get_script('G', 's').content == 'content'


def test_push_script_updates_when_existing_preserves_uuid(db):
    first = db.push_script('G', 's', 'JavaScript', 'v1')
    second = db.push_script('G', 's', 'JavaScript', 'v2')

    assert first.uuid == second.uuid
    assert db.get_script('G', 's').content == 'v2'


def test_push_script_creates_group_automatically(db):
    assert db.get_group('AutoGroup') is None
    db.push_script('AutoGroup', 's', 'JavaScript', 'content')
    assert db.get_group('AutoGroup') is not None


def test_get_script_raises_if_group_missing(db):
    with pytest.raises(ValueError, match='not found'):
        db.get_script('Ghost', 's')


def test_get_script_returns_none_if_script_missing(db):
    db.create_group('G')
    assert db.get_script('G', 'nope') is None


def test_list_scripts_filtered_by_group(db):
    db.push_script('G1', 'a', 'JavaScript', 'x')
    db.push_script('G2', 'b', 'JavaScript', 'y')

    scripts = db.list_scripts('G1')

    assert [s.name for s in scripts] == ['a']


def test_list_scripts_raises_if_group_missing(db):
    with pytest.raises(ValueError, match='not found'):
        db.list_scripts('Ghost')


def test_list_scripts_all_sorted_by_group_then_name(db):
    db.push_script('B', 'z', 'JavaScript', 'x')
    db.push_script('A', 'y', 'JavaScript', 'x')
    db.push_script('A', 'x', 'JavaScript', 'x')

    scripts = db.list_scripts()

    assert [(s.group_name, s.name) for s in scripts] == [('A', 'x'), ('A', 'y'), ('B', 'z')]


def test_delete_script_removes_it(db):
    db.push_script('G', 's', 'JavaScript', 'content')
    db.delete_script('G', 's')
    assert db.get_script('G', 's') is None


def test_delete_script_raises_if_missing(db):
    db.create_group('G')
    with pytest.raises(ValueError, match='not found'):
        db.delete_script('G', 'ghost')


def test_push_script_persists_language_in_notes(db):
    db.push_script('G', 's', 'VBScript', 'content')
    assert db.get_script('G', 's').language == 'VBScript'
