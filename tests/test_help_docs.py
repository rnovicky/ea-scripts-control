"""
Doc-drift guard.

The --help text (docstrings in cli.py) and README.md are hand-maintained in
two separate places. This has drifted out of sync twice already in this
project's history:
  - README claimed "all files are always uploaded" after sync_push's
    skip-logic had already changed to skip in-sync scripts.
  - The sync push/pull --help docstrings in cli.py still described the old
    "still uploaded (no diffing)" behaviour after README had already been
    corrected.

These tests don't re-derive correct behaviour from scratch; they assert
that a small set of canonical, behaviour-defining phrases appear in BOTH
--help output and README.md. If either side is edited without the other,
one of these tests fails.
"""
from pathlib import Path

from click.testing import CliRunner

from ea_scripts.cli import cli

README = Path(__file__).parent.parent / "README.md"


def _help_output(*args: str) -> str:
    runner = CliRunner()
    result = runner.invoke(cli, [*args, '--help'])
    assert result.exit_code == 0, f"--help for {args} failed: {result.output}"
    return result.output.lower()


# ── sync push: in-sync scripts must be documented as skipped, not uploaded ──

def test_sync_push_help_says_in_sync_is_skipped():
    help_text = _help_output('sync', 'push')
    assert 'skipped' in help_text
    assert 'still uploaded' not in help_text  # the old, now-wrong wording


def test_readme_sync_push_says_in_sync_is_skipped():
    assert '**skipped**' in readme_text_for_section('sync push')


def test_sync_push_help_works_without_a_config_file(tmp_path):
    """--help must not require ea-scripts-config.ini to exist (regression:
    it used to, because the config check ran eagerly for every subcommand
    including --help, before the DB was ever touched)."""
    runner = CliRunner()
    missing = str(tmp_path / "nope.ini")
    result = runner.invoke(cli, ['--config', missing, 'sync', 'push', '--help'])
    assert result.exit_code == 0
    assert 'not found' not in result.output


def test_sync_push_help_and_readme_agree_on_insert_update_skip():
    help_text = _help_output('sync', 'push')
    section = readme_text_for_section('sync push')
    for phrase in ('inserted', 'updated', 'skipped'):
        assert phrase in help_text, f"'{phrase}' missing from `sync push --help`"
        assert phrase in section, f"'{phrase}' missing from README's sync push section"


# ── sync pull: same guard, mirrored for create/overwrite/skip ──────────────

def test_sync_pull_help_says_in_sync_is_skipped():
    help_text = _help_output('sync', 'pull')
    assert 'skipped' in help_text


def test_sync_pull_help_and_readme_agree_on_create_overwrite_skip():
    help_text = _help_output('sync', 'pull')
    section = readme_text_for_section('sync pull')
    for phrase in ('created', 'overwritten', 'skipped'):
        assert phrase in help_text, f"'{phrase}' missing from `sync pull --help`"
        assert phrase in section, f"'{phrase}' missing from README's sync pull section"


# ── script push: group auto-creation must stay documented on both sides ────

def test_script_push_help_and_readme_agree_group_is_auto_created():
    help_text = _help_output('script', 'push')
    section = readme_text_for_section('script push')
    assert 'created automatically' in help_text
    assert 'created automatically' in section


# ── root --help: config-file requirement must stay documented ──────────────

def test_root_help_and_readme_agree_config_file_is_required():
    help_text = _help_output()
    assert 'ea-scripts-config.ini' in help_text
    assert 'refuses to run if the file is missing' in help_text

    readme_lower = README.read_text(encoding='utf-8').lower()
    assert 'is required' in readme_lower
    assert 'ea-scripts-config.ini' in readme_lower


def test_root_help_works_without_a_config_file(tmp_path):
    runner = CliRunner()
    missing = str(tmp_path / "nope.ini")
    result = runner.invoke(cli, ['--config', missing, '--help'])
    assert result.exit_code == 0


# ── helpers ──────────────────────────────────────────────────────────────────

def readme_text_for_section(heading: str) -> str:
    """
    Return the lower-cased README.md text between '### <heading>' and the
    next '### ' or '---' heading, so assertions stay scoped to one command's
    documentation instead of matching anywhere in the file.
    """
    text = README.read_text(encoding='utf-8')
    marker = f"### {heading}"
    start = text.find(marker)
    assert start != -1, f"README.md has no '{marker}' section"
    start += len(marker)
    end = text.find('\n### ', start)
    if end == -1:
        end = text.find('\n---', start)
    if end == -1:
        end = len(text)
    return text[start:end].lower()
