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

### 5. Zero automated tests
No test suite exists (`find . -iname "*test*"` only turns up an unrelated sample script
under `_archive/`, which is gitignored per item 4). For a tool that writes directly to a
production MariaDB database via `sync push` / `group delete --cascade`, this is the largest
real risk before calling it production-ready.

**Minimum coverage, using `pytest` + `unittest.mock` (no real DB needed):**

| Area | What to test |
|---|---|
| `ea_scripts/sync.py` | `scan_directory` — group/file discovery, non-script files and non-directory top-level entries ignored |
| | `checksum` / `normalize_line_endings` — CRLF/LF handling |
| | `sync_status` — all four outcomes (`in-sync`, `modified`, `local-only`, `db-only`) |
| | `sync_push` / `sync_pull` — unchanged scripts are **skipped**, not re-uploaded/re-downloaded (this exact bug was fixed earlier in this project); `--dry-run` performs no writes |
| `ea_scripts/db.py` | `_build_script_notes` / `_parse_script_notes` — XML round-trip, incl. names with `&`, `<`, `>`, quotes |
| | `push_script` — insert vs. update branch, auto-create-group behaviour |
| | Error paths — `ValueError` on missing group/script for rename/delete/get |
| `ea_scripts/cli.py` | `click.testing.CliRunner` with a mocked `AppContext` — missing-config-file exit code, `sync status` exit code (1 when anything is out-of-sync), `--dry-run` flags, colored output doesn't crash under `NO_COLOR`/non-tty |

A `tests/` directory with a `conftest.py` providing a `tmp_path`-based scripts folder and a
`Mock(spec=Database)` covers this without touching MariaDB.

---

## P1 — Should do soon after go-live

### 6. Documentation drift has no automated guard
The `--help` text (in `cli.py` docstrings) and `README.md` are hand-maintained in two
separate places. This exact kind of drift was already caught and fixed twice this project
(README claiming *"all files are always uploaded"* after the underlying skip-logic had
already changed; and the config filename rename touching both files independently). Once
item 5 lands, add a test that runs `ea-scripts <cmd> --help` and asserts key behavioural
phrases appear, or at minimum document in a `CONTRIBUTING.md` that both places must be
updated together.

### 7. No CI / lint / type-check pipeline
No `.github/workflows/`, `tox.ini`, or `pre-commit` config. The codebase already uses modern
type hints (`str | None`, `tuple[str, str, str]`), so this is low-effort once item 4 (git)
and item 5 (tests) exist:
- `ruff` for lint + import sorting — would have caught the unused `Optional` import
  automatically instead of requiring a manual pass.
- `mypy` for type checking.
- A GitHub Actions (or equivalent) workflow running `pytest`, `ruff check`, `mypy` on push.

### 8. DB connections are never closed
`AppContext.db` and `AppContext.local_db` ([cli.py](ea_scripts/cli.py)) lazily open a
`pymysql` connection and a `sqlite3` connection, but nothing calls `.close()` on either —
not even on error paths (both `close()` methods exist and were intentionally kept during
cleanup, they're just not wired up). Harmless for a short CLI invocation today, but:
- On Windows, a lingering SQLite handle can briefly lock `ea_sync.db`, which can bite a
  script that chains multiple `ea-scripts` calls back-to-back.
- If this is ever wrapped in a long-running process instead of a fresh subprocess per call,
  it becomes a real leak.

**Fix:** wrap the `cli()` invocation in `main()` with `try/finally` that closes both
connections if created, or make `AppContext` a context manager.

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

1. ~~Items 1–3 (config-required check, config rename, dead-code cleanup)~~ — **done this
   session.**
2. **Item 4 next**: write `.gitignore`, then `git init` and make the first commit. Verify
   with `git ls-files` that `ea-scripts-config.ini` and `_archive/` never entered history.
3. **Item 5**: stand up `tests/` per the coverage table above — this is what actually
   justifies calling the tool "production ready," given it writes straight to a live
   database.
4. Once P0 is closed: P1 items (doc-drift guard, CI, connection cleanup) can be picked up in
   any order — they're independent of each other.
5. P2 items are opportunistic; no urgency to schedule them explicitly.
