"""
Shared data models and constants.
"""
from dataclasses import dataclass

# Fixed ScriptCategory GUIDs used by Sparx EA to distinguish record types.
CATEGORY_GROUP  = '3955A83E-9E54-4810-8053-FACC68CD4782'
CATEGORY_SCRIPT = '605A62F7-BCD0-4845-A8D0-7DC45B4D2E3F'

# File extension → EA language name.
LANG_MAP: dict[str, str] = {
    '.js':  'JavaScript',
    '.vbs': 'VBScript',
}

# EA language name (lower-case) → preferred file extension.
EXT_MAP: dict[str, str] = {lang.lower(): ext for ext, lang in LANG_MAP.items()}


@dataclass
class Group:
    uuid: str   # ScriptName column — the UUID primary key of the group row
    name: str   # Script column    — the human-readable group name


@dataclass
class Script:
    uuid:        str
    group_uuid:  str
    group_name:  str
    name:        str   # parsed from Notes XML  <Script Name="...">
    language:    str   # parsed from Notes XML  Language="..."
    script_type: str   # parsed from Notes XML  Type="..."  (usually "Internal")
    content:     str   # Script column — the actual script source code


@dataclass
class SyncEntry:
    group_name:     str
    script_name:    str
    file_path:      str | None = None
    db_checksum:    str | None = None    # SHA-256 of DB content at last sync
    local_checksum: str | None = None   # SHA-256 of file content at last sync
    last_synced:    str | None = None   # ISO-8601 timestamp
    status:         str | None = None   # computed by sync.py, never stored
