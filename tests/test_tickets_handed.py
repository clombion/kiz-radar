"""What one job of the monthly run hands the next (pipeline/tickets_handed.py), each side by itself: the pages of the
recipes that broke, as an archive nothing in is trusted of, and the repairs asked for, each held to what it should be
before it is pushed; and the workflow that runs them (.github/workflows/events.yml)."""

import datetime as dt
import json
import re
import zipfile
from collections.abc import Callable
from pathlib import Path

import pytest

from pipeline import ROOT, data, tickets_handed, tickets_monthly
from pipeline.enums import Model, Repair, RepairRefusal
from pipeline.records import (
    Accepted,
    Fetched,
    Json,
    Maker,
    NoVerdict,
    Outcome,
    Proposed,
    Refused,
    RepairEntry,
    Snapshot,
    TooLong,
)
from pipeline.tickets_store import PROPOSED, REPAIRS, SITES, SNAPSHOTS, append_repair, keep, sites, snapshot, stamped
from tests.exports import committed
from tests.fakes import AT
from tests.repository import git

FILES = ('fetched-0.html', 'page.har', 'page.html', 'page.txt')


def kept(event_id: int, text: str = 'Tickets') -> None:
    """A festival's page, kept as a read that broke its recipe keeps it."""
    folder = data('') / 'read'
    folder.mkdir(exist_ok=True)
    for name in FILES:
        _ = (folder / name).write_text(text, encoding='utf-8')
    page = f'https://shop.example/{event_id}'
    fetched = (Fetched(url=page, status=200, file=FILES[0]),)
    _ = keep(
        Snapshot(
            event_id=event_id, at=AT, page=page, recipe='shop@00000000', fetched=fetched, address=page, visible=False
        ),
        folder,
    )


@pytest.fixture
def archive(tmp_path: Path) -> Path:
    return tmp_path / 'snapshots.zip'


def names(archive: Path) -> set[str]:
    with zipfile.ZipFile(archive) as z:
        return {n.split('/')[0] for n in z.namelist()}


def test_the_pages_given_are_the_pages_taken(
    archive: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    kept(7)
    kept(8)
    tickets_handed.give({'shop': [7, 9], 'other': [8]}, archive)  # no page is kept of 9
    before = snapshot(7)
    assert before is not None
    monkeypatch.setattr('pipeline.DATA', tmp_path / 'next')
    tickets_handed.take(archive)
    after = snapshot(7)
    assert after is not None
    assert after[0] == before[0]
    assert {p.name: p.read_bytes() for p in after[1].iterdir()} == {p.name: p.read_bytes() for p in before[1].iterdir()}
    assert snapshot(8) is not None
    assert '2 pages taken: 7, 8' in capsys.readouterr().out


def test_no_page_kept_hands_nothing_on(archive: Path) -> None:
    tickets_handed.give({'shop': [7]}, archive)
    assert not archive.exists()


def test_the_pages_given_stay_within_their_limits(
    archive: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The sites in turn, so that one with many pages leaves room for the others'."""
    for i in (1, 2, 3, 4):
        kept(i)
    kept(5, 'x' * 5000)
    monkeypatch.setattr(tickets_handed, 'MOST_PAGE', 2000)
    monkeypatch.setattr(tickets_handed, 'MOST_ALL', 1200)
    monkeypatch.setattr(tickets_handed, 'PER_SITE', 2)
    tickets_handed.give({'shop': [5, 1, 2, 3], 'other': [4]}, archive)
    assert names(archive) == {'1', '4'}
    assert '3 pages not handed on, past the limits: 2, 3, 5' in capsys.readouterr().out


def crafted(archive: Path, files: dict[str, bytes | str]) -> None:
    with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as z:
        for name, content in files.items():
            z.writestr(name, content)


def a_page(**change: Json) -> dict[str, bytes | str]:
    """A right snapshot's files, by their names in the archive, but for what its record says."""
    page = 'https://shop.example/7'
    record: dict[str, Json] = {
        'event_id': 7, 'at': AT.isoformat(), 'page': page, 'recipe': 'shop@00000000', 'address': page, 'visible': False,
        'fetched': [{'url': page, 'status': 200, 'file': 'fetched-0.html'}],
    }  # fmt: skip
    folder = f'7/{stamped(AT)}'
    return {f'{folder}/snapshot.json': json.dumps(record | change), f'{folder}/fetched-0.html': 'Tickets'}


@pytest.mark.parametrize(
    ('files', 'why'),
    [
        (a_page() | {'../../../sites/shop.json': '{}'}, 'no file of a snapshot'),
        (a_page() | {'/etc/cron.d/x': 'x'}, 'no file of a snapshot'),
        (a_page() | {f'7/{stamped(AT)}/fetched-0.html/../../x.html': 'x'}, 'no file of a snapshot'),
        (a_page() | {f'7/{stamped(AT)}/run.py': 'x'}, 'no file of a snapshot'),
        (a_page() | {f'8/{stamped(AT)}/page.txt': 'x'}, 'snapshot.json'),  # a page with no record
        (a_page(event_id=8), 'the snapshot of 8'),
        (
            a_page(fetched=[{'url': 'https://shop.example', 'status': 200, 'file': 'fetched-1.html'}]),
            'without its fetched-1.html',
        ),
        (a_page(fetched=[{'url': 'x', 'status': 200, 'file': '/proc/self/environ'}]), 'fetched/0/file'),
        (a_page() | {f'7/{stamped(AT)}/page.html': b'0' * 3000}, 'past'),  # 3000 bytes, a few of them in the archive
    ],
)
def test_an_archive_that_is_no_pages_is_refused_whole(
    files: dict[str, bytes | str], why: str, archive: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tickets_handed, 'MOST_PAGE', 2000)
    crafted(archive, files)
    with pytest.raises(SystemExit, match='refused, none kept') as e:
        tickets_handed.take(archive)
    assert why in str(e.value)
    assert not data(SNAPSHOTS).exists()


def test_a_link_in_an_archive_is_kept_as_the_words_it_holds(archive: Path) -> None:
    link = zipfile.ZipInfo(f'7/{stamped(AT)}/page.txt')
    link.external_attr = 0o120777 << 16
    crafted(archive, a_page())
    with zipfile.ZipFile(archive, 'a') as z:
        z.writestr(link, '/proc/self/environ')
    tickets_handed.take(archive)
    found = snapshot(7)
    assert found is not None
    page = found[1] / 'page.txt'
    assert (page.is_symlink(), page.read_text(encoding='utf-8')) == (False, '/proc/self/environ')


def test_a_file_that_is_no_archive_is_refused(archive: Path) -> None:
    _ = archive.write_text('no archive', encoding='utf-8')
    with pytest.raises(SystemExit, match='refused, none kept'):
        tickets_handed.take(archive)


# ---- the repairs

RECIPE = 'goandance.json'


def entry(outcome: Outcome, by: Maker = Model.CLAUDE_OPUS_5_5, site: str = 'goandance') -> RepairEntry:
    return RepairEntry(
        at=AT + dt.timedelta(days=1), site=site, hosts=('goandance.com',), broken='goandance@00000000', prompt='0' * 16,
        by=by, stated=(), checked=(), outcome=outcome,
    )  # fmt: skip


def refused() -> Refused:
    reason = TooLong(refusal=RepairRefusal.TOO_LONG, event_id=7, seconds=1)
    return Refused(repair=Repair.REFUSED, candidate='goandance@11111111', reasons=(reason,))


def proposes(name: str) -> Proposed:
    return Proposed(repair=Repair.PROPOSED, candidate=sites()[name].version, changes=())


def propose(name: str) -> None:
    """A proposal as the run makes one: the recipe the site has serves as well as another."""
    folder = data(PROPOSED)
    folder.mkdir(parents=True, exist_ok=True)
    _ = (folder / f'{name}.json').write_bytes((data(SITES) / f'{name}.json').read_bytes())
    append_repair(entry(proposes(name), site=name))


def arrived() -> dict[str, bytes]:
    return tickets_handed.on_disk()


@pytest.fixture
def before() -> dict[str, bytes]:
    """The commit the job is on, goandance's recipe once refused in it; its repairs and proposals."""
    committed(SITES)
    append_repair(entry(refused()))
    here = data('')
    for args in (['init', '-q'], ['add', '-A'], ['commit', '-q', '--no-verify', '-m', 'before']):
        _ = git('-c', 'user.name=t', '-c', 'user.email=t@t', *args, cwd=here)
    return arrived()


def test_what_the_run_makes_passes(before: dict[str, bytes]) -> None:
    propose('goandance')
    append_repair(entry(NoVerdict(repair=Repair.NO_VERDICT, why='stopped'), site='worldtickets'))
    after = arrived()
    assert len(after) == len(before) + 2
    assert tickets_handed.sift() == []
    assert arrived() == after


def forged() -> None:
    propose('goandance')
    append_repair(entry(Accepted(repair=Repair.ACCEPTED, recipe=sites()['goandance'].version, changes=(), reads=(AT,))))


def by_the_admin() -> None:
    append_repair(entry(refused(), by='admin'))


def of_another_site() -> None:
    lines = data(REPAIRS) / 'goandance.jsonl'
    append_repair(entry(refused(), site='billetweb'))
    other = data(REPAIRS) / 'billetweb.jsonl'
    _ = lines.write_bytes(lines.read_bytes() + other.read_bytes())
    other.unlink()


def no_record() -> None:
    lines = data(REPAIRS) / 'goandance.jsonl'
    _ = lines.write_bytes(lines.read_bytes() + b'{}\n')


def rewritten() -> None:
    (data(REPAIRS) / 'goandance.jsonl').unlink()
    propose('goandance')


def swapped() -> None:
    propose('goandance')
    _ = (data(PROPOSED) / RECIPE).write_bytes((data(SITES) / 'worldtickets.json').read_bytes())


def no_recipe() -> None:
    propose('goandance')
    _ = (data(PROPOSED) / RECIPE).write_text('{"site": "goandance"}', encoding='utf-8')


def left_out() -> None:
    propose('goandance')
    (data(PROPOSED) / RECIPE).unlink()


@pytest.mark.parametrize(
    ('tamper', 'why'),
    [
        (forged, 'a repair accepted by claude-opus-5-5'),
        (by_the_admin, 'a repair refused by admin'),
        (of_another_site, 'of billetweb, which the monthly run does not make'),
        (no_record, 'line 2'),
        (rewritten, 'repairs are only ever added to'),
        (swapped, 'no proposed repair of goandance names it'),
        (no_recipe, f'{PROPOSED}/{RECIPE}'),
        (left_out, 'missing, though the repair that stands proposes it'),
    ],
)
def test_what_the_run_does_not_make_is_put_back_and_costs_no_other_site_its_repair(
    tamper: Callable[[], None], why: str, before: dict[str, bytes]
) -> None:
    propose('worldtickets')
    good = {path: content for path, content in arrived().items() if 'worldtickets' in path}
    tamper()
    found = tickets_handed.sift()
    assert why in '\n'.join(found)
    assert arrived() == before | good


def test_a_file_that_is_no_sites_is_put_away(before: dict[str, bytes]) -> None:
    for name in ('x.py', '.hidden.json', 'deep/goandance.json', 'Upper.json'):
        path = data(PROPOSED) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        _ = path.write_text('{}', encoding='utf-8')
    assert len(tickets_handed.sift()) == 4
    assert arrived() == before


# ---- the workflow

EVENTS = (ROOT / '.github' / 'workflows' / 'events.yml').read_text(encoding='utf-8')


def job(name: str) -> str:
    found = re.search(rf'^  {name}:\n(?:(?:    .*)?\n)+', EVENTS, re.MULTILINE)
    assert found is not None
    return found[0]


def steps(name: str) -> list[str]:
    return re.split(r'^      - ', job(name), flags=re.MULTILINE)[1:]


def minutes(text: str) -> int:
    found = re.search(r'timeout-minutes: (\d+)', text)
    return int(found[1]) if found else 0


def test_the_repairs_end_before_their_step_does_and_the_steps_before_their_job() -> None:
    """A step or a job past its time is killed: what it was paid for since it last wrote is lost, and a job killed hands
    nothing on."""
    [repairs] = [s for s in steps('ask') if '--part repairs' in s]
    assert minutes(repairs) * 60 > tickets_monthly.RUN_S >= tickets_monthly.ASK_S + tickets_monthly.SHOW_S
    limit = minutes(job('ask').partition('steps:')[0])
    assert sum(map(minutes, steps('ask'))) + 10 <= limit  # what has no limit of its own: the checkout, the artifacts
    asks = [s for s in steps('ask') if 'secrets.' in s]
    assert all(minutes(s) and 'continue-on-error: true' in s for s in asks)


def test_the_key_is_only_in_the_steps_that_ask_models() -> None:
    assert 'secrets.' not in job('read') + job('commit') + EVENTS.partition('jobs:')[0]
    [before, *_] = job('ask').partition('steps:')
    assert 'secrets.' not in before
    with_key = [s for s in steps('ask') if 'secrets.' in s]
    ran = re.compile(r'mise run (?:ask --|tickets -- run --part (?:models|repairs))')
    assert len(with_key) == 4
    assert all(ran.search(s) for s in with_key)


def test_the_pages_kept_are_never_in_a_patch() -> None:
    assert 'snapshots/' not in ''.join(re.findall(r'paths: >-\n(?:\s{12,}\S.*\n)+', EVENTS))
    ignored = git('check-ignore', 'pipeline/tickets/snapshots/7/x/page.html')
    assert ignored.strip() == 'pipeline/tickets/snapshots/7/x/page.html'


def test_the_repairs_are_sifted_before_anything_is_pushed_and_told_last() -> None:
    ran = steps('commit')
    [sift] = [i for i, s in enumerate(ran) if 'tickets -- sift' in s]
    assert sift < min(i for i, s in enumerate(ran) if './.github/actions/push' in s)
    assert 'mise run tickets -- broken' in ran[-1]
