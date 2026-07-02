"""
Shared fixtures for the ea_scripts test suite.

FakeDatabase is an independent in-memory reimplementation of the Database
public interface (see ea_scripts/db.py). It lets sync.py and cli.py be
tested without a real MariaDB connection. ea_scripts/db.py itself is tested
separately in test_db.py against a mocked pymysql connection, so the SQL
layer and this fake are verified independently of each other.
"""
from pathlib import Path

import pytest

from ea_scripts.local_db import LocalDB
from ea_scripts.models import Group, Script


class FakeDatabase:
    """In-memory stand-in for ea_scripts.db.Database, same public contract."""

    def __init__(self):
        self._groups: dict[str, Group] = {}      # name -> Group
        self._scripts: dict[tuple[str, str], Script] = {}  # (group, name) -> Script
        self._next_id = 1

    def _new_uuid(self) -> str:
        uid = f"{{FAKE-{self._next_id:08d}}}"
        self._next_id += 1
        return uid

    # ── Groups ───────────────────────────────────────────────────────────
    def list_groups(self) -> list[Group]:
        return sorted(self._groups.values(), key=lambda g: g.name)

    def count_scripts_per_group(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for s in self._scripts.values():
            counts[s.group_uuid] = counts.get(s.group_uuid, 0) + 1
        return counts

    def get_group(self, name: str):
        return self._groups.get(name)

    def create_group(self, name: str) -> Group:
        if name in self._groups:
            raise ValueError(f"Group '{name}' already exists.")
        group = Group(uuid=self._new_uuid(), name=name)
        self._groups[name] = group
        return group

    def rename_group(self, old_name: str, new_name: str):
        if old_name not in self._groups:
            raise ValueError(f"Group '{old_name}' not found.")
        if new_name in self._groups:
            raise ValueError(f"Group '{new_name}' already exists.")
        group = self._groups.pop(old_name)
        group.name = new_name
        self._groups[new_name] = group
        for key in list(self._scripts):
            if key[0] == old_name:
                script = self._scripts.pop(key)
                script.group_name = new_name
                self._scripts[(new_name, key[1])] = script

    def delete_group(self, name: str, cascade: bool = False):
        if name not in self._groups:
            raise ValueError(f"Group '{name}' not found.")
        own_scripts = [k for k in self._scripts if k[0] == name]
        if own_scripts and not cascade:
            raise ValueError(
                f"Group '{name}' contains {len(own_scripts)} script(s). "
                "Use --cascade to delete them together with the group."
            )
        for k in own_scripts:
            del self._scripts[k]
        del self._groups[name]

    # ── Scripts ──────────────────────────────────────────────────────────
    def list_scripts(self, group_name=None) -> list[Script]:
        if group_name is not None:
            if group_name not in self._groups:
                raise ValueError(f"Group '{group_name}' not found.")
            scripts = [s for k, s in self._scripts.items() if k[0] == group_name]
        else:
            scripts = list(self._scripts.values())
        return sorted(scripts, key=lambda s: (s.group_name, s.name))

    def get_script(self, group_name: str, script_name: str):
        if group_name not in self._groups:
            raise ValueError(f"Group '{group_name}' not found.")
        return self._scripts.get((group_name, script_name))

    def push_script(self, group_name: str, script_name: str, language: str, content: str) -> Script:
        group = self._groups.get(group_name) or self.create_group(group_name)
        existing = self._scripts.get((group_name, script_name))
        uid = existing.uuid if existing else self._new_uuid()
        script = Script(
            uuid=uid,
            group_uuid=group.uuid,
            group_name=group_name,
            name=script_name,
            language=language,
            script_type='Internal',
            content=content,
        )
        self._scripts[(group_name, script_name)] = script
        return script

    def delete_script(self, group_name: str, script_name: str):
        key = (group_name, script_name)
        if key not in self._scripts:
            raise ValueError(f"Script '{script_name}' not found in group '{group_name}'.")
        del self._scripts[key]

    def close(self):
        """No-op: matches Database.close() so AppContext.close() can call it unconditionally."""


@pytest.fixture
def fake_db() -> FakeDatabase:
    return FakeDatabase()


@pytest.fixture
def local_db(tmp_path: Path) -> LocalDB:
    db = LocalDB(str(tmp_path / "ea_sync_test.db"))
    yield db
    db.close()


@pytest.fixture
def scripts_dir(tmp_path: Path) -> Path:
    """An empty scripts root directory under tmp_path."""
    d = tmp_path / "scripts"
    d.mkdir()
    return d


def write_script(root: Path, group: str, name: str, content: str, ext: str = '.js') -> Path:
    """Helper: write <root>/<group>/<name><ext> with *content*, creating dirs."""
    group_dir = root / group
    group_dir.mkdir(parents=True, exist_ok=True)
    path = group_dir / f"{name}{ext}"
    path.write_text(content, encoding='utf-8')
    return path
