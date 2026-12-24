"""The fare searches a Mac makes by itself, once a day: Google turns away searches from GitHub's runners, and answers
those from a home's network.

    mise run fares:mac -- install    # on the Mac, once: the job's own clone, and launchd's agent that starts it
    mise run fares:mac -- status     # when it last ran, how it went, when it may run next, and the end of its log
    mise run fares:mac -- remove     # the agent, not the clone
    mise run fares:mac -- run        # what the agent starts

launchd is an alarm and nothing more: it starts the job as the Mac's user logs in and every EVERY seconds, while awake,
and most starts end at once, as the job decides by itself whether it is due (next_run). So nothing depends on a start
made or missed: which trips are searched is the queue's to say, from the fare history (pipeline/fares.py), and a day
missed is not made up for. A run that Google stopped, or that got no answer, waits a day, then two, doubling, WAIT_MOST
at most, until a run is answered.

The job works in a clone of its own (CLONE), never in a checkout someone works in: it brings it level with main, makes
the run's searches (BUDGET of them, all from home), commits their file and pushes it to main, which publishes the site.
Searches it could not push stay committed there, and go with the next start that finds GitHub. A start that does not
find it searches nothing, and is not a run. What it keeps (its state, its log and its lock) is in the clone's .git.
"""

import argparse
import datetime as dt
import fcntl
import os
import plistlib
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel

from pipeline import data, files
from pipeline.fare_store import FOLDER
from pipeline.records import now

CLONE = Path.home() / 'kiz-radar-fares'  # in none of the folders macOS keeps from an agent (Documents, Desktop...)
LABEL = 'io.github.clombion.kiz-radar.fares'
AGENT = Path.home() / 'Library/LaunchAgents' / f'{LABEL}.plist'
EVERY = 7200  # s between the agent's starts
BUDGET = 20  # searches of Google a run makes, all from home: none of the pairs (fares.PAIR_SHARE)
APART = dt.timedelta(hours=20)  # from a run's start to the next's, at least: one a day, at no fixed hour
WAIT_MOST = 7  # days a run waits at most after those Google gave no answer to
RUN_S = 2700  # s: a run's searches are ended past this; they end by themselves within half of it
GIT_S = 300  # s: a git command is ended past this
GONE_S = 20  # s: how long launchd may take to let an agent go
TRIES, AGAIN = 3, 10  # times a push is tried, and the seconds between
LOG_MOST = 500_000  # bytes: a log longer than this as a run starts is put aside, in place of the one before
SHOWN = 20  # lines of the log status shows

# git as the job runs it: with none of the user's hooks (a clone's checks are for changes to the code) or signatures,
# asking no question, as no one is there to answer it
GIT = ('git', '-c', 'core.hooksPath=/dev/null', '-c', 'commit.gpgsign=false')
BOT, MAIL = 'fares-bot', '41898282+github-actions[bot]@users.noreply.github.com'  # as fares.yml's commits
ALONE = {
    'GIT_TERMINAL_PROMPT': '0',
    'GIT_SSH_COMMAND': 'ssh -o BatchMode=yes -o ConnectTimeout=20',
    'GIT_AUTHOR_NAME': BOT,
    'GIT_AUTHOR_EMAIL': MAIL,
    'GIT_COMMITTER_NAME': BOT,
    'GIT_COMMITTER_EMAIL': MAIL,
    'UV_LOCKED': '1',
    'PYTHONUNBUFFERED': '1',
    'NO_COLOR': '1',
}


class State(BaseModel):
    """What the job knows of its runs: when the last one started, whether it was answered (None: it did not end), and
    how many in a row, the last ones, were not."""

    started: dt.datetime
    answered: bool | None = None
    unanswered: int = 0


def next_run(state: State | None) -> dt.datetime | None:
    """When the next run may start: at once before any; a day after the last, and longer after runs with no answer."""
    if state is None:
        return None
    days = min(1 << (state.unanswered - 1), WAIT_MOST) if state.unanswered else 0
    return state.started + max(APART, dt.timedelta(days=days))


def ask(*command: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    """A command that is over at once, and what it said. CI keeps mise from installing the git hooks (mise.toml)."""
    env = os.environ | {'CI': '1'}
    return subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True, check=False)  # noqa: S603 (the job's own commands)


@dataclass(frozen=True)
class Job:
    """The job in its clone."""

    clone: Path

    @property
    def folder(self) -> Path:
        """What it keeps: in .git, where no commit takes it."""
        return self.clone / '.git' / 'fare-job'

    @property
    def log(self) -> Path:
        return self.folder / 'log.txt'

    @property
    def state(self) -> State | None:
        path = self.folder / 'state.json'
        return State.model_validate_json(path.read_bytes()) if path.exists() else None

    def keep(self, state: State) -> None:
        files.write(self.folder / 'state.json', state.model_dump_json().encode())

    @contextmanager
    def alone(self) -> Generator[bool]:
        """Whether no other run is under way: the system frees its lock when it ends, however it does."""
        self.folder.mkdir(exist_ok=True)
        with (self.folder / 'lock').open('a') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                yield False
            else:
                yield True

    def say(self, words: str) -> None:
        with self.log.open('a', encoding='utf-8') as log:
            _ = log.write(f'{clock(now())} {words}\n')

    def does(self, *command: str, seconds: int = GIT_S) -> bool:
        """Whether a command run in the clone succeeded, its words in the log; ended with all it started when it takes
        longer than the seconds."""
        with self.log.open('a', encoding='utf-8') as log:
            process = subprocess.Popen(  # noqa: S603 (the job's own commands)
                command,
                cwd=self.clone,
                env=os.environ | ALONE,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                start_new_session=True,
            )
            try:
                return process.wait(seconds) == 0
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                _ = process.wait()
        self.say(f'ended after {seconds} s: {" ".join(command)}')
        return False

    def git(self, *args: str) -> bool:
        return self.does(*GIT, *args)

    def unsent(self) -> int:
        """The commits of searches main has not, as far as the clone knows."""
        return int(ask(*GIT, 'rev-list', '--count', 'origin/main..HEAD', cwd=self.clone).stdout)

    def commit(self) -> None:
        """Commit the files of searches the clone holds: this run's, or those of one that did not end."""
        history = f'{FOLDER}/*.parquet'
        if self.git('add', '--', history) and not self.git('diff', '--cached', '--quiet'):
            _ = self.git('commit', '--quiet', '-m', f'Refresh fares ({now():%Y-%m-%dT%H:%MZ})')

    def level(self) -> bool:
        """The clone brought level with main, its searches not yet pushed on top."""
        if not self.git('fetch', '--quiet', 'origin', 'main'):
            return False
        if not self.git('rebase', '--quiet', 'origin/main'):
            _ = self.git('rebase', '--abort')
            return False
        return self.git('submodule', '--quiet', 'update', '--init')

    def send(self) -> bool:
        """Push the searches not yet on main, tried again when main moved or GitHub did not answer."""
        for n in range(TRIES):
            if n:
                time.sleep(AGAIN)
            if self.level() and (not self.unsent() or self.git('push', '--quiet', 'origin', 'HEAD:main')):
                return True
        return False

    def ready(self) -> bool:
        """The clone level with main, what an earlier run left pushed, and the browser Google is read in installed."""
        self.commit()
        if not self.level():
            self.say('main could not be fetched: nothing searched')
            return False
        if self.unsent() and not self.send():
            self.say('the searches of an earlier run could not be pushed: nothing searched')
            return False
        browser = ('uv', 'run', '-q', '--group', 'browser', 'patchright', 'install', '--no-shell', 'chromium')
        if not self.does(*browser, seconds=RUN_S):
            self.say('the browser could not be installed: nothing searched')
            return False
        return True

    def search(self) -> bool:
        """The run's searches, the Mac kept awake while they last; whether Google answered."""
        awake = ('caffeinate', '-i') if shutil.which('caffeinate') else ()
        refresh = ('mise', 'run', 'fares', '--', 'refresh', '--budget', str(BUDGET), '--no-pairs')
        return self.does(*awake, *refresh, seconds=RUN_S)

    def run(self) -> None:
        """A run, when one is due and none is under way. That it started is kept before it searches, so one cut short
        is not begun again before the next is due."""
        with self.alone() as alone:
            last = self.state
            if not alone or ((due := next_run(last)) is not None and now() < due):
                return
            if self.log.exists() and self.log.stat().st_size > LOG_MOST:
                _ = self.log.replace(self.folder / 'log-before.txt')
            if not self.ready():
                return
            state = State(started=now(), unanswered=last.unanswered if last else 0)
            self.keep(state)
            self.say('run started')
            answered = self.search()
            self.keep(
                state.model_copy(update={'answered': answered, 'unanswered': 0 if answered else state.unanswered + 1})
            )
            self.commit()
            sent = self.send()
            self.say(
                f'run ended: {"answered" if answered else "stopped, or no answer"}, '
                + ('its searches are on main' if sent else 'its searches wait to be pushed')
            )

    def status(self) -> str:
        """What the job last did, and may do next."""
        state, due = self.state, next_run(self.state)
        lines = ['never ran'] if state is None else [f'last run {clock(state.started)}: {self.went(state)}']
        if due is not None:
            lines.append(f'next run from {clock(due)}, once the Mac is awake')
        if unsent := self.unsent():
            lines.append(f'commits waiting to be pushed: {unsent}')
        if self.log.exists():
            lines += ['', f'the end of {self.log}:', *self.log.read_text(encoding='utf-8').splitlines()[-SHOWN:]]
        return '\n'.join(lines)

    def went(self, state: State) -> str:
        if state.answered is None:
            with self.alone() as alone:
                return 'cut short' if alone else 'under way'
        if state.answered:
            return 'Google answered'
        return f'stopped, or no answer ({state.unanswered} in a row)'


def agent(clone: Path, mise: str) -> dict[str, object]:
    """launchd's agent: what it starts, where, when, and the programs it finds. CI keeps mise from installing the git
    hooks in the clone (mise.toml)."""
    paths = [str(Path(mise).parent), '/opt/homebrew/bin', '/usr/local/bin', '/usr/bin', '/bin', '/usr/sbin', '/sbin']
    out = str(Job(clone).folder / 'agent.txt')
    return {
        'Label': LABEL,
        'ProgramArguments': [mise, 'run', '--quiet', 'fares:mac', '--', 'run'],
        'WorkingDirectory': str(clone),
        'EnvironmentVariables': {'PATH': ':'.join(dict.fromkeys(paths)), 'CI': '1'},
        'RunAtLoad': True,
        'StartInterval': EVERY,
        'StandardOutPath': out,
        'StandardErrorPath': out,
    }


def told(*command: str, cwd: Path | None = None) -> str:
    """What a command of the installation says, run in this checkout unless told; the installation ends at one that
    fails, naming it."""
    done = ask(*command, cwd=cwd or data(''))
    if done.returncode:
        sys.exit(f'not installed: {" ".join(command)} failed\n{done.stderr}')
    return done.stdout.strip()


def clock(at: dt.datetime) -> str:
    """A time as the Mac's own clock has it."""
    return f'{at.astimezone():%Y-%m-%d %H:%M}'


def domain() -> str:
    return f'gui/{os.getuid()}'


def loaded() -> bool:
    return ask('launchctl', 'print', f'{domain()}/{LABEL}', cwd=data('')).returncode == 0


def install() -> None:
    """The clone made when there is none, the push it needs tried, and the agent written and started: the first run
    begins at once. Made again, it replaces the agent and keeps the clone."""
    if (mise := shutil.which('mise')) is None:
        sys.exit('not installed: mise is not found')
    if not CLONE.exists():
        print(f'Cloning into {CLONE}')
        _ = told(
            'git', 'clone', '--quiet', '--recurse-submodules', told('git', 'remote', 'get-url', 'origin'), str(CLONE)
        )
    _ = told('mise', 'trust', '--quiet', cwd=CLONE)
    _ = told('mise', 'install', 'uv', cwd=CLONE)
    print('Trying a push to main, which changes nothing')
    _ = told(*GIT, 'push', '--quiet', '--dry-run', 'origin', 'HEAD:main', cwd=CLONE)
    Job(CLONE).folder.mkdir(exist_ok=True)
    unload()
    files.write(AGENT, plistlib.dumps(agent(CLONE, mise)))
    _ = told('launchctl', 'bootstrap', domain(), str(AGENT))
    print('Installed: the first run has begun. See how it goes with: mise run fares:mac -- status')


def unload() -> None:
    """The agent stopped, if there is one, and gone: launchd takes no other of its name before."""
    if not loaded():
        return
    _ = told('launchctl', 'bootout', f'{domain()}/{LABEL}')
    for _ in range(GONE_S):
        if not loaded():
            return
        time.sleep(1)
    sys.exit('launchd did not let the agent go: try again in a minute')


def remove() -> None:
    unload()
    AGENT.unlink(missing_ok=True)
    print(f'Removed: nothing starts any more. {CLONE} is left as it is; delete it when you like.')


def status() -> str:
    if not CLONE.exists():
        return 'not installed'
    return ('installed' if loaded() else 'not installed: nothing starts it') + '\n' + Job(CLONE).status()


class Args(argparse.Namespace):
    cmd: str = ''


def main(argv: Sequence[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description='The fare searches a Mac makes by itself, once a day.')
    does = {
        'install': 'make its clone and start it, now and every day',
        'status': 'what it last did, and when it may run next',
        'remove': 'stop starting it',
        'run': 'what launchd starts: a run, when one is due',
    }
    sub = ap.add_subparsers(dest='cmd', required=True)
    for name, words in does.items():
        _ = sub.add_parser(name, help=words)
    cmd = ap.parse_args(argv, namespace=Args()).cmd
    if sys.platform != 'darwin':
        sys.exit("this is a Mac's job: launchd starts it")
    if cmd == 'run':
        if data('') != CLONE:
            sys.exit(f'the job runs in {CLONE} alone, not in {data("")}')
        Job(CLONE).run()
    elif cmd == 'install':
        install()
    elif cmd == 'remove':
        remove()
    else:
        print(status())


if __name__ == '__main__':
    main()
