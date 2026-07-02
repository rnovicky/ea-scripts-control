"""
MariaDB access layer for the t_script table.

All public methods raise ValueError for logical errors (not found, duplicate)
so callers can convert them to user-facing messages as appropriate.
"""
import uuid
import xml.etree.ElementTree as ET
from typing import Optional

import pymysql
import pymysql.cursors

from .models import CATEGORY_GROUP, CATEGORY_SCRIPT, Group, Script


# ── Internal helpers ───────────────────────────────────────────────────────────

def _new_uuid() -> str:
    """Generate a UUID in the format Sparx EA expects: {XXXXXXXX-...} upper-case."""
    return '{' + str(uuid.uuid4()).upper() + '}'


def _build_group_notes() -> str:
    return '<Group Type="NORMAL" Notes=""/>'


def _build_script_notes(name: str, language: str, script_type: str = 'Internal') -> str:
    """Build the Notes XML string for a script row."""
    # ET.Element handles XML escaping of attribute values automatically.
    el = ET.Element('Script')
    el.set('Name', name)
    el.set('Type', script_type)
    el.set('Language', language)
    return ET.tostring(el, encoding='unicode')


def _parse_script_notes(notes: str) -> tuple[str, str, str]:
    """
    Parse a script Notes XML string.
    Returns (name, script_type, language).  Falls back to safe defaults on error.
    """
    try:
        root = ET.fromstring(notes)
        return (
            root.get('Name', ''),
            root.get('Type', 'Internal'),
            root.get('Language', 'JavaScript'),
        )
    except ET.ParseError:
        return '', 'Internal', 'JavaScript'


# ── Database class ─────────────────────────────────────────────────────────────

class Database:
    """Thin wrapper around the MariaDB t_script table."""

    def __init__(self, host: str, port: int, user: str, password: str, database: str):
        self.conn = pymysql.connect(
            host=host,
            port=port,
            user=user,
            password=password,
            database=database,
            charset='utf8mb4',
            cursorclass=pymysql.cursors.Cursor,
        )

    def close(self):
        self.conn.close()

    # ── Groups ─────────────────────────────────────────────────────────────────

    def list_groups(self) -> list[Group]:
        """Return all groups sorted by name."""
        with self.conn.cursor() as cur:
            cur.execute(
                "SELECT ScriptName, Script FROM t_script "
                "WHERE ScriptCategory = %s ORDER BY Script",
                (CATEGORY_GROUP,),
            )
            return [Group(uuid=row[0], name=row[1]) for row in cur.fetchall()]

    def count_scripts_per_group(self) -> dict[str, int]:
        """Return a mapping of group_uuid -> script count (single query)."""
        with self.conn.cursor() as cur:
            cur.execute(
                "SELECT ScriptAuthor, COUNT(*) FROM t_script "
                "WHERE ScriptCategory = %s GROUP BY ScriptAuthor",
                (CATEGORY_SCRIPT,),
            )
            return {row[0]: row[1] for row in cur.fetchall()}

    def get_group(self, name: str) -> Optional[Group]:
        """Return the group with the given name, or None."""
        with self.conn.cursor() as cur:
            cur.execute(
                "SELECT ScriptName, Script FROM t_script "
                "WHERE ScriptCategory = %s AND Script = %s",
                (CATEGORY_GROUP, name),
            )
            row = cur.fetchone()
        return Group(uuid=row[0], name=row[1]) if row else None

    def create_group(self, name: str) -> Group:
        """
        Create a new group.
        Raises ValueError if a group with that name already exists.
        """
        if self.get_group(name):
            raise ValueError(f"Group '{name}' already exists.")
        gid = _new_uuid()
        with self.conn.cursor() as cur:
            cur.execute(
                "INSERT INTO t_script (ScriptCategory, ScriptName, ScriptAuthor, Notes, Script) "
                "VALUES (%s, %s, %s, %s, %s)",
                (CATEGORY_GROUP, gid, '', _build_group_notes(), name),
            )
        self.conn.commit()
        return Group(uuid=gid, name=name)

    def rename_group(self, old_name: str, new_name: str):
        """
        Rename a group.
        Raises ValueError if old_name does not exist or new_name is already taken.
        """
        if not self.get_group(old_name):
            raise ValueError(f"Group '{old_name}' not found.")
        if self.get_group(new_name):
            raise ValueError(f"Group '{new_name}' already exists.")
        with self.conn.cursor() as cur:
            cur.execute(
                "UPDATE t_script SET Script = %s "
                "WHERE ScriptCategory = %s AND Script = %s",
                (new_name, CATEGORY_GROUP, old_name),
            )
        self.conn.commit()

    def delete_group(self, name: str, cascade: bool = False):
        """
        Delete a group.
        Raises ValueError if the group is not found or contains scripts and
        cascade=False.
        """
        group = self.get_group(name)
        if not group:
            raise ValueError(f"Group '{name}' not found.")
        scripts = self._list_scripts_by_group_uuid(group.uuid)
        if scripts and not cascade:
            raise ValueError(
                f"Group '{name}' contains {len(scripts)} script(s). "
                "Use --cascade to delete them together with the group."
            )
        with self.conn.cursor() as cur:
            if cascade:
                cur.execute(
                    "DELETE FROM t_script WHERE ScriptCategory = %s AND ScriptAuthor = %s",
                    (CATEGORY_SCRIPT, group.uuid),
                )
            cur.execute(
                "DELETE FROM t_script WHERE ScriptCategory = %s AND Script = %s",
                (CATEGORY_GROUP, name),
            )
        self.conn.commit()

    # ── Scripts ────────────────────────────────────────────────────────────────

    def _list_scripts_by_group_uuid(self, group_uuid: str) -> list[Script]:
        """Low-level: fetch script rows for a known group UUID."""
        with self.conn.cursor() as cur:
            cur.execute(
                "SELECT ScriptName, ScriptAuthor, Notes, Script FROM t_script "
                "WHERE ScriptCategory = %s AND ScriptAuthor = %s",
                (CATEGORY_SCRIPT, group_uuid),
            )
            rows = cur.fetchall()
        return self._rows_to_scripts(rows, group_uuid=group_uuid)

    def _rows_to_scripts(
        self,
        rows,
        group_uuid: Optional[str] = None,
        group_name_map: Optional[dict[str, str]] = None,
    ) -> list[Script]:
        result = []
        for uid, g_uuid, notes, content in rows:
            name, stype, lang = _parse_script_notes(notes)
            gname = ''
            if group_name_map:
                gname = group_name_map.get(g_uuid, '?')
            result.append(Script(
                uuid=uid,
                group_uuid=g_uuid,
                group_name=gname,
                name=name,
                language=lang,
                script_type=stype,
                content=content,
            ))
        return result

    def list_scripts(self, group_name: Optional[str] = None) -> list[Script]:
        """
        Return scripts sorted by (group_name, script_name).
        Optionally filter to a single group.
        Raises ValueError if the requested group does not exist.
        """
        # Build UUID -> name map for all groups in one query.
        groups = {g.uuid: g.name for g in self.list_groups()}

        if group_name is not None:
            group = self.get_group(group_name)
            if not group:
                raise ValueError(f"Group '{group_name}' not found.")
            with self.conn.cursor() as cur:
                cur.execute(
                    "SELECT ScriptName, ScriptAuthor, Notes, Script FROM t_script "
                    "WHERE ScriptCategory = %s AND ScriptAuthor = %s",
                    (CATEGORY_SCRIPT, group.uuid),
                )
                rows = cur.fetchall()
        else:
            with self.conn.cursor() as cur:
                cur.execute(
                    "SELECT ScriptName, ScriptAuthor, Notes, Script FROM t_script "
                    "WHERE ScriptCategory = %s",
                    (CATEGORY_SCRIPT,),
                )
                rows = cur.fetchall()

        scripts = self._rows_to_scripts(rows, group_name_map=groups)
        return sorted(scripts, key=lambda s: (s.group_name, s.name))

    def get_script(self, group_name: str, script_name: str) -> Optional[Script]:
        """
        Return a single script by group name + script name, or None.
        We load all scripts for the group and match in Python to avoid
        fragile LIKE-based XML parsing in SQL.
        """
        group = self.get_group(group_name)
        if not group:
            raise ValueError(f"Group '{group_name}' not found.")
        scripts = self._list_scripts_by_group_uuid(group.uuid)
        for s in scripts:
            if s.name == script_name:
                s.group_name = group_name
                return s
        return None

    def push_script(
        self,
        group_name: str,
        script_name: str,
        language: str,
        content: str,
    ) -> Script:
        """
        Insert or update a script.
        If the group does not exist it is created automatically.
        Returns the resulting Script object.
        """
        group = self.get_group(group_name) or self.create_group(group_name)
        existing = self.get_script(group_name, script_name)
        notes = _build_script_notes(script_name, language)

        with self.conn.cursor() as cur:
            if existing:
                cur.execute(
                    "UPDATE t_script SET Script = %s, Notes = %s WHERE ScriptName = %s",
                    (content, notes, existing.uuid),
                )
                uid = existing.uuid
            else:
                uid = _new_uuid()
                cur.execute(
                    "INSERT INTO t_script "
                    "(ScriptCategory, ScriptName, ScriptAuthor, Notes, Script) "
                    "VALUES (%s, %s, %s, %s, %s)",
                    (CATEGORY_SCRIPT, uid, group.uuid, notes, content),
                )
        self.conn.commit()
        return Script(
            uuid=uid,
            group_uuid=group.uuid,
            group_name=group_name,
            name=script_name,
            language=language,
            script_type='Internal',
            content=content,
        )

    def delete_script(self, group_name: str, script_name: str):
        """
        Delete a script.
        Raises ValueError if the group or script is not found.
        """
        script = self.get_script(group_name, script_name)
        if not script:
            raise ValueError(f"Script '{script_name}' not found in group '{group_name}'.")
        with self.conn.cursor() as cur:
            cur.execute("DELETE FROM t_script WHERE ScriptName = %s", (script.uuid,))
        self.conn.commit()
