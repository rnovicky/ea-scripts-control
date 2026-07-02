"""
Tests for ea_scripts/cli.py using click.testing.CliRunner.

ea_scripts.cli.Database and ea_scripts.cli.LocalDB are monkeypatched so no
real MariaDB/SQLite state is touched -- AppContext.db / .local_db instead
receive a FakeDatabase (see tests/conftest.py) and a real LocalDB pointed at
a tmp_path file. Each test writes its own minimal config file since the CLI
now refuses to run without one.
"""
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from click.testing import CliRunner

from ea_scripts.cli import cli
from ea_scripts.local_db import LocalDB
from tests.conftest import FakeDatabase, write_script


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


@pytest.fixture
def cli_env(tmp_path: Path, monkeypatch):
    """
    Writes a config file, monkeypatches Database/LocalDB construction, and
    returns (config_path, fake_db) for use in --config invocations.
    """
    config_path = tmp_path / "ea-scripts-config.ini"
    config_path.write_text(
        "[mariadb]\nhost = x\n\n[paths]\nscripts_dir = ./scripts\n",
        encoding='utf-8',
    )
    fake_db = FakeDatabase()
    monkeypatch.setattr('ea_scripts.cli.Database', lambda **kwargs: fake_db)
    monkeypatch.setattr(
        'ea_scripts.cli.LocalDB', lambda path: LocalDB(str(tmp_path / "ea_sync_test.db"))
    )
    return str(config_path), fake_db


# ── config-file requirement ──────────────────────────────────────────────────

def test_missing_config_file_exits_with_error(runner: CliRunner, tmp_path: Path):
    missing = str(tmp_path / "nope.ini")
    result = runner.invoke(cli, ['--config', missing, 'group', 'list'])

    assert result.exit_code != 0
    assert 'not found' in result.output


def test_help_works_without_config_file(runner: CliRunner, tmp_path: Path):
    missing = str(tmp_path / "nope.ini")
    result = runner.invoke(cli, ['--config', missing, '--help'])
    assert result.exit_code == 0


def test_version_works_without_config_file(runner: CliRunner, tmp_path: Path):
    missing = str(tmp_path / "nope.ini")
    result = runner.invoke(cli, ['--config', missing, '--version'])
    assert result.exit_code == 0


@pytest.mark.parametrize('args', [
    ['group', 'list', '--help'],
    ['group', 'create', '--help'],
    ['script', 'push', '--help'],
    ['sync', 'push', '--help'],
    ['sync', 'pull', '--help'],
    ['sync', 'status', '--help'],
])
def test_subcommand_help_works_without_config_file(runner: CliRunner, tmp_path: Path, args):
    """
    Regression test: the config-file check used to run eagerly in the root
    group callback, which executes before Click even resolves --help on a
    subcommand. So 'sync push --help' failed with "config not found" even
    though it never touches the database. The check is now deferred into
    AppContext.db/local_db, so only commands that actually need the DB
    trigger it.
    """
    missing = str(tmp_path / "nope.ini")
    result = runner.invoke(cli, ['--config', missing, *args])
    assert result.exit_code == 0
    assert 'not found' not in result.output


# ── group commands ───────────────────────────────────────────────────────────

def test_group_list_empty(runner, cli_env):
    config_path, _ = cli_env
    result = runner.invoke(cli, ['--config', config_path, 'group', 'list'])
    assert result.exit_code == 0
    assert 'No groups found.' in result.output


def test_group_create_then_list(runner, cli_env):
    config_path, fake_db = cli_env
    result = runner.invoke(cli, ['--config', config_path, 'group', 'create', 'JustADev'])
    assert result.exit_code == 0
    assert 'Created' in result.output
    assert 'JustADev' in result.output

    result = runner.invoke(cli, ['--config', config_path, 'group', 'list'])
    assert 'JustADev' in result.output
    assert '(0 scripts)' in result.output


def test_group_create_duplicate_errors(runner, cli_env):
    config_path, fake_db = cli_env
    fake_db.create_group('Dup')
    result = runner.invoke(cli, ['--config', config_path, 'group', 'create', 'Dup'])
    assert result.exit_code != 0
    assert 'already exists' in result.output


def test_group_delete_refuses_non_empty(runner, cli_env):
    config_path, fake_db = cli_env
    fake_db.push_script('G', 's', 'JavaScript', 'content')
    result = runner.invoke(cli, ['--config', config_path, 'group', 'delete', 'G'])
    assert result.exit_code != 0
    assert 'cascade' in result.output.lower()


def test_group_delete_cascade_succeeds(runner, cli_env):
    config_path, fake_db = cli_env
    fake_db.push_script('G', 's', 'JavaScript', 'content')
    result = runner.invoke(cli, ['--config', config_path, 'group', 'delete', 'G', '--cascade'])
    assert result.exit_code == 0
    assert fake_db.get_group('G') is None


# ── script commands ──────────────────────────────────────────────────────────

def test_script_push_inserts(runner, cli_env, tmp_path):
    config_path, fake_db = cli_env
    script_file = tmp_path / "my-script.js"
    script_file.write_text('alert(1);', encoding='utf-8')

    result = runner.invoke(cli, ['--config', config_path, 'script', 'push', 'G', str(script_file)])

    assert result.exit_code == 0
    assert 'Inserted' in result.output
    assert fake_db.get_script('G', 'my-script').content == 'alert(1);'


def test_script_push_to_brand_new_group_does_not_crash(runner, cli_env, tmp_path):
    """
    Regression test: script_push's "does it already exist?" check used to
    call get_script() unconditionally, which raises ValueError when GROUP
    doesn't exist yet -- even though push_script() (called right after)
    auto-creates the group. Pushing the very first script to a new group
    used to fail despite the documented "created automatically" behaviour.
    """
    config_path, fake_db = cli_env
    script_file = tmp_path / "first.js"
    script_file.write_text('content', encoding='utf-8')
    assert fake_db.get_group('BrandNew') is None

    result = runner.invoke(cli, ['--config', config_path, 'script', 'push', 'BrandNew', str(script_file)])

    assert result.exit_code == 0
    assert 'Inserted' in result.output
    assert fake_db.get_group('BrandNew') is not None


def test_script_push_updates_existing(runner, cli_env, tmp_path):
    config_path, fake_db = cli_env
    fake_db.push_script('G', 'my-script', 'JavaScript', 'old')
    script_file = tmp_path / "my-script.js"
    script_file.write_text('new content', encoding='utf-8')

    result = runner.invoke(cli, ['--config', config_path, 'script', 'push', 'G', str(script_file)])

    assert result.exit_code == 0
    assert 'Updated' in result.output


def test_script_push_rejects_unsupported_extension(runner, cli_env, tmp_path):
    config_path, _ = cli_env
    bad_file = tmp_path / "notes.txt"
    bad_file.write_text('irrelevant', encoding='utf-8')

    result = runner.invoke(cli, ['--config', config_path, 'script', 'push', 'G', str(bad_file)])

    assert result.exit_code != 0


def test_script_delete_missing_errors(runner, cli_env):
    config_path, fake_db = cli_env
    fake_db.create_group('G')
    result = runner.invoke(cli, ['--config', config_path, 'script', 'delete', 'G', 'ghost'])
    assert result.exit_code != 0
    assert 'not found' in result.output


# ── sync status ──────────────────────────────────────────────────────────────

def test_sync_status_exit_code_0_when_in_sync(runner, cli_env, tmp_path):
    config_path, fake_db = cli_env
    scripts_dir = tmp_path / "scripts"
    write_script(scripts_dir, 'G', 's', 'same')
    fake_db.push_script('G', 's', 'JavaScript', 'same')

    result = runner.invoke(cli, ['--config', config_path, 'sync', 'status', str(scripts_dir)])

    assert result.exit_code == 0
    assert 'in-sync' in result.output


def test_sync_status_exit_code_1_when_modified(runner, cli_env, tmp_path):
    config_path, fake_db = cli_env
    scripts_dir = tmp_path / "scripts"
    write_script(scripts_dir, 'G', 's', 'local')
    fake_db.push_script('G', 's', 'JavaScript', 'remote')

    result = runner.invoke(cli, ['--config', config_path, 'sync', 'status', str(scripts_dir)])

    assert result.exit_code == 1
    assert 'modified' in result.output


def test_sync_status_nothing_to_report(runner, cli_env, tmp_path):
    config_path, _ = cli_env
    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir()

    result = runner.invoke(cli, ['--config', config_path, 'sync', 'status', str(scripts_dir)])

    assert result.exit_code == 0
    assert 'Nothing to report.' in result.output


# ── sync push / pull ─────────────────────────────────────────────────────────

def test_sync_push_uploads_new_scripts(runner, cli_env, tmp_path):
    config_path, fake_db = cli_env
    scripts_dir = tmp_path / "scripts"
    write_script(scripts_dir, 'G', 's', 'content')

    result = runner.invoke(cli, ['--config', config_path, 'sync', 'push', str(scripts_dir)])

    assert result.exit_code == 0
    assert '1 script(s) pushed.' in result.output
    assert fake_db.get_script('G', 's').content == 'content'


def test_sync_push_skips_in_sync_scripts(runner, cli_env, tmp_path):
    config_path, fake_db = cli_env
    scripts_dir = tmp_path / "scripts"
    write_script(scripts_dir, 'G', 's', 'same')
    fake_db.push_script('G', 's', 'JavaScript', 'same')

    result = runner.invoke(cli, ['--config', config_path, 'sync', 'push', str(scripts_dir)])

    # Nothing needs pushing -> sync_push returns [] -> CLI reports no local scripts.
    assert result.exit_code == 0
    assert 'No local scripts found.' in result.output


def test_sync_push_dry_run_does_not_write_to_db(runner, cli_env, tmp_path):
    config_path, fake_db = cli_env
    scripts_dir = tmp_path / "scripts"
    write_script(scripts_dir, 'G', 's', 'content')

    result = runner.invoke(cli, ['--config', config_path, 'sync', 'push', str(scripts_dir), '--dry-run'])

    assert result.exit_code == 0
    assert 'Would' in result.output
    assert fake_db.get_group('G') is None


def test_sync_pull_downloads_scripts(runner, cli_env, tmp_path):
    config_path, fake_db = cli_env
    fake_db.push_script('G', 's', 'JavaScript', 'content')
    scripts_dir = tmp_path / "scripts"

    result = runner.invoke(cli, ['--config', config_path, 'sync', 'pull', str(scripts_dir)])

    assert result.exit_code == 0
    assert '1 script(s) pulled.' in result.output
    assert (scripts_dir / 'G' / 's.js').read_text(encoding='utf-8') == 'content'


def test_sync_pull_dry_run_writes_no_files(runner, cli_env, tmp_path):
    config_path, fake_db = cli_env
    fake_db.push_script('G', 's', 'JavaScript', 'content')
    scripts_dir = tmp_path / "scripts"

    result = runner.invoke(cli, ['--config', config_path, 'sync', 'pull', str(scripts_dir), '--dry-run'])

    assert result.exit_code == 0
    assert 'Would' in result.output
    assert not (scripts_dir / 'G').exists()


def test_sync_pull_nothing_in_db(runner, cli_env, tmp_path):
    config_path, _ = cli_env
    scripts_dir = tmp_path / "scripts"

    result = runner.invoke(cli, ['--config', config_path, 'sync', 'pull', str(scripts_dir)])

    assert result.exit_code == 0
    assert 'No scripts found in the database.' in result.output


# ── connection cleanup ───────────────────────────────────────────────────────
# AppContext used to never close its Database/LocalDB connections. cli() now
# registers AppContext.close() via ctx.call_on_close(), so both get closed
# when the command finishes -- verified here with MagicMock spies rather than
# FakeDatabase/LocalDB, since we need to assert .close() was actually called.

def test_db_and_local_db_are_closed_after_a_successful_command(runner, tmp_path, monkeypatch):
    config_path = tmp_path / "ea-scripts-config.ini"
    config_path.write_text("[mariadb]\nhost = x\n", encoding='utf-8')

    mock_db = MagicMock()
    mock_db.list_groups.return_value = []
    mock_db.count_scripts_per_group.return_value = {}
    mock_local_db = MagicMock()
    monkeypatch.setattr('ea_scripts.cli.Database', lambda **kwargs: mock_db)
    monkeypatch.setattr('ea_scripts.cli.LocalDB', lambda path: mock_local_db)

    result = runner.invoke(cli, ['--config', str(config_path), 'group', 'list'])

    assert result.exit_code == 0
    mock_db.close.assert_called_once()
    # 'group list' never touches local_db, so it must never even be constructed/closed.
    mock_local_db.close.assert_not_called()


def test_db_is_closed_even_when_command_errors(runner, tmp_path, monkeypatch):
    config_path = tmp_path / "ea-scripts-config.ini"
    config_path.write_text("[mariadb]\nhost = x\n", encoding='utf-8')

    mock_db = MagicMock()
    mock_db.create_group.side_effect = ValueError("Group 'X' already exists.")
    monkeypatch.setattr('ea_scripts.cli.Database', lambda **kwargs: mock_db)
    monkeypatch.setattr('ea_scripts.cli.LocalDB', lambda path: MagicMock())

    result = runner.invoke(cli, ['--config', str(config_path), 'group', 'create', 'X'])

    assert result.exit_code != 0
    mock_db.close.assert_called_once()


def test_db_never_opened_is_never_closed(runner, tmp_path, monkeypatch):
    """--help never touches ctx.db, so Database() must never even be constructed."""
    config_path = tmp_path / "ea-scripts-config.ini"
    config_path.write_text("[mariadb]\nhost = x\n", encoding='utf-8')

    database_ctor = MagicMock()
    monkeypatch.setattr('ea_scripts.cli.Database', database_ctor)
    monkeypatch.setattr('ea_scripts.cli.LocalDB', MagicMock())

    result = runner.invoke(cli, ['--config', str(config_path), 'group', 'list', '--help'])

    assert result.exit_code == 0
    database_ctor.assert_not_called()
