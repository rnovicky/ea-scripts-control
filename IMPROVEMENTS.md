# Backlog

Go-live readiness backlog for `ea-scripts`, ordered by priority. Each item has enough
context to be picked up independently.

> **Usage model note:** this app is installed once (`pip install -e .`) but run from many
> different working folders, each with its **own `ea-scripts-config.ini`** pointing at a
> different database/project. `ea-scripts-config_example.ini` is the tracked template; each
> folder's `ea-scripts-config.ini` is local, untracked, and never shared between folders.

---

## P0 — Blocking for go-live

### 1. ~~App must refuse to run without a config file~~ — DONE
**Status: implemented.** [cli.py](ea_scripts/cli.py) checks that the resolved config path
(`--config` / `EA_SCRIPTS_CONFIG` / default `./ea-scripts-config.ini`) exists as a file
*before* building `AppContext`, and exits with `click.ClickException` (exit code 1) and a
message pointing at `ea-scripts-config_example.ini` if it's missing. `--help` and
`--version` remain unaffected (they're eager flags that short-circuit before the check
runs). Verified manually:
```
$ ea-scripts group list        # in a folder with no ea-scripts-config.ini
Error: Config file 'ea-scripts-config.ini' not found. Copy ea-scripts-config_example.ini ...
```
Previously the app silently fell back to `localhost` / `root` / no password / db `ea` —
which could run destructive `sync push`/`group delete --cascade` commands against the wrong
database without any warning. This is why it was P0.

### 2. ~~Rename config files to `ea-scripts-config*.ini`~~ — DONE
**Status: implemented.** `config.ini` → `ea-scripts-config.ini`, `config_example.ini` →
`ea-scripts-config_example.ini`. The `ea-scripts-` prefix disambiguates the file when
multiple CLI tools' configs might otherwise collide in the same project folder. All
references in [cli.py](ea_scripts/cli.py) (`--help` text, default value, error message) and
[README.md](README.md) were updated to match.

### 3. ~~Dead-code cleanup~~ — DONE
**Status: implemented.** Removed before the first commit:
- `Optional` import in [sync.py](ea_scripts/sync.py) — unused, no `Optional[...]`
  annotations remain in that file.
- `LocalDB.get()`, `LocalDB.delete()`, `LocalDB.list_all()` in
  [local_db.py](ea_scripts/local_db.py) — never called anywhere in the app. `sync_status`
  recomputes in-sync/modified/local-only/db-only directly from disk + DB checksums; the
  SQLite store is write-only (an audit trail via `upsert`, populated after each push/pull).
  Corrected the module docstring, which previously implied `sync status` reads from this
  store — it doesn't.
- `sqlite3.Row` row-factory setup in `LocalDB.__init__` — only needed by the now-removed
  `get()`/`list_all()`.
- Stale `build/` directory — a `setup.py build` leftover containing an **older, pre-fix**
  copy of `cli.py`, `local_db.py`, and `sync.py` (diffed and confirmed stale before
  deletion). Risked someone editing the wrong copy.
- `ea_scripts/__pycache__/` and `ea_scripts.egg-info/` — regenerated automatically by
  `pip install -e .`; removed so the working tree matches what will land in `.gitignore`.

`LocalDB.close()` / `Database.close()` were **kept** even though nothing calls them yet —
that's tracked separately as a real gap (item 8 below), not dead code to delete.

### 4. Initialize git and keep secrets out of the working tree before first commit
No `.git` directory exists yet. Each project folder now legitimately contains a real
`ea-scripts-config.ini` with live DB credentials (per the usage model above) — this file
must **never** be committed, in this folder or any other install location.

**Steps:**
- Add `.gitignore` with, at minimum:
  ```
  ea-scripts-config.ini
  ea_sync.db
  __pycache__/
  *.pyc
  build/
  *.egg-info/
  .venv/
  _archive/
  ```
- Confirm `ea-scripts-config_example.ini` (the template, no real credentials) stays tracked
  and `ea-scripts-config.ini` (real credentials, per-folder) is excluded.
- `_archive/` is excluded outright — it contains a real-looking config with a
  live-looking password (`mYs3cretpAzzword123`) plus sample scripts. It should not enter
  history at all, not even once. If it's a personal scratch folder, moving it outside the
  repo entirely (instead of relying on `.gitignore`) is the safer long-term option.
- Only then run `git init` and make the first commit.
- After the initial commit, double check with `git ls-files` that neither
  `ea-scripts-config.ini` nor anything under `_archive/` was picked up.

### 5. ~~Zero automated tests~~ — DONE
**Status: implemented.** 82 tests in [tests/](tests/), all passing, no real MariaDB needed:

| File | Covers |
|---|---|
| `tests/test_sync.py` | `scan_directory`, `checksum`/`normalize_line_endings`, all four `sync_status` outcomes, `sync_push`/`sync_pull` skip-logic (in-sync scripts are not re-uploaded/re-downloaded) and `--dry-run` |
| `tests/test_db.py` | `_build_script_notes`/`_parse_script_notes` XML round-trip (incl. `&`, `<`, `>`, quotes), plus the full `Database` CRUD surface against a hand-written fake SQL layer (`FakeCursor`/`FakeConnection`) that understands db.py's fixed query set |
| `tests/test_local_db.py` | `LocalDB.upsert` insert/replace semantics, schema idempotency across reconnects |
| `tests/test_cli.py` | `click.testing.CliRunner` against every command, with `ea_scripts.cli.Database`/`LocalDB` monkeypatched to an in-memory `FakeDatabase` (`tests/conftest.py`) — exit codes, `--dry-run`, missing-config-file handling, `--help`/`--version` bypass the config check |

`tests/conftest.py` holds `FakeDatabase`, an independent in-memory reimplementation of the
`Database` public contract, used by `test_sync.py` and `test_cli.py`. `test_db.py` tests the
real `Database` class separately against a fake `pymysql` connection, so the SQL layer and
the fake aren't validated against each other.

**Bug found and fixed while writing these tests:** `script push` to a **brand-new group**
used to crash with `Group 'X' not found`. [cli.py](ea_scripts/cli.py)'s `script_push`
command called `db.get_script(group, name)` to decide insert-vs-update *before* calling
`db.push_script(...)` — but `get_script()` raises `ValueError` when the group doesn't exist
yet, even though `push_script()` (called right after) auto-creates it. This directly
contradicted the documented behaviour ("If GROUP does not exist, it is created
automatically") and the `--help` text. Fixed by only checking for an existing script when
`get_group()` confirms the group is already there; covered by
`test_script_push_to_brand_new_group_does_not_crash` in `tests/test_cli.py`.

Run the suite with:
```bash
pip install -e ".[dev]"
pytest
```

Run `pytest -q` before every commit that touches `ea_scripts/`.

---

## P1 — Should do soon after go-live

### 6. ~~Documentation drift has no automated guard~~ — DONE
**Status: implemented.** [tests/test_help_docs.py](tests/test_help_docs.py) cross-checks a
set of canonical, behaviour-defining phrases (`inserted`/`updated`/`skipped` for `sync
push`, `created`/`overwritten`/`skipped` for `sync pull`, `created automatically` for
`script push`'s group auto-creation, and the config-file-required wording on the root
`--help`) against **both** `--help` output and the corresponding `README.md` section. If
either side is edited without the other, the relevant test fails.

This exact kind of drift had already been caught and fixed manually three times in this
project before the guard existed: README claiming *"all files are always uploaded"* after
the skip-logic changed; the config filename rename touching both files independently; and
the `sync push`/`sync pull` `--help` docstrings still describing the pre-fix "still
uploaded (no diffing)" behaviour after the README had already been corrected.

**Second bug found and fixed while writing this guard:** `ea-scripts sync push --help` (and
every other subcommand's `--help`) used to fail with `Config file not found` even though
`--help` never touches the database. The config-existence check ran eagerly in the root
group's callback, which Click always invokes *before* resolving a subcommand's own `--help`
flag -- so `--help` on any subcommand short-circuited the root's `--version`/`--help`
handling but not this custom check. Fixed by moving the check out of `cli()` and into
`AppContext.db`/`AppContext.local_db` (`ea_scripts/cli.py`) so it only fires when a command
actually tries to touch the database. Covered by
`test_subcommand_help_works_without_config_file` (parametrized over 6 subcommands) in
`tests/test_cli.py`, plus two more tests in `test_help_docs.py`.

### 7. ~~No CI / lint / type-check pipeline~~ — DONE
**Status: implemented.**
- `ruff` and `mypy` added as `dev` extras in [pyproject.toml](pyproject.toml), with
  `[tool.ruff]` (`line-length = 145` — chosen to fit the existing readable
  multi-`click.style()` f-strings rather than reflowing them; `select = ["E", "F", "I",
  "UP"]`) and `[tool.mypy]` config sections.
- Running `ruff check --fix` surfaced real (harmless) issues: unsorted/unformatted import
  blocks in `cli.py`, `db.py`, `sync.py`, and several test files, plus an unused `sqlite3`
  import left over in `tests/conftest.py`. All auto-fixed.
- Running `mypy` surfaced one genuine naming footgun: `sync_status_cmd` in
  [cli.py](ea_scripts/cli.py) reused the loop variable name `e` for `for e in entries`,
  shadowing the `except Exception as e` binding a few lines above in the same function
  (Python deletes `e` at the end of an `except` block, so mypy correctly flagged the
  re-read as suspicious even though it happened to work at runtime). Renamed the loop
  variable to `entry` for clarity. Also fixed a real `Optional[str]` vs `str` mismatch:
  `colors.get(entry.status, 'white')` could pass `None` as the dict key since
  `SyncEntry.status` is typed `Optional[str]`; changed to `colors.get(entry.status or ''
  , 'white')`.
- `.github/workflows/ci.yml` runs `ruff check`, `mypy`, and `pytest` on every push/PR
  against Python 3.10 and 3.12.
- README gained a **Development** section documenting `pip install -e ".[dev]"` and the
  three check commands.

Verified locally: `ruff check ea_scripts tests` → all checks passed; `mypy` → no issues in
6 source files; `pytest` → 100 passed. The CI workflow itself only runs once this repo has
a GitHub remote to push to — the config is in place and correct, but hasn't executed on
GitHub's infrastructure yet.

### 8. ~~DB connections are never closed~~ — DONE
**Status: implemented.** `AppContext.close()` ([cli.py](ea_scripts/cli.py)) closes `_db`
and `_local_db` only if they were actually constructed (lazy — a command that never
touches the DB, like `--help`, never opens a connection in the first place). The root `cli()`
callback registers it via `ctx.call_on_close(ctx.obj.close)`, which Click guarantees to run
when the command context tears down — including on `ClickException` / error paths, not just
the success path.

Covered by three new tests in `tests/test_cli.py`:
- `test_db_and_local_db_are_closed_after_a_successful_command` — asserts `.close()` was
  called on a successful command, and that `local_db` (never touched by `group list`) was
  never even constructed.
- `test_db_is_closed_even_when_command_errors` — asserts cleanup still runs when the
  command raises.
- `test_db_never_opened_is_never_closed` — asserts `Database()` is never constructed for
  `--help`.

Writing these tests required adding a `close()` no-op to `FakeDatabase` in
`tests/conftest.py` — its absence caused 17 unrelated-looking test failures
(`AttributeError: 'FakeDatabase' object has no attribute 'close'`) the moment
`ctx.call_on_close` started firing, which is itself a good sign the wiring is real and
exercised by nearly every CLI test, not just the three written specifically for it.

---

## P2 — Nice to have / lower urgency

### 9. `push_script` has no transaction/locking guard
[db.py](ea_scripts/db.py) does `get_group` → `get_script` → `INSERT`/`UPDATE` as three
separate round-trips with no row locking. Two concurrent `sync push` runs against the same
script could race. Unlikely for a single-operator CLI, but worth a one-line "Concurrency"
caveat in the README if this tool is ever run from multiple machines/CI jobs against the
same database.

### 10. Version number is duplicated
`click.version_option('1.0.0', ...)` in [cli.py](ea_scripts/cli.py) hardcodes a second copy
of the version already declared in [pyproject.toml](pyproject.toml). Read it via
`importlib.metadata.version('ea-scripts')` instead so a version bump only needs one edit.

### 11. No `LICENSE` file
If this is meant to be shared beyond personal/internal use, add one. If it's intentionally
internal-only, say so explicitly in the README.

### 12. No logging / verbosity controls
All output goes through `click.echo`; there's no `--verbose`/`--quiet` and no persisted run
history beyond the local SQLite sync state. Not blocking, but worth revisiting if the tool
starts being run unattended (e.g. a scheduled task per project folder).

---

## Suggested next steps

1. ~~Items 1–8 (config-required check, config rename, dead-code cleanup, git init, test
   suite, doc-drift guard, CI/lint/type-check pipeline, connection cleanup)~~ — **done. P0
   and P1 are both fully closed.**
2. Remember to commit the CI pipeline + connection-cleanup work (`.github/workflows/ci.yml`,
   `ea_scripts/cli.py`, `pyproject.toml`, `README.md`, `IMPROVEMENTS.md`, and the touched
   `tests/*.py` files) — not committed yet as of this update.
3. Nothing left is blocking or "should do soon" — remaining work is P2, opportunistic:
   - Item 9: `push_script` has no transaction/locking guard.
   - Item 10: version number duplicated between `pyproject.toml` and `cli.py`.
   - Item 11: no `LICENSE` file.
   - Item 12: no logging/verbosity controls.
   None of these need to be scheduled explicitly; pick any up whenever it's convenient.
4. Once this repo gets a GitHub remote, push it so `.github/workflows/ci.yml` actually runs
   — the config is correct and verified locally, but hasn't executed on GitHub's
   infrastructure yet.
