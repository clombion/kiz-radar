"""What one job of the monthly run hands the next of the ticket pages (.github/workflows/events.yml), as the next one
takes it. The job that gives read what strangers wrote, so the one that takes, with its key or its token, trusts nothing
it is given:

    mise run tickets -- snapshots give FILE   # the pages kept of the reads that broke their recipe, as one zip archive
    mise run tickets -- snapshots take FILE   # keep them here, or none of them
    mise run tickets -- sift                  # set aside each repair or proposal that arrived and that is none

give packs the snapshots of the sites whose recipe is broken (tickets_monthly.broken), PER_SITE festivals of each at
most, the sites in turn, while they fit MOST_PAGE a page and MOST_ALL in all; it names each it leaves out, which no
check of a repair reads: accepting it reads every festival's page live. With none to give it writes no archive. take
writes only files a snapshot has, under the names it has them (NAME), from the bytes in the archive, so no path in it
leads elsewhere and no link is made; one entry that is none of these, one past the limits, or a snapshot that is none
refuses the archive whole, before anything is written.

sift runs in the job that pushes, on what differs from the commit in the sites' repairs and proposals. It puts the
commit's files back first, then writes a site's two again only when nothing is wrong with them (wrong), so that what is
not known to be right is not pushed, and a site refused costs no other its paid work. It exits 1 naming each refused."""

import re
import subprocess
import sys
import zipfile
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import NamedTuple

from pydantic import TypeAdapter, ValidationError

from pipeline import data, files
from pipeline.enums import Model
from pipeline.records import (
    Disputed,
    NoVerdict,
    Proposed,
    Refused,
    RepairEntry,
    SiteName,
    Snapshot,
    Unread,
    errors,
)
from pipeline.tickets_store import (
    PROPOSED,
    REPAIRS,
    SNAPSHOT,
    SNAPSHOTS,
    last_standing,
    proposal_refused,
    snapshot,
    stamped,
)

PER_SITE = (
    6  # the most festivals of a site whose pages are handed on: three are shown to models, each is a check's read
)
MB = 1024 * 1024
MOST_PAGE = 30 * MB  # the most a festival's page may take, unpacked: about 4 MB as measured
MOST_ALL = 150 * MB  # the most they may all take
# a snapshot's file in the archive, as it is under tickets/snapshots/
NAME = re.compile(
    r'(?P<event>[1-9][0-9]*)/(?P<at>[0-9]{8}T[0-9]{6}Z)/(?:snapshot\.json|page\.(?:har|html|txt)|fetched-[0-9]+\.html)'
)


# ---- the pages


def size(folder: Path) -> int:
    return sum(p.stat().st_size for p in folder.iterdir())


def in_turn(sites: Iterable[Sequence[int]]) -> list[int]:
    """The festivals of each site, PER_SITE at most, the first of every site before the second of any."""
    ranked = [(rank, n, i) for n, ids in enumerate(sites) for rank, i in enumerate(ids[:PER_SITE])]
    return [i for _, _, i in sorted(ranked)]


def give(sites: Mapping[str, Sequence[int]], to: Path) -> None:
    """Pack the snapshots of these sites' festivals, those there is room for."""
    kept = {i: found[1] for ids in sites.values() for i in ids if (found := snapshot(i))}
    taken: list[int] = []
    room = MOST_ALL
    for i in in_turn([[i for i in ids if i in kept] for ids in sites.values()]):
        if (n := size(kept[i])) <= min(room, MOST_PAGE):
            taken.append(i)
            room -= n
    if left := sorted(kept.keys() - set(taken)):
        print(f'{len(left)} pages not handed on, past the limits: {", ".join(map(str, left))}')
    if not taken:
        print('no page kept of a recipe that broke')
        return
    with zipfile.ZipFile(to, 'w', zipfile.ZIP_DEFLATED) as z:
        for i in taken:
            for path in sorted(kept[i].iterdir()):
                z.write(path, f'{i}/{kept[i].name}/{path.name}')
    print(f'{len(taken)} pages handed on, {(MOST_ALL - room) / MB:.1f} MB')


class ArchiveError(Exception):
    """An archive of snapshots that is not one give() makes."""


def unpacked(archive: Path) -> dict[PurePosixPath, bytes]:
    """Each file of an archive of snapshots, by its name; ArchiveError at the first that is no snapshot's, or past the
    limits, whatever size the archive says it has."""
    out: dict[PurePosixPath, bytes] = {}
    room = MOST_ALL
    with zipfile.ZipFile(archive) as z:
        for info in z.infolist():
            if not NAME.fullmatch(info.filename) or PurePosixPath(info.filename) in out:
                raise ArchiveError(f'{info.filename!r}: no file of a snapshot, or there twice')
            with z.open(info) as f:
                content = f.read(min(room, MOST_PAGE) + 1)
            if len(content) > min(room, MOST_PAGE):
                raise ArchiveError(f'{info.filename}: past {MOST_PAGE // MB} MB, or {MOST_ALL // MB} MB in all')
            room -= len(content)
            out[PurePosixPath(info.filename)] = content
    return out


def held(folder: PurePosixPath, contents: Mapping[str, bytes]) -> None:
    """Hold a snapshot's files to its record: of the festival and the time its folder names, with each file it says."""
    try:
        snap = Snapshot.model_validate_json(contents.get(SNAPSHOT, b''))
    except ValidationError as e:
        raise ArchiveError('; '.join(errors(e, f'{folder}/{SNAPSHOT}'))) from e
    if folder != PurePosixPath(str(snap.event_id), stamped(snap.at)):
        raise ArchiveError(f'{folder}: the snapshot of {snap.event_id} at {snap.at.isoformat()}')
    if missing := [f.file for f in snap.fetched if f.file not in contents]:
        raise ArchiveError(f'{folder}: without its {", ".join(missing)}')


def take(archive: Path) -> None:
    """Keep the snapshots of an archive, once each is one."""
    try:
        found = unpacked(archive)
        folders: defaultdict[PurePosixPath, dict[str, bytes]] = defaultdict(dict)
        for name, content in found.items():
            folders[name.parent][name.name] = content
        for folder, contents in folders.items():
            held(folder, contents)
    except (ArchiveError, zipfile.BadZipFile) as e:
        sys.exit(f'the pages handed on are refused, none kept: {e}')
    for name, content in found.items():
        files.write(data(SNAPSHOTS) / name, content)
    print(f'{len(folders)} pages taken: {", ".join(sorted(f.parts[0] for f in folders))}')


# ---- the repairs


class Pair(NamedTuple):
    """A site's repairs and its proposal, as their files hold them; None for a file there is not."""

    repairs: bytes | None = None
    proposal: bytes | None = None


SITE: TypeAdapter[str] = TypeAdapter(SiteName)


def site_of(path: str) -> str | None:
    """The site whose repairs or proposal a path is; None when it is neither."""
    p = PurePosixPath(path)
    try:
        site = SITE.validate_python(p.stem)
    except ValidationError:
        return None
    return site if path in {f'{REPAIRS}/{site}.jsonl', f'{PROPOSED}/{site}.json'} else None


def entries_of(site: str, raw: bytes) -> tuple[list[RepairEntry], list[str]]:
    """A site's repairs from their lines, and what is wrong with those that are none."""
    out: list[RepairEntry] = []
    found: list[str] = []
    for n, line in enumerate(raw.splitlines(), 1):
        try:
            out.append(RepairEntry.model_validate_json(line))
        except ValidationError as e:
            found += errors(e, f'{REPAIRS}/{site}.jsonl line {n}')
    return out, found


def by_a_model(site: str, e: RepairEntry) -> bool:
    """Whether a repair is one the monthly run makes: a model's, of this site, and never one accepted or rejected, which
    a person does."""
    made = isinstance(e.outcome, Proposed | Refused | Unread | NoVerdict | Disputed)
    return made and isinstance(e.by, Model) and e.site == site


def wrong(site: str, before: Pair, after: Pair) -> list[str]:
    """What is wrong with a site's repairs and proposal as they arrived, given the commit's: a line that is no repair,
    one of the commit's changed, one added that the monthly run does not make, or a proposal that is not the one its
    standing repair names, or is missing."""
    where = f'{REPAIRS}/{site}.jsonl'
    had, have = before.repairs or b'', after.repairs or b''
    if not have.startswith(had):
        return [f'{where}: a repair recorded before is changed; repairs are only ever added to']
    entries, found = entries_of(site, have)
    if found:
        return found
    if strange := [e for e in entries[len(had.splitlines()) :] if not by_a_model(site, e)]:
        return [
            f'{where}: a repair {e.outcome.repair} by {e.by} of {e.site}, which the monthly run does not make'
            for e in strange
        ]
    last = last_standing(entries)
    if after.proposal is not None:
        return proposal_refused(site, after.proposal, last)
    waits = last is not None and isinstance(last.outcome, Proposed)
    return [f'{PROPOSED}/{site}.json: missing, though the repair that stands proposes it'] if waits else []


def git(*args: str) -> bytes:
    command = ['git', *args]
    return subprocess.run(command, cwd=data(''), capture_output=True, check=True).stdout  # noqa: S603 (git, on the repository the data is in)


def committed() -> dict[str, bytes]:
    """The sites' repairs and proposals, by path, as the commit the run is on has them."""
    names = git('ls-tree', '-r', '-z', '--name-only', 'HEAD', '--', REPAIRS, PROPOSED).decode().split('\0')
    return {name: git('show', f'HEAD:{name}') for name in names if name}


def on_disk() -> dict[str, bytes]:
    return {
        path.relative_to(data('')).as_posix(): path.read_bytes()
        for folder in (REPAIRS, PROPOSED)
        for path in sorted(data(folder).rglob('*'))
        if path.is_file()
    }


def put(path: str, content: bytes | None) -> None:
    if content is None:
        data(path).unlink(missing_ok=True)
    else:
        files.write(data(path), content)


def sift() -> list[str]:
    """Set aside each file of the sites' repairs and proposals that arrived and is not right: the commit's is put back.
    What is wrong with each."""
    before, after = committed(), on_disk()
    changed = sorted(p for p in before.keys() | after.keys() if before.get(p) != after.get(p))
    for path in changed:
        put(path, before.get(path))
    out = [f'{path!r}: no site has such a file' for path in changed if site_of(path) is None]
    for site in sorted({site for path in changed if (site := site_of(path))}):
        paths = f'{REPAIRS}/{site}.jsonl', f'{PROPOSED}/{site}.json'
        pair = Pair(*map(after.get, paths))
        if found := wrong(site, Pair(*map(before.get, paths)), pair):
            out += found
            continue
        for path, content in zip(paths, pair, strict=True):
            put(path, content)
    return out
