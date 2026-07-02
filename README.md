# EA Scripts Control

A command-line tool for managing **Sparx Enterprise Architect** scripts stored in a
MariaDB database.  Scripts can be kept as plain `.js` / `.vbs` files on disk and
pushed to the database (or pulled back) individually or in bulk.

---

## Table of Contents

1. [Requirements](#requirements)
2. [Installation](#installation)
3. [Configuration](#configuration)
4. [Directory Layout](#directory-layout)
5. [Quick Start](#quick-start)
6. [Command Reference](#command-reference)
   - [Global options](#global-options)
   - [group list](#group-list)
   - [group create](#group-create)
   - [group rename](#group-rename)
   - [group delete](#group-delete)
   - [script list](#script-list)
   - [script push](#script-push)
   - [script pull](#script-pull)
   - [script delete](#script-delete)
   - [sync status](#sync-status)
   - [sync push](#sync-push)
   - [sync pull](#sync-pull)
7. [Sync Workflows](#sync-workflows)
8. [Database Structure](#database-structure)
9. [Supported Languages](#supported-languages)
10. [Exit Codes](#exit-codes)
11. [Development](#development)
12. [Troubleshooting](#troubleshooting)

---

## Requirements

| Requirement | Version |
|---|---|
| Python | 3.10 or newer |
| MariaDB | any version accessible at `localhost` |
| Sparx Enterprise Architect | any version that uses the standard `t_script` schema |

---

## Installation

```bash
# 1. Clone or download the repository
cd EA_scripts_control

# 2. Install in editable mode (registers the ea-scripts command)
pip install -e .

# 3. Verify
ea-scripts --version
```

> **Without installing** you can also run every command via
> `python -m ea_scripts.cli <command>`.

---

## Configuration

`ea-scripts` is installed once but typically run from several different project folders,
each pointing at a different database. Every folder you run it from needs its own
`ea-scripts-config.ini` — copy the tracked template and fill in that project's database details:

```bash
copy ea-scripts-config_example.ini ea-scripts-config.ini   # Windows
cp ea-scripts-config_example.ini ea-scripts-config.ini     # macOS/Linux
```

```ini
[mariadb]
host     = localhost
port     = 3306
user     = root
password =
database = ea

[paths]
; Default directory used by sync commands when no directory argument is given.
scripts_dir = ./scripts
; SQLite file that tracks sync state (created automatically).
local_db    = ./ea_sync.db
```

> **`ea-scripts-config.ini` is required.** If it's missing (and no `--config`/`EA_SCRIPTS_CONFIG`
> override points at a valid file), every command exits immediately with an error instead of
> falling back to defaults — this prevents accidentally running against the wrong database.
> `ea-scripts-config.ini` contains real credentials and should never be committed to version control;
> only `ea-scripts-config_example.ini` (the template) is tracked.

### Overriding the config file

Pass `--config` to any command, or set the environment variable:

```bash
ea-scripts --config path/to/other.ini group list

# or
set EA_SCRIPTS_CONFIG=C:\projects\ea\ea-scripts-config.ini
ea-scripts group list
```

---

## Directory Layout

The sync commands expect (and create) the following structure on disk:

```
<directory>/
    <GroupName>/
        <script-name>.js
        <script-name>.vbs
```

| Path component | Maps to |
|---|---|
| `<directory>` | Root passed to `sync push/pull`, or `scripts_dir` in config |
| `<GroupName>/` | EA script group name |
| `<script-name>` | EA script name (file stem, no extension) |
| `.js` / `.vbs` | Determines the language stored in EA |

**Example:**

```
scripts/
    JustADev/
        my-helper.js
        legacy-report.vbs
    Reporting/
        generate-pdf.js
```

---

## Quick Start

### Scenario A — disk is authoritative (you edit files locally)

```bash
# First time: create the group and push a script
ea-scripts group create JustADev
ea-scripts script push JustADev scripts/JustADev/my-helper.js

# Or push everything at once
ea-scripts sync push ./scripts

# Check what has changed since the last push
ea-scripts sync status ./scripts

# Push only changed/new files
ea-scripts sync push ./scripts
```

### Scenario B — database is authoritative (pull first, edit, push back)

```bash
# Download everything from the database
ea-scripts sync pull ./scripts

# ... edit files ...

# Preview what would be pushed
ea-scripts sync push ./scripts --dry-run

# Upload changes
ea-scripts sync push ./scripts
```

---

## Command Reference

### Global options

These options are accepted by every command:

| Option | Default | Description |
|---|---|---|
| `--config FILE` | `ea-scripts-config.ini` | Path to the INI configuration file |
| `--version` | — | Print version and exit |
| `--help` | — | Show help for the current command |

The config path can also be set via the `EA_SCRIPTS_CONFIG` environment variable.

---

### group list

```
ea-scripts group list
```

Lists all script groups in the database, sorted alphabetically.  Each line
shows the group name and the number of scripts it contains.

**Output example:**

```
JustADev  (3 scripts)
Reporting  (1 script)
Utils  (0 scripts)
```

---

### group create

```
ea-scripts group create NAME
```

Creates a new, empty script group called `NAME`.

- Raises an error if a group with that name already exists.
- Note: `script push` creates the group automatically when it does not
  exist, so this command is only needed when you want to create an empty
  group explicitly.

**Example:**

```bash
ea-scripts group create JustADev
# Created group 'JustADev'  [{XXXXXXXX-...}]
```

---

### group rename

```
ea-scripts group rename OLD_NAME NEW_NAME
```

Renames the group from `OLD_NAME` to `NEW_NAME`.

- Scripts inside the group are not affected.
- The group's internal UUID is preserved; script-to-group links remain intact.
- Raises an error if `OLD_NAME` does not exist or `NEW_NAME` is already taken.

**Example:**

```bash
ea-scripts group rename JustADev BetterName
# Renamed 'JustADev'  ->  'BetterName'
```

---

### group delete

```
ea-scripts group delete NAME [--cascade]
```

Deletes the group `NAME` from the database.

| Flag | Behaviour |
|---|---|
| *(none)* | Refuses to delete if the group contains any scripts |
| `--cascade` | Deletes the group **and all its scripts** |

> **Warning:** deletion is permanent.  Run `sync pull ./backup` first to
> save all scripts to disk before using `--cascade`.

**Examples:**

```bash
ea-scripts group delete EmptyGroup
ea-scripts sync  pull ./backup              # save everything first
ea-scripts group delete OldGroup --cascade
```

---

### script list

```
ea-scripts script list [--group GROUP]
```

Lists scripts stored in the database.

| Option | Description |
|---|---|
| *(none)* | Lists every script from every group |
| `--group GROUP` | Lists only scripts belonging to `GROUP` |

Output is sorted by group name then script name.

**Output format:** `GROUP / SCRIPT_NAME  (Language)`

**Examples:**

```bash
ea-scripts script list
# JustADev / my-helper  (JavaScript)
# JustADev / report     (VBScript)
# Reporting / generate  (JavaScript)

ea-scripts script list --group JustADev
# JustADev / my-helper  (JavaScript)
# JustADev / report     (VBScript)
```

---

### script push

```
ea-scripts script push GROUP FILE
```

Uploads `FILE` to the database under `GROUP`.

| Derived value | Source |
|---|---|
| Script name | File stem — `my-script.js` → `my-script` |
| Language | File extension — `.js` → JavaScript, `.vbs` → VBScript |

- If the script **does not exist** in `GROUP`, it is **inserted**.
- If a script with the same name **already exists**, its content and language
  metadata are **updated**.
- If `GROUP` does not exist, it is **created automatically**.

> **Tip:** to upload an entire directory tree at once, use [`sync push`](#sync-push).

**Examples:**

```bash
ea-scripts script push JustADev scripts/JustADev/my-script.js
# Inserted 'my-script' in group 'JustADev'  (JavaScript)

ea-scripts script push JustADev scripts/JustADev/my-script.js
# Updated  'my-script' in group 'JustADev'  (JavaScript)

ea-scripts script push Utils helper.vbs
# Inserted 'helper' in group 'Utils'  (VBScript)
```

---

### script pull

```
ea-scripts script pull GROUP NAME [--out FILE]
```

Downloads script `NAME` from `GROUP` to a local file.

- **Default path:** `<scripts_dir>/<GROUP>/<NAME>.<ext>`, where `scripts_dir`
  comes from `ea-scripts-config.ini` and `<ext>` is inferred from the language stored in
  the database (`.js` for JavaScript, `.vbs` for VBScript).
- **`--out FILE`:** write the script to this explicit path instead, bypassing
  `scripts_dir` entirely.
- Missing parent directories are created automatically.

> **Tip:** to download all scripts at once, use [`sync pull`](#sync-pull).

**Examples:**

```bash
ea-scripts script pull JustADev my-script
# Pulled 'my-script'  ->  JustADev/my-script.js

ea-scripts script pull JustADev my-script --out ./backup/my-script.js
# Pulled 'my-script'  ->  backup/my-script.js
```

---

### script delete

```
ea-scripts script delete GROUP NAME
```

Permanently deletes script `NAME` from `GROUP`.

- The script record is removed from the database immediately.  **There is no undo.**
- Deleting a script does not affect its group or any other scripts.
- Raises an error if `GROUP` or `NAME` does not exist.

> **Tip:** run `script pull` first to save a local copy.

**Example:**

```bash
ea-scripts script pull   JustADev old-script    # save a backup
ea-scripts script delete JustADev old-script
# Deleted 'old-script' from group 'JustADev'.
```

---

### sync status

```
ea-scripts sync status [DIRECTORY]
```

Compares every script found on disk under `DIRECTORY` with every script stored
in the database and prints a colour-coded status line for each one.

`DIRECTORY` defaults to `scripts_dir` in `ea-scripts-config.ini`.

**Status codes:**

| Code | Colour | Meaning |
|---|---|---|
| `[in-sync    ]` | green | File and DB content are identical (SHA-256 match) |
| `[modified   ]` | yellow | Both exist but content differs — one side is ahead |
| `[local-only ]` | cyan | File on disk, no matching DB record found |
| `[db-only    ]` | magenta | DB record exists, no matching local file found |

**Matching rule:**
A file `<directory>/<Group>/<name>.js` matches the DB script in group `<Group>`
with script name `<name>`.

**Exit codes:** `0` if everything is `in-sync`, `1` if any entry is not.

**Examples:**

```bash
ea-scripts sync status
ea-scripts sync status ./scripts
```

**Sample output:**

```
[in-sync    ]  JustADev / constants
[modified   ]  JustADev / my-helper
[local-only ]  JustADev / new-feature
[db-only    ]  Reporting / old-report
```

---

### sync push

```
ea-scripts sync push [DIRECTORY] [--dry-run]
```

Pushes every `.js` and `.vbs` file found under `DIRECTORY` to the database.

`DIRECTORY` defaults to `scripts_dir` in `ea-scripts-config.ini`.

**Behaviour per script:**

| Situation | Action |
|---|---|
| Script exists locally only (`local-only`) | Inserted into the database |
| Script exists in both, content differs (`modified`) | DB content updated from file |
| Script exists in both, content identical (`in-sync`) | **Skipped** |
| Script exists in DB only (`db-only`) | **Left untouched** |

- Groups are created automatically when a folder has no matching DB group.
- After each successful push the sync state (checksums + timestamp) is
  written to the local SQLite file (`ea_sync.db`).

**`--dry-run`:** prints what would be inserted/updated without touching the
database.

**Examples:**

```bash
ea-scripts sync push
ea-scripts sync push ./scripts
ea-scripts sync push ./scripts --dry-run
```

**Sample output:**

```
  insert    JustADev / new-feature
  update    JustADev / my-helper

2 script(s) pushed.
```

---

### sync pull

```
ea-scripts sync pull [DIRECTORY] [--dry-run]
```

Downloads every script from the database into `DIRECTORY`.

`DIRECTORY` defaults to `scripts_dir` in `ea-scripts-config.ini`.

**Behaviour per script:**

| Situation | Action |
|---|---|
| DB script has no local file (`db-only`) | File created |
| DB script has an existing local file, content differs (`modified`) | File **overwritten** |
| DB script has an existing local file, content identical (`in-sync`) | **Skipped** |
| Local file has no DB record (`local-only`) | **Left untouched** |

- The `<GroupName>` sub-directory is created if it does not exist.
- After each successful pull the sync state (checksums + timestamp) is
  written to the local SQLite file (`ea_sync.db`).

**`--dry-run`:** prints what would be created/overwritten without writing any
files.

**Examples:**

```bash
ea-scripts sync pull
ea-scripts sync pull ./scripts
ea-scripts sync pull ./scripts --dry-run
```

**Sample output:**

```
  create      JustADev / new-feature
  overwrite   JustADev / my-helper

2 script(s) pulled.
```

---

## Sync Workflows

### Workflow 1 — Disk is authoritative

You edit files locally and push them to the database whenever they are ready.

```
Local files  -->  sync push  -->  MariaDB / Sparx EA
```

```bash
# Edit scripts in ./scripts/...
ea-scripts sync status ./scripts   # see what changed
ea-scripts sync push   ./scripts   # upload changes
```

### Workflow 2 — Database is authoritative

You treat the database as the source of truth and pull it to disk for editing.

```
MariaDB / Sparx EA  -->  sync pull  -->  Local files  -->  sync push  -->  MariaDB
```

```bash
ea-scripts sync pull  ./scripts   # download latest
# Edit ./scripts/...
ea-scripts sync push  ./scripts   # upload changes
```

### Workflow 3 — One-shot script update

Update a single script without touching anything else.

```bash
ea-scripts script push MyGroup scripts/MyGroup/my-script.js
```

### Workflow 4 — Full backup to disk

```bash
ea-scripts sync pull ./backup
```

---

## Database Structure

All scripts and groups are stored in a single table `t_script`:

| Column | Type | Role |
|---|---|---|
| `ScriptCategory` | `VARCHAR` | Fixed GUID identifying the record type |
| `ScriptName` | `VARCHAR` | The record's own UUID (internal primary key) |
| `ScriptAuthor` | `VARCHAR` | For script rows: the parent group's `ScriptName` UUID |
| `Notes` | `TEXT` | XML metadata (see below) |
| `Script` | `LONGTEXT` | For group rows: the group name. For script rows: the source code |

### Record types (ScriptCategory)

| GUID | Record type |
|---|---|
| `3955A83E-9E54-4810-8053-FACC68CD4782` | Group |
| `605A62F7-BCD0-4845-A8D0-7DC45B4D2E3F` | Script |

### Notes XML

**Group row:**
```xml
<Group Type="NORMAL" Notes=""/>
```

**Script row:**
```xml
<Script Name="my-script" Type="Internal" Language="JavaScript"/>
```

The `Name` attribute is the EA-visible script name.  The `ScriptName` column
holds only an opaque UUID.

---

## Supported Languages

| File extension | EA Language value |
|---|---|
| `.js` | `JavaScript` |
| `.vbs` | `VBScript` |

Language is inferred from the file extension on push and written into the
`Notes` XML.  On pull, the extension is chosen from the language stored in
the database.

---

## Exit Codes

| Code | Meaning |
|---|---|
| `0` | Success |
| `1` | Error, or `sync status` found out-of-sync scripts |

`sync status` intentionally exits with `1` when any script is not `in-sync`,
making it suitable for use in CI/CD pipelines:

```bash
ea-scripts sync status ./scripts || echo "Scripts are out of sync!"
```

---

## Development

```bash
pip install -e ".[dev]"   # installs click, PyMySQL, pytest, ruff, mypy
pytest                    # 100 tests, no real MariaDB required
ruff check ea_scripts tests
mypy
```

All three run automatically on every push/PR via GitHub Actions
(`.github/workflows/ci.yml`). None of the tests touch a real database --
`ea_scripts.db.Database` is replaced with fakes/mocks throughout.

---

## Troubleshooting

### `Access denied for user ...`

Check the `user` and `password` values in `ea-scripts-config.ini`.  The database user
needs `SELECT`, `INSERT`, `UPDATE`, and `DELETE` privileges on the `t_script`
table.

```sql
GRANT SELECT, INSERT, UPDATE, DELETE ON ea.t_script TO 'dev'@'localhost';
```

### `Unknown database 'ea'`

Verify the `database` value in `ea-scripts-config.ini` matches the actual EA project
database name in MariaDB.

### Script appears in EA as blank / wrong name

The script `Name` is stored inside the `Notes` XML column, not in `ScriptName`.
If you edited the database directly and the XML is malformed, the tool will
fall back to an empty name.  Run `script push` again to regenerate the correct
`Notes` XML.

### `sync status` always shows `modified` after a pull

This can happen if the script content in the database contains Windows-style
line endings (`\r\n`) while the file was written with Unix endings (`\n`) or
vice versa.  Check your editor's line-ending settings and ensure they are
consistent across pushes.

### `UnicodeDecodeError` when pushing a file

The tool reads all files with UTF-8 encoding.  If your script file uses a
different encoding (e.g. `cp1252`), save it as UTF-8 first.
