"""
ea-scripts — CLI entry point.

Command hierarchy:
    ea-scripts group  list | create | rename | delete
    ea-scripts script list | push | pull | delete
    ea-scripts sync   status | push | pull
"""
import configparser
import sys
from pathlib import Path

import click

from .db import Database
from .local_db import LocalDB
from .models import EXT_MAP, LANG_MAP
from .sync import normalize_line_endings, sync_pull, sync_push, sync_status

# ── Application context ────────────────────────────────────────────────────────

class AppContext:
    """Holds lazy-initialised DB connections and config values."""

    def __init__(self, config_path: str):
        self.config_path = config_path
        self.config_exists = Path(config_path).is_file()
        self.config = configparser.ConfigParser()
        self.config.read(config_path)
        self._db: Database | None = None
        self._local_db: LocalDB | None = None

    def _require_config(self) -> None:
        if not self.config_exists:
            raise click.ClickException(
                f"Config file '{self.config_path}' not found. "
                "Copy ea-scripts-config_example.ini to ea-scripts-config.ini in this folder "
                "(or pass --config / set EA_SCRIPTS_CONFIG) and fill in your database "
                "settings before running any command."
            )

    @property
    def db(self) -> Database:
        if self._db is None:
            self._require_config()
            m = self.config['mariadb'] if 'mariadb' in self.config else {}
            self._db = Database(
                host=m.get('host', 'localhost'),
                port=int(m.get('port', '3306')),
                user=m.get('user', 'root'),
                password=m.get('password', ''),
                database=m.get('database', 'ea'),
            )
        return self._db

    @property
    def local_db(self) -> LocalDB:
        if self._local_db is None:
            self._require_config()
            path = self.config.get('paths', 'local_db', fallback='ea_sync.db')
            self._local_db = LocalDB(path)
        return self._local_db

    def default_scripts_dir(self) -> str:
        return self.config.get('paths', 'scripts_dir', fallback='./scripts')

    def close(self) -> None:
        """Close any DB connections that were actually opened."""
        if self._db is not None:
            self._db.close()
        if self._local_db is not None:
            self._local_db.close()


pass_ctx = click.make_pass_decorator(AppContext)


def _db_error(exc: Exception) -> None:
    """Convert a ValueError or DB exception into a clean CLI error."""
    raise click.ClickException(str(exc))


# ── Root command ───────────────────────────────────────────────────────────────

@click.group()
@click.option(
    '--config', 'config_path',
    default='ea-scripts-config.ini',
    show_default=True,
    envvar='EA_SCRIPTS_CONFIG',
    help=(
        'Path to the INI configuration file. '
        'Can also be set via the EA_SCRIPTS_CONFIG environment variable. '
        'The file must exist -- there are no built-in defaults.'
    ),
)
@click.version_option('1.0.0', prog_name='ea-scripts')
@click.pass_context
def cli(ctx: click.Context, config_path: str):
    """
    EA Scripts Control -- manage Sparx Enterprise Architect scripts in MariaDB.

    \b
    Scripts are stored in the t_script table and organised into named groups.
    Local .js and .vbs files can be pushed to the database and pulled back,
    and the two sides can be kept in sync with the 'sync' commands.

    \b
    Quick-start:
        ea-scripts group create MyGroup
        ea-scripts script push  MyGroup path/to/my-script.js
        ea-scripts script list  --group MyGroup
        ea-scripts sync status  ./scripts
        ea-scripts sync push    ./scripts
        ea-scripts sync pull    ./scripts

    \b
    Typical sync workflow (disk is authoritative):
        1. Edit .js / .vbs files locally.
        2. ea-scripts sync push ./scripts
        3. Open Sparx EA -- scripts are live.

    \b
    Typical sync workflow (database is authoritative):
        1. ea-scripts sync pull ./scripts
        2. Edit files, then push back when done.

    \b
    Configuration is read from ea-scripts-config.ini in the current directory (override
    with --config). Each working folder is expected to have its own
    ea-scripts-config.ini pointing at the database for that project -- any
    command that touches the database refuses to run if the file is missing.

    \b
    ea-scripts-config.ini format:
        [mariadb]
        host     = localhost
        port     = 3306
        user     = root
        password =
        database = ea

        [paths]
        scripts_dir = ./scripts   ; default directory for sync commands
        local_db    = ./ea_sync.db ; SQLite file that tracks sync state

    \b
    Exit codes:
        0  Success (or 'sync status' with everything in-sync).
        1  Error, or 'sync status' found out-of-sync scripts.
    """
    ctx.ensure_object(dict)
    ctx.obj = AppContext(config_path)
    ctx.call_on_close(ctx.obj.close)


# ── group commands ─────────────────────────────────────────────────────────────

@cli.group('group')
def group_cmd():
    """
    Manage script groups in the database.

    Groups are named containers for scripts, displayed as folders inside the
    Sparx EA Scripting window.  Every script must belong to exactly one group.
    """


@group_cmd.command('list')
@pass_ctx
def group_list(ctx: AppContext):
    """
    List all script groups with their script counts.

    \b
    Output format:
        GROUP_NAME  (N scripts)

    Groups are sorted alphabetically.  The script count reflects the number
    of script records currently associated with each group in the database.

    \b
    Example:
        ea-scripts group list
    """
    try:
        groups = ctx.db.list_groups()
        counts = ctx.db.count_scripts_per_group()
    except Exception as e:
        _db_error(e)

    if not groups:
        click.echo('No groups found.')
        return
    for g in groups:
        n = counts.get(g.uuid, 0)
        noun = 'script' if n == 1 else 'scripts'
        click.echo(f"{click.style(g.name, fg='cyan')}  ({n} {noun})")


@group_cmd.command('create')
@click.argument('name')
@pass_ctx
def group_create(ctx: AppContext, name: str):
    """
    Create a new script group called NAME.

    The group is created empty.  Use 'script push' or 'sync push' to populate
    it with scripts afterwards.

    Note: 'script push' creates the group automatically if it does not exist,
    so this command is only needed when you want to create an empty group first.

    \b
    Raises an error if a group with NAME already exists.

    \b
    Example:
        ea-scripts group create MyGroup
    """
    try:
        group = ctx.db.create_group(name)
    except ValueError as e:
        _db_error(e)
    click.echo(f"{click.style('Created', fg='green')} group '{click.style(group.name, fg='cyan')}'  [{group.uuid}]")


@group_cmd.command('rename')
@click.argument('old_name')
@click.argument('new_name')
@pass_ctx
def group_rename(ctx: AppContext, old_name: str, new_name: str):
    """
    Rename group OLD_NAME to NEW_NAME.

    All scripts inside the group remain untouched.  Only the display label of
    the group changes.  The internal UUID of the group row is preserved, so
    script-to-group links are not affected.

    \b
    Raises an error if OLD_NAME does not exist or NEW_NAME is already taken.

    \b
    Example:
        ea-scripts group rename OldName BetterName
    """
    try:
        ctx.db.rename_group(old_name, new_name)
    except ValueError as e:
        _db_error(e)
    click.echo(f"{click.style('Renamed', fg='yellow')} '{click.style(old_name, fg='cyan')}'  ->  '{click.style(new_name, fg='cyan')}'")


@group_cmd.command('delete')
@click.argument('name')
@click.option(
    '--cascade', is_flag=True, default=False,
    help=(
        'Also delete every script that belongs to the group.  '
        'Without this flag the command refuses to delete a non-empty group.'
    ),
)
@pass_ctx
def group_delete(ctx: AppContext, name: str, cascade: bool):
    """
    Delete group NAME from the database.

    By default the command is safe: it refuses to delete a group that still
    contains scripts.  Use --cascade to delete the group and all of its scripts
    in a single operation.

    \b
    Warning: deletion is permanent.  Use 'sync pull' to back up scripts to
    disk before deleting a group with --cascade.

    \b
    Examples:
        ea-scripts group delete EmptyGroup
        ea-scripts sync  pull ./backup          # save everything first
        ea-scripts group delete OldGroup --cascade
    """
    try:
        ctx.db.delete_group(name, cascade=cascade)
    except ValueError as e:
        _db_error(e)
    suffix = ' (and all its scripts)' if cascade else ''
    click.echo(f"{click.style('Deleted', fg='magenta')} group '{click.style(name, fg='cyan')}'{suffix}.")


# ── script commands ────────────────────────────────────────────────────────────

@cli.group('script')
def script_cmd():
    """
    Manage individual scripts in the database.

    Each script belongs to one group and has a name, a language
    (JavaScript or VBScript), and a body (the actual source code).
    """


@script_cmd.command('list')
@click.option(
    '--group', 'group_name', default=None, metavar='GROUP',
    help='Restrict output to scripts belonging to GROUP.',
)
@pass_ctx
def script_list(ctx: AppContext, group_name: str | None):
    """
    List scripts stored in the database.

    Without --group every script from every group is shown, sorted first by
    group name then by script name.  With --group only scripts belonging to
    that group are listed.

    \b
    Output format:
        GROUP / SCRIPT_NAME  (Language)

    \b
    Raises an error if the group specified by --group does not exist.

    \b
    Examples:
        ea-scripts script list
        ea-scripts script list --group JustADev
    """
    try:
        scripts = ctx.db.list_scripts(group_name)
    except ValueError as e:
        _db_error(e)

    if not scripts:
        click.echo('No scripts found.')
        return
    for s in scripts:
        click.echo(f"{click.style(s.group_name, fg='cyan')} / {click.style(s.name, fg='cyan')}  ({s.language})")


@script_cmd.command('push')
@click.argument('group')
@click.argument('file', type=click.Path(exists=True, dir_okay=False, path_type=Path))
@pass_ctx
def script_push(ctx: AppContext, group: str, file: Path):
    """
    Upload FILE to the database under GROUP (insert or update).

    \b
    Script name : taken from the filename stem
                  (e.g. my-script.js  ->  my-script)
    Language    : inferred from the file extension:
                    .js   ->  JavaScript
                    .vbs  ->  VBScript

    \b
    Behaviour:
        * If the script does not exist in GROUP it is inserted.
        * If a script with the same name already exists in GROUP its content
          and language metadata are updated.
        * If GROUP does not exist it is created automatically.

    \b
    Tip: to upload an entire directory tree at once, use 'sync push'.

    \b
    Examples:
        ea-scripts script push JustADev scripts/JustADev/my-script.js
        ea-scripts script push Utils    helper.vbs
    """
    ext = file.suffix.lower()
    if ext not in LANG_MAP:
        raise click.BadParameter(
            f"Unsupported extension '{ext}'. Supported: {', '.join(LANG_MAP)}",
            param_hint='FILE',
        )
    lang        = LANG_MAP[ext]
    script_name = file.stem
    content     = file.read_text(encoding='utf-8')

    try:
        # get_script() raises if GROUP doesn't exist yet, but push_script()
        # auto-creates it -- so only check for an existing script when the
        # group is already there.
        existing = ctx.db.get_script(group, script_name) if ctx.db.get_group(group) else None
        ctx.db.push_script(group, script_name, lang, content)
    except Exception as e:
        _db_error(e)

    action = 'Updated' if existing else 'Inserted'
    color  = 'yellow' if existing else 'green'
    click.echo(f"{click.style(action, fg=color)} '{click.style(script_name, fg='cyan')}' in group '{click.style(group, fg='cyan')}'  ({lang})")


@script_cmd.command('pull')
@click.argument('group')
@click.argument('name')
@click.option(
    '--out', 'output', default=None, metavar='FILE',
    help=(
        'Write the script to this path instead of the default location. '
        'Parent directories are created automatically.'
    ),
)
@pass_ctx
def script_pull(ctx: AppContext, group: str, name: str, output: str | None):
    """
    Download script NAME from GROUP to a local file.

    The default output path is <scripts_dir>/<GROUP>/<NAME>.<ext>, where
    scripts_dir comes from ea-scripts-config.ini and <ext> is determined by the language
    stored in the database (.js for JavaScript, .vbs for VBScript).  Missing
    parent directories are created automatically.

    Use --out to write the file to a specific path instead, bypassing
    scripts_dir entirely.

    \b
    Tip: to download all scripts at once, use 'sync pull'.

    \b
    Examples:
        ea-scripts script pull JustADev my-script
        ea-scripts script pull JustADev my-script --out ./backup/my-script.js
    """
    try:
        script = ctx.db.get_script(group, name)
    except ValueError as e:
        _db_error(e)

    if not script:
        raise click.ClickException(f"Script '{name}' not found in group '{group}'.")

    if output:
        out_path = Path(output)
    else:
        ext      = EXT_MAP.get(script.language.lower(), '.js')
        out_path = Path(ctx.default_scripts_dir()) / group / f"{name}{ext}"

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(normalize_line_endings(script.content), encoding='utf-8')
    click.echo(f"{click.style('Pulled', fg='green')} '{click.style(name, fg='cyan')}'  ->  {out_path}")


@script_cmd.command('delete')
@click.argument('group')
@click.argument('name')
@pass_ctx
def script_delete(ctx: AppContext, group: str, name: str):
    """
    Permanently delete script NAME from GROUP.

    The script record is removed from the database immediately.  There is no
    undo.  Use 'script pull' to save a local copy before deleting.

    Deleting a script does not affect its group or any other scripts.

    \b
    Raises an error if GROUP or NAME does not exist.

    \b
    Example:
        ea-scripts script pull   JustADev old-script    # save a backup first
        ea-scripts script delete JustADev old-script
    """
    try:
        ctx.db.delete_script(group, name)
    except ValueError as e:
        _db_error(e)
    click.echo(f"{click.style('Deleted', fg='magenta')} '{click.style(name, fg='cyan')}' from group '{click.style(group, fg='cyan')}'.")


# ── sync commands ──────────────────────────────────────────────────────────────

@cli.group('sync')
def sync_cmd():
    """
    Batch-synchronise scripts between a local directory tree and the database.

    \b
    Expected directory layout:
        <directory>/
            <GroupName>/
                <script-name>.js
                <script-name>.vbs

    Each sync command accepts an optional DIRECTORY argument.  When omitted,
    the scripts_dir value from ea-scripts-config.ini is used.
    """


@sync_cmd.command('status')
@click.argument('directory', default=None, required=False)
@pass_ctx
def sync_status_cmd(ctx: AppContext, directory: str | None):
    """
    Show the sync status between DIRECTORY and the database.

    Compares every script found on disk and every script stored in the
    database, then prints a colour-coded status line for each one.

    \b
    Status codes:
        [in-sync    ]  File and DB content are identical (SHA-256 match).
        [modified   ]  Both exist but content differs -- one side is ahead.
        [local-only ]  File exists on disk, no matching DB record found.
        [db-only    ]  DB record exists, no matching file found on disk.

    \b
    Matching rule:
        A file  <directory>/<Group>/<name>.js
        matches a DB script in group <Group> with script name <name>.

    \b
    Exit codes:
        0  All scripts are in-sync (or DIRECTORY is empty and DB is empty).
        1  One or more scripts are out-of-sync, or a database error occurred.

    \b
    Examples:
        ea-scripts sync status
        ea-scripts sync status ./scripts
        ea-scripts sync status C:/projects/ea-scripts
    """
    directory = directory or ctx.default_scripts_dir()
    try:
        entries = sync_status(directory, ctx.db)
    except Exception as e:
        _db_error(e)

    if not entries:
        click.echo('Nothing to report.')
        return

    colors = {
        'in-sync':    'green',
        'modified':   'yellow',
        'local-only': 'cyan',
        'db-only':    'magenta',
    }
    out_of_sync = False
    for entry in entries:
        label = click.style(f"[{entry.status:<11}]", fg=colors.get(entry.status or '', 'white'))
        click.echo(f"{label}  {entry.group_name} / {entry.script_name}")
        if entry.status != 'in-sync':
            out_of_sync = True

    if out_of_sync:
        sys.exit(1)


@sync_cmd.command('push')
@click.argument('directory', default=None, required=False)
@click.option(
    '--dry-run', is_flag=True,
    help='Preview what would change without writing anything to the database.',
)
@pass_ctx
def sync_push_cmd(ctx: AppContext, directory: str | None, dry_run: bool):
    """
    Push all local scripts from DIRECTORY to the database.

    Walks DIRECTORY, finds every .js and .vbs file, and uploads each one.
    Scripts are matched to DB records by (group-folder-name, file-stem).

    \b
    Behaviour per script:
        * New script (local-only)  ->  inserted into the database.
        * Changed script (modified) ->  DB content updated from the file.
        * Unchanged script (in-sync) ->  skipped.
        * DB-only script            ->  left untouched (use 'script delete').

    Groups are created automatically when a folder has no matching DB group.
    The sync state (checksums + timestamp) is recorded in the local SQLite DB
    after every successful push so that subsequent 'sync status' is accurate.

    \b
    Use --dry-run to preview the planned inserts/updates without touching
    the database.

    \b
    Examples:
        ea-scripts sync push
        ea-scripts sync push ./scripts
        ea-scripts sync push ./scripts --dry-run
        ea-scripts sync push C:/projects/ea-scripts
    """
    directory = directory or ctx.default_scripts_dir()

    try:
        actions = sync_push(directory, ctx.db, ctx.local_db, dry_run=dry_run)
    except Exception as e:
        _db_error(e)

    if not actions:
        click.echo('No local scripts found.')
        return

    action_colors = {'insert': 'green', 'update': 'yellow'}
    prefix = 'Would ' if dry_run else ''
    for group_name, script_name, action in actions:
        styled_action = click.style(f"{prefix}{action:<8}", fg=action_colors.get(action, 'white'))
        click.echo(f"  {styled_action}  {click.style(group_name, fg='cyan')} / {click.style(script_name, fg='cyan')}")

    noun = 'script(s) would be pushed' if dry_run else 'script(s) pushed'
    click.echo(click.style(f"\n{len(actions)} {noun}.", bold=True))


@sync_cmd.command('pull')
@click.argument('directory', default=None, required=False)
@click.option(
    '--dry-run', is_flag=True,
    help='Preview what would change without writing any files.',
)
@pass_ctx
def sync_pull_cmd(ctx: AppContext, directory: str | None, dry_run: bool):
    """
    Pull all scripts from the database into DIRECTORY.

    Downloads every script from every group and writes them to disk under
    DIRECTORY, mirroring the group/script structure as folders and files.
    Missing directories are created automatically.

    \b
    Behaviour per script:
        * DB script with no local file (db-only)        ->  file created.
        * DB script with existing file, content differs  ->  file overwritten.
        * DB script with existing file, content identical -> skipped.
        * Local-only file                               ->  left untouched (use 'script delete').

    The sync state (checksums + timestamp) is recorded in the local SQLite DB
    after every successful pull so that subsequent 'sync status' is accurate.

    \b
    Use --dry-run to preview which files would be created or overwritten
    without actually writing anything to disk.

    \b
    Examples:
        ea-scripts sync pull
        ea-scripts sync pull ./scripts
        ea-scripts sync pull ./scripts --dry-run
        ea-scripts sync pull C:/projects/ea-scripts
    """
    directory = directory or ctx.default_scripts_dir()

    try:
        actions = sync_pull(directory, ctx.db, ctx.local_db, dry_run=dry_run)
    except Exception as e:
        _db_error(e)

    if not actions:
        click.echo('No scripts found in the database.')
        return

    action_colors = {'create': 'green', 'overwrite': 'yellow'}
    prefix = 'Would ' if dry_run else ''
    for group_name, script_name, action in actions:
        styled_action = click.style(f"{prefix}{action:<10}", fg=action_colors.get(action, 'white'))
        click.echo(f"  {styled_action}  {click.style(group_name, fg='cyan')} / {click.style(script_name, fg='cyan')}")

    noun = 'script(s) would be pulled' if dry_run else 'script(s) pulled'
    click.echo(click.style(f"\n{len(actions)} {noun}.", bold=True))


# ── Entry point ────────────────────────────────────────────────────────────────

def main():
    cli()


if __name__ == '__main__':
    main()
