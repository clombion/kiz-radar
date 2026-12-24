"""Running a function in a process of its own, for a time at most: what a pattern someone drafted may never end (a
regular expression that backtracks, in Python or in a page) can't be stopped from the process it runs in. A run past its
time is killed with every process it started, a browser's among them.

That process, and all it starts, has none of its caller's secrets in its environment (SECRET): it runs what a stranger
wrote, a page's scripts among it."""

import contextlib
import multiprocessing
import os
import re
import signal
import subprocess
from collections.abc import Callable, Generator
from multiprocessing.process import BaseProcess
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from multiprocessing.connection import Connection

SPARE = 30  # s: past its time by this much, a run whose caller is gone is ended by the system
CLOSING = 10  # s: how long a run that gave its result may take to end
SECRET = re.compile(r'KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL', re.IGNORECASE)  # an environment variable that holds one


@contextlib.contextmanager
def without_secrets() -> Generator[None]:
    """This process's environment without its secrets, for the process started within to take."""
    held = {name: value for name, value in os.environ.items() if SECRET.search(name)}
    for name in held:
        del os.environ[name]
    try:
        yield
    finally:
        os.environ.update(held)


def run[*Ts, R](fn: Callable[[*Ts], R], *args: *Ts, seconds: int) -> R:
    """What fn gives for these arguments, run in a new process, which takes and gives what can be pickled.
    TimeoutError when it does not end within the seconds, killed with every process it started; RuntimeError when it
    ends giving nothing, its error being on stderr."""
    context = multiprocessing.get_context('spawn')
    ours, theirs = cast('tuple[Connection[None, R], Connection[R, None]]', context.Pipe(duplex=False))
    process = context.Process(target=work, args=(theirs, seconds + SPARE, fn, args))
    with without_secrets():
        process.start()
    theirs.close()
    try:
        if not ours.poll(seconds):
            raise TimeoutError(f'{fn.__name__}: not ended in {seconds} s')
        got = ours.recv()
        process.join(CLOSING)
    except EOFError as e:
        raise RuntimeError(f'{fn.__name__}: ended with no result') from e
    else:
        return got
    finally:
        ours.close()
        end(process)


def work[*Ts, R](pipe: 'Connection[R, None]', at_most: int, fn: Callable[[*Ts], R], args: tuple[*Ts]) -> None:
    """The new process: a group of its own, so that end() can tell it from its caller's; an alarm ends it even while a
    pattern keeps Python from running anything else."""
    os.setpgrp()
    _ = signal.alarm(at_most)
    pipe.send(fn(*args))
    pipe.close()


def end(process: BaseProcess) -> None:
    """Kill a process still running, and every one it started: those below it, and those of their groups, as one may
    have left its parent."""
    if process.is_alive() and process.pid is not None:
        for group in groups(process.pid) - {os.getpgrp()}:
            try:
                os.killpg(group, signal.SIGKILL)
            except ProcessLookupError:  # ended since it was listed
                continue
        process.kill()
    process.join()
    process.close()


def groups(pid: int) -> set[int]:
    """The process groups of a process and of every process below it."""
    listed = subprocess.run(['/bin/ps', '-A', '-o', 'pid=,ppid=,pgid='], capture_output=True, text=True, check=True)
    lines = [tuple(map(int, line.split())) for line in listed.stdout.splitlines()]
    below = {pid}
    while more := {p for p, parent, _ in lines if parent in below} - below:
        below |= more
    return {group for p, _, group in lines if p in below}
