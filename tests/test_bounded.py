"""A function run in a process of its own (pipeline/bounded.py): what it gives, and that nothing it started is left."""

import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

from pipeline import bounded

ENDLESS = re.compile(r'(\w+\s?)+#')  # it backtracks, holding Python, for longer than anyone waits


def listed() -> set[int]:
    out = subprocess.run(['/bin/ps', '-A', '-o', 'pid=,stat='], capture_output=True, text=True, check=True).stdout
    return {int(pid) for pid, stat in map(str.split, out.splitlines()) if not stat.startswith('Z')}


def double(n: int) -> int:
    return 2 * n


def broken() -> int:
    raise ValueError('no number')


def hangs(pids: Path) -> None:
    """Start a process in a group of its own, as a browser's driver starts its browser, then never end."""
    child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(600)'], start_new_session=True)
    _ = pids.write_text(str(child.pid))
    _ = ENDLESS.search('word ' * 40)


def test_a_run_gives_what_its_function_does() -> None:
    assert bounded.run(double, 21, seconds=20) == 42


def test_a_run_that_fails_says_so() -> None:
    with pytest.raises(RuntimeError, match='broken: ended with no result'):
        bounded.run(broken, seconds=20)


def names() -> list[str]:
    return sorted(os.environ)


def test_a_run_has_no_secret_of_the_process_that_starts_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """What reads a page in a run cannot give away the key of the job it is in; the job has it still."""
    secrets = ['ANTHROPIC_API_KEY', 'GITHUB_TOKEN', 'MISE_GITHUB_TOKEN', 'aws_secret_access', 'DB_PASSWORD']
    for name in secrets:
        monkeypatch.setenv(name, 'x')
    monkeypatch.setenv('CHROMIUM', '/usr/bin/chromium')
    had = bounded.run(names, seconds=20)
    assert {*secrets} & {*had} == set()
    assert {'CHROMIUM', 'PATH'} <= {*had}
    assert {*secrets} <= {*os.environ}


def test_a_run_past_its_time_is_killed_with_every_process_it_started(tmp_path: Path) -> None:
    pids = tmp_path / 'pids'
    with pytest.raises(TimeoutError, match='hangs: not ended in 4 s'):
        bounded.run(hangs, pids, seconds=4)
    started = int(pids.read_text())
    deadline = time.monotonic() + 5
    while started in listed() and time.monotonic() < deadline:
        pass
    assert started not in listed()
