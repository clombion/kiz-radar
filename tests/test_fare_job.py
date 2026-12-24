"""The fare searches a Mac makes by itself (pipeline/fare_job.py): when a run is due, what a run leaves on main or keeps
for the next, and what its installation hands launchd. GitHub is a bare repository, git is git, and the other programs
the job starts (mise, uv, launchctl) are scripts that say what they were asked."""

import datetime as dt
import fcntl
import os
import plistlib
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from pydantic import BaseModel

from pipeline import fare_job, fares
from pipeline.fare_job import Job, State, next_run
from pipeline.records import now
from tests.fakes import no_wait

AT = dt.datetime(2026, 12, 24, 9, tzinfo=dt.UTC)
OFFERS = 'pipeline/fare_offers'
# a search writes a file of its own, as a run does, and ends as the file EXIT says
MISE = """echo "mise $*" >> "$ASKED"
if [ "$2" = fares ]; then
  n=$(ls pipeline/fare_offers | wc -l); echo found > "pipeline/fare_offers/run-$(uname -n)-$n-$$.parquet"
  exit "$(cat "$EXIT")"
fi"""
# launchd, holding the agent from its bootstrap until it is asked about once more after its bootout
LAUNCHCTL = """echo "launchctl $*" >> "$ASKED"
case "$1" in
  bootstrap) [ ! -e "$ASKED.held" ] && touch "$ASKED.held" ;;
  bootout) touch "$ASKED.going" ;;
  print) [ -e "$ASKED.held" ] && { [ ! -e "$ASKED.going" ] || rm "$ASKED.held" "$ASKED.going"; } ;;
esac"""
SAYS = 'echo "$(basename "$0") $*" >> "$ASKED"'


def git(folder: Path, *args: str) -> str:
    command = ['git', '-c', 'user.name=t', '-c', 'user.email=t@example.com', *args]
    return subprocess.run(command, cwd=folder, capture_output=True, text=True, check=True).stdout.strip()  # noqa: S603 (git, on the test's own repositories)


@pytest.fixture
def asked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[], list[str]]:
    """What the stand-ins were asked, in order."""
    programs, log = tmp_path / 'bin', tmp_path / 'asked'
    programs.mkdir()
    log.touch()
    _ = (tmp_path / 'exit').write_text('0')
    for name, does in {'mise': MISE, 'uv': SAYS, 'launchctl': LAUNCHCTL}.items():
        script = programs / name
        _ = script.write_text(f'#!/bin/sh\n{does}\n')
        script.chmod(0o755)
    monkeypatch.setenv('PATH', f'{programs}:{os.environ["PATH"]}')
    monkeypatch.setenv('ASKED', str(log))
    monkeypatch.setenv('EXIT', str(tmp_path / 'exit'))
    monkeypatch.setattr('time.sleep', no_wait)
    return lambda: log.read_text().splitlines()


@pytest.fixture
def github(tmp_path: Path) -> Path:
    """The repository on GitHub, a festival's searches on its main."""
    bare, work = tmp_path / 'github.git', tmp_path / 'work'
    git(tmp_path, 'init', '--quiet', '--bare', '--initial-branch=main', str(bare))
    git(tmp_path, 'clone', '--quiet', str(bare), str(work))
    (work / OFFERS).mkdir(parents=True)
    _ = (work / OFFERS / 'first.parquet').write_text('found')
    push(work, 'The first searches')
    return bare


def push(work: Path, words: str) -> None:
    git(work, 'add', '-A')
    git(work, 'commit', '--quiet', '-m', words)
    git(work, 'push', '--quiet', 'origin', 'HEAD:main')


@pytest.fixture
def job(tmp_path: Path, github: Path, asked: object) -> Job:
    clone = tmp_path / 'clone'
    git(tmp_path, 'clone', '--quiet', str(github), str(clone))
    return Job(clone)


def on_main(github: Path) -> int:
    """How many files of searches main has."""
    return len(git(github, 'ls-tree', '--name-only', 'main', f'{OFFERS}/').splitlines())


def runs(asked: Callable[[], list[str]]) -> int:
    return sum(' fares ' in line for line in asked())


def ran(job: Job, hours_ago: int, unanswered: int = 0) -> None:
    job.folder.mkdir(exist_ok=True)
    started = now() - dt.timedelta(hours=hours_ago)
    job.keep(State(started=started, answered=not unanswered, unanswered=unanswered))


@pytest.mark.parametrize(('unanswered', 'hours'), [(0, 20), (1, 24), (2, 48), (3, 96), (4, 168), (9, 168)])
def test_a_run_is_a_day_after_the_last_and_waits_longer_while_google_answers_none(unanswered: int, hours: int) -> None:
    assert next_run(State(started=AT, unanswered=unanswered)) == AT + dt.timedelta(hours=hours)


def test_a_run_s_searches_reach_main_and_the_next_start_that_day_does_nothing(
    job: Job, github: Path, asked: Callable[[], list[str]]
) -> None:
    job.run()
    assert on_main(github) == 2
    assert git(github, 'log', '-1', '--format=%an', 'main') == 'fares-bot'
    assert asked() == [
        'uv run -q --group browser patchright install --no-shell chromium',
        'mise run fares -- refresh --budget 20 --no-pairs',
    ]
    job.run()
    assert (runs(asked), on_main(github)) == (1, 2)
    ran(job, 20)
    job.run()
    assert (runs(asked), on_main(github)) == (2, 3)
    assert 'Google answered' in job.status()


def test_a_run_google_did_not_answer_keeps_what_it_found_and_waits_until_one_is(
    job: Job, github: Path, tmp_path: Path, asked: Callable[[], list[str]]
) -> None:
    _ = (tmp_path / 'exit').write_text('1')
    ran(job, 25, unanswered=1)
    job.run()
    state = job.state
    assert state is not None
    assert (state.answered, state.unanswered, on_main(github)) == (False, 2, 2)
    assert 'stopped, or no answer (2 in a row)' in job.status()
    ran(job, 47, unanswered=2)
    job.run()
    assert runs(asked) == 1
    _ = (tmp_path / 'exit').write_text('0')
    ran(job, 48, unanswered=2)
    job.run()
    state = job.state
    assert state is not None
    assert (runs(asked), state.answered, state.unanswered) == (2, True, 0)


def test_a_start_that_does_not_find_github_searches_nothing_and_is_no_run(
    job: Job, github: Path, asked: Callable[[], list[str]]
) -> None:
    away = github.rename(github.with_name('away'))
    job.run()
    assert (asked(), job.state) == ([], None)
    assert 'never ran' in job.status()
    assert 'main could not be fetched' in job.status()
    _ = away.rename(github)
    job.run()
    assert on_main(github) == 2


def test_searches_that_could_not_be_pushed_go_with_the_next_start(
    job: Job, github: Path, asked: Callable[[], list[str]]
) -> None:
    refuse = github / 'hooks' / 'pre-receive'
    refuse.parent.mkdir(exist_ok=True)
    _ = refuse.write_text('#!/bin/sh\nexit 1\n')
    refuse.chmod(0o755)
    job.run()
    assert (on_main(github), job.unsent()) == (1, 1)
    assert 'commits waiting to be pushed: 1' in job.status()
    ran(job, 24)
    job.run()  # refused still: it searches nothing more until what it found is on main
    assert (runs(asked), on_main(github)) == (1, 1)
    refuse.unlink()
    job.run()
    assert (runs(asked), on_main(github), job.unsent()) == (2, 3, 0)


def test_a_run_goes_on_top_of_what_main_took_since(
    job: Job, github: Path, tmp_path: Path, asked: Callable[[], list[str]]
) -> None:
    _ = (tmp_path / 'work' / OFFERS / 'by-hand.parquet').write_text('found')
    push(tmp_path / 'work', "A run started by hand's")
    # the file of a run cut short, and hooks of the user's that would refuse a commit and a push
    _ = (job.clone / OFFERS / 'cut-short.parquet').write_text('found')
    for name in ('pre-commit', 'pre-push'):
        hook = job.clone / '.git' / 'hooks' / name
        hook.parent.mkdir(exist_ok=True)
        _ = hook.write_text('#!/bin/sh\nexit 1\n')
        hook.chmod(0o755)
    job.run()
    assert on_main(github) == 4
    assert git(github, 'rev-list', '--count', '--merges', 'main') == '0'


def test_two_runs_are_never_under_way_at_once(job: Job, asked: Callable[[], list[str]]) -> None:
    job.folder.mkdir()
    with (job.folder / 'lock').open('w') as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        job.run()
        assert asked() == []
        job.keep(State(started=now()))
        assert 'under way' in job.status()
    assert 'cut short' in job.status()  # its lock went with it, whatever ended it
    job.run()
    assert asked() == []  # and one cut short is not begun again the same day


def test_a_command_that_does_not_end_is_ended_with_what_it_started(tmp_path: Path) -> None:
    job = Job(tmp_path)
    job.folder.mkdir(parents=True)
    late = tmp_path / 'late'
    assert not job.does('sh', '-c', f'(sleep 2; touch {late}) & wait', seconds=1)
    assert 'ended after 1 s: sh -c' in job.log.read_text()
    time.sleep(3)
    assert not late.exists()


def test_a_long_log_is_put_aside(job: Job) -> None:
    job.folder.mkdir()
    _ = job.log.write_text('x' * (fare_job.LOG_MOST + 1))
    job.run()
    assert job.log.stat().st_size < 10_000
    assert (job.folder / 'log-before.txt').stat().st_size > fare_job.LOG_MOST


def test_a_mac_s_budget_is_all_searches_from_home_and_fits_in_a_run() -> None:
    assert fares.budget_fits(fare_job.BUDGET, fares.MAX_SECONDS)
    assert fares.MAX_SECONDS + fares.WORST_SECONDS < fare_job.RUN_S


# ----- its installation
class Agent(BaseModel):
    """launchd's agent, as far as the tests read it."""

    ProgramArguments: list[str]
    WorkingDirectory: str
    RunAtLoad: bool
    StartInterval: int
    EnvironmentVariables: dict[str, str]
    StandardOutPath: str


@pytest.fixture
def mac(tmp_path: Path, github: Path, asked: object, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A Mac whose user has a checkout of the repository; where the job's agent goes."""
    monkeypatch.setattr('sys.platform', 'darwin')
    monkeypatch.setattr('pipeline.DATA', tmp_path / 'work')
    monkeypatch.setattr(fare_job, 'CLONE', tmp_path / 'home' / 'kiz-radar-fares')
    monkeypatch.setattr(fare_job, 'AGENT', tmp_path / 'home' / 'agents' / 'fares.plist')
    return fare_job.AGENT


def test_installing_makes_a_clone_and_hands_launchd_the_agent(
    mac: Path, tmp_path: Path, github: Path, asked: Callable[[], list[str]], capsys: pytest.CaptureFixture[str]
) -> None:
    fare_job.main(['install'])
    domain = f'gui/{os.getuid()}'
    assert asked() == [
        'mise trust --quiet',
        'mise install uv',
        f'launchctl print {domain}/{fare_job.LABEL}',
        f'launchctl bootstrap {domain} {mac}',
    ]
    got = Agent.model_validate(plistlib.loads(mac.read_bytes()))
    assert got.ProgramArguments == [str(tmp_path / 'bin/mise'), 'run', '--quiet', 'fares:mac', '--', 'run']
    assert (got.WorkingDirectory, got.RunAtLoad, got.StartInterval) == (str(fare_job.CLONE), True, 7200)
    assert got.EnvironmentVariables['PATH'].startswith(f'{tmp_path / "bin"}:')
    assert Path(got.StandardOutPath).parent.is_dir()
    assert git(fare_job.CLONE, 'remote', 'get-url', 'origin') == str(github)
    assert on_main(github) == 1  # the push tried changed nothing
    fare_job.main(['status'])
    assert 'installed\nnever ran' in capsys.readouterr().out
    fare_job.main(['install'])  # again: the agent before is gone first, and the clone stays
    assert sum(' bootstrap ' in line for line in asked()) == 2
    fare_job.main(['remove'])
    fare_job.main(['status'])
    assert 'not installed: nothing starts it' in capsys.readouterr().out
    assert (mac.exists(), fare_job.CLONE.exists()) == (False, True)


def test_nothing_is_installed_where_main_cannot_be_pushed_to(
    mac: Path, github: Path, tmp_path: Path, asked: Callable[[], list[str]]
) -> None:
    git(tmp_path, 'clone', '--quiet', str(github), str(fare_job.CLONE))
    _ = github.rename(github.with_name('away'))
    with pytest.raises(SystemExit, match=r'not installed: git .* push --quiet --dry-run'):
        fare_job.main(['install'])
    assert not mac.exists()
    assert not any('bootstrap' in line for line in asked())


def test_the_job_runs_on_a_mac_and_in_its_clone_alone(mac: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(SystemExit, match='alone, not in'):
        fare_job.main(['run'])
    monkeypatch.setattr('sys.platform', 'linux')
    with pytest.raises(SystemExit, match="a Mac's job"):
        fare_job.main(['run'])
