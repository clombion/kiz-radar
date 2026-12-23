"""What the pipeline asks a model, and how a prompt is known: by the hash of what is fixed in its request and shapes
its answer.

A Prompt is what is fixed in a request: the system text, the record the answer must be (pipeline/records.py), and the
message's shape: the record of its question and the framing it is set in; the question itself is the festival's own
(message()). Its text sets down the system text, the answer record's schema, which the checker holds the answer to, the
schema as sent, the question record's schema and the framing; its hash is the first records.DIGITS hex digits of that
text's SHA-256. The request has Claude's structured outputs hold the reply to the schema as sent; an answer record past
what they take of one (past_limits) is given as the input of a tool instead (Tool), whose schema is the one checked: its
text sets down the tool's name and description in place of a schema as sent, and the checker alone holds the input to
it. So editing a template, a state's criterion (pipeline/states.py) or a record, a constraint only the checker enforces
included, or the way a question is framed, changes the hash of every prompt it is in. Two things fixed in a request are
no part of it. The model: an answer records it as where it comes from, not as what it answered. And the reply's token
ceiling (extract/ask.py, MAX_TOKENS): it shapes no answer that ends, since a reply that reaches it is cut short and no
answer at all (call_cause truncated); raising it would only ask everything again for nothing.

The current prompts are current(name): the three extraction passes' (pipeline/extract/prompts/<template>.md, answered as
a records.Batch of its entries; PASSES), the first read's (the prices prompt, then
pipeline/tickets/prompts/first-read.md, answered as records.FirstReadAnswer, the part of a first read a model writes), a
merge's review's (pipeline/extract/prompts/merge-review.md), a ticket page's statement's
(pipeline/tickets/prompts/page-statement.md, answered as records.Statement; pipeline/tickets_statement.py) and a
recipe's repair's (pipeline/tickets/prompts/recipe-repair.md, answered as records.RecipeDraft, by a model through its
tool, mise run tickets -- recipe ask, or by an agent through recipe fill; pipeline/tickets_repair.py). An answer, a
first read or a repair records the hash it answered, and is current while is_current(name, hash). Whatever writes one
archives its prompt first (archive(), whose Archived saving an answer takes), so every hash a file names has its text in
pipeline/prompts/asked/<hash>.md, which asked() reads back only while it still has that hash.
"""

import json
from collections.abc import Iterator
from dataclasses import dataclass
from functools import cache, cached_property
from pathlib import Path

from pipeline import ROOT, data, files, records, states
from pipeline.records import (
    Asked,
    AskedPrices,
    Batch,
    Entry,
    Extracted,
    Json,
    Name,
    PassName,
    Priced,
    Record,
    RoomsGenres,
)

type Schema = dict[str, Json]

ASKED = 'pipeline/prompts/asked'  # every prompt an answer or a read followed, by its hash
CHECKED, SENT = '\n\n======== schema as checked ========\n\n', '\n\n======== schema as sent ========\n\n'
TOOL = '\n\n======== tool ========\n\n'
ASKED_AS, FRAMED = '\n\n======== question as asked ========\n\n', '\n\n======== message ========\n\n'
QUESTION = '{question}'  # where a framing sets its question's JSON
EXTRACT_DIR, TICKETS_DIR = ROOT / 'pipeline' / 'extract', ROOT / 'pipeline' / 'tickets'
# what structured outputs leave to the checker: lengths, ranges and patterns; and the annotations
UNSENT = frozenset(
    {
        'title',
        'default',
        'discriminator',
        'minLength',
        'maxLength',
        'minimum',
        'maximum',
        'exclusiveMinimum',
        'minItems',
    }
    | {'pattern'}
)
# the most of each a schema may hold for structured outputs to take it, on the models up to Claude 5.5
# (https://platform.claude.com/docs/en/build-with-claude/structured-outputs/schema-rules#explicit-limits)
MOST_OPTIONAL, MOST_UNIONS = 24, 16


def schema_of(record: type[Record]) -> Schema:
    """The record's JSON Schema, without the titles pydantic gives every part, or the docstrings of the state enums
    (the prompts define the states)."""

    def plain(node: Json) -> Json:
        if isinstance(node, list):
            return [plain(v) for v in node]
        if not isinstance(node, dict):
            return node
        return {
            k: plain(v)
            for k, v in node.items()
            if not (k == 'title' and isinstance(v, str)) and not (k == 'description' and 'enum' in node)
        }

    out: Schema = record.model_json_schema()
    return {k: plain(v) for k, v in out.items() if k != 'title'}


def inlined(node: Json, defs: Schema) -> Json:
    """The schema with each "$ref": "#/$defs/<name>" replaced by its definition."""
    if isinstance(node, list):
        return [inlined(v, defs) for v in node]
    if not isinstance(node, dict):
        return node
    out = {k: inlined(v, defs) for k, v in node.items() if k not in {'$ref', '$defs'}}
    if (ref := node.get('$ref')) is None:
        return out
    if not isinstance(ref, str) or not isinstance(target := inlined(defs[ref.removeprefix('#/$defs/')], defs), dict):
        raise TypeError(f'{ref!r}: a reference names a definition, an object')
    return target | out


def api_schema(schema: Schema) -> Schema:
    """The schema as structured outputs accept it: references inlined, none of the constraints the checker keeps
    (UNSENT), and anyOf for oneOf."""

    def strip(node: Json) -> Json:
        if isinstance(node, list):
            return [strip(v) for v in node]
        if not isinstance(node, dict):
            return node
        return {('anyOf' if k == 'oneOf' else k): strip(v) for k, v in node.items() if k not in UNSENT}

    if not isinstance(defs := schema.get('$defs', {}), dict):
        raise TypeError(f'$defs {defs!r}: the definitions are an object')
    if not isinstance(out := strip(inlined(schema, defs)), dict):
        raise TypeError('a schema is an object')
    return out


def nodes(node: Json) -> Iterator[Schema]:
    """Every object in a schema, itself first."""
    if isinstance(node, dict):
        yield node
    for v in node.values() if isinstance(node, dict) else node if isinstance(node, list) else ():
        yield from nodes(v)


def past_limits(sent: Schema) -> str | None:
    """What says a schema as sent is past what structured outputs take, once it is: its optional properties, and its
    unions (anyOf)."""
    optional = unions = 0
    for n in nodes(sent):
        unions += isinstance(n.get('anyOf'), list)
        if isinstance(properties := n.get('properties'), dict):
            required = n.get('required')
            optional += len(properties.keys() - set(required if isinstance(required, list) else ()))
    if optional <= MOST_OPTIONAL and unions <= MOST_UNIONS:
        return None
    return f'{optional} optional properties of {MOST_OPTIONAL} at most, {unions} unions of {MOST_UNIONS} at most'


def dumped(schema: Json) -> str:
    return json.dumps(schema, ensure_ascii=False, sort_keys=True, indent=1)


@dataclass(frozen=True)
class Archived:
    """A prompt whose text is in pipeline/prompts/asked/ under its hash (Prompt.archive)."""

    hash: str
    path: Path


@dataclass(frozen=True)
class Tool:
    """The tool a model gives its answer by, as the tool's input: its name, and what it is told of it."""

    name: str
    description: str


@dataclass(frozen=True)
class Prompt:
    system: str
    record: type[Record]  # what the answer is
    question: type[Record]  # what the message asks about
    framing: str  # the message, its question's JSON at QUESTION
    tool: Tool | None = (
        None  # what a model calls with its answer; None: structured outputs hold its reply to the schema
    )

    def __post_init__(self) -> None:
        if self.framing.count(QUESTION) != 1:
            raise ValueError(f'a framing sets its question once, at {QUESTION}: {self.framing!r}')
        if self.tool is None and (past := past_limits(self.sent_schema)):
            raise ValueError(f'{self.record.__name__}: a schema structured outputs refuse, for a tool instead: {past}')

    @cached_property
    def schema(self) -> Schema:
        return schema_of(self.record)

    @cached_property
    def sent_schema(self) -> Schema:
        return api_schema(self.schema)

    @cached_property
    def text(self) -> str:
        asked_as = dumped(schema_of(self.question))
        return (
            self.system
            + CHECKED
            + dumped(self.schema)
            + (f'{TOOL}{t.name}: {t.description}' if (t := self.tool) else SENT + dumped(self.sent_schema))
            + ASKED_AS
            + asked_as
            + FRAMED
            + self.framing
            + '\n'
        )

    @cached_property
    def hash(self) -> str:
        return records.digest(self.text)

    def message(self, question: Record) -> str:
        """The message asking this question: its JSON, in the framing."""
        if type(question) is not self.question:
            raise TypeError(f'{type(question).__name__}: this prompt asks a {self.question.__name__}')
        return self.framing.replace(QUESTION, question.model_dump_json(indent=1))

    def archive(self) -> Archived:
        """Save the prompt's text under its hash, unless the file there already holds it."""
        path = data(ASKED) / f'{self.hash}.md'
        if not (path.exists() and records.digest(path.read_text(encoding='utf-8')) == self.hash):
            files.write(path, self.text)
        return Archived(self.hash, path)


class Pass[E: Entry, Q: Asked]:
    """An extraction pass: its name, its template (pipeline/extract/prompts/<template>.md), the record of a
    festival's entry in its answer, and the record of a festival in its question. Read-only, so that a pass of
    particular records is a pass of entries (PASSES)."""

    __slots__ = ('_asked', '_entry', '_name', '_template')
    _name: PassName
    _template: str
    _entry: type[E]
    _asked: type[Q]

    def __init__(self, name: PassName, template: str, entry: type[E], asked: type[Q]) -> None:
        self._name, self._template, self._entry, self._asked = name, template, entry, asked

    @property
    def name(self) -> PassName:
        return self._name

    @property
    def template(self) -> str:
        return self._template

    @property
    def entry(self) -> type[E]:
        return self._entry

    @property
    def asked(self) -> type[Q]:
        return self._asked

    @property
    def question(self) -> type[Record]:  # (Batch[Q], which would hold the pass invariant in Q)
        """The record of the pass's question: a batch of one festival, as the pass asks about it."""
        return Batch[self._asked]


def answer[E: Entry, Q: Asked](pass_: Pass[E, Q]) -> type[Batch[E]]:
    """The record of the pass's answer: a batch of its entries."""
    return Batch[pass_.entry]


EXTRACT = Pass('extract', 'extract', Extracted, Asked)
ROOMS_GENRES = Pass('rooms_genres', 'rooms-genres', RoomsGenres, Asked)
PRICES = Pass('prices', 'prices', Priced, AskedPrices)
PASSES: tuple[Pass[Entry, Asked], ...] = (EXTRACT, ROOMS_GENRES, PRICES)


def template(path: Path) -> str:
    return states.fill(path.read_text(encoding='utf-8'), path.name)


FILL_RECIPE = Tool(
    'fill_recipe',
    "Give the site's recipe, whole: how each field of a ticket is read, or that the page shows none, and the recipe's "
    'other settings; or that no recipe can read the site. Every field is given: an omitted one is an error. The recipe '
    'reads the pages as they were fetched, held to what each is stated to show, and the result says each error found: '
    'then call it again with the whole corrected draft. A draft with no error ends the task.',
)
FRAMING = f'Batch input:\n{QUESTION}'  # an extraction pass's message


@cache
def current(name: Name) -> Prompt:
    """The current prompt of an extraction pass, of the first read ('first_read'), of a merge's review
    ('merge_review'), of a ticket page's statement ('page_statement'), or of a recipe's repair ('recipe_repair')."""
    if name == 'first_read':
        system = current('prices').system + '\n\n' + template(TICKETS_DIR / 'prompts' / 'first-read.md')
        return Prompt(system, records.FirstReadAnswer, records.ReadQuestion, QUESTION)
    if name == 'page_statement':
        state = template(TICKETS_DIR / 'prompts' / 'page-statement.md')
        return Prompt(state, records.Statement, records.StatementQuestion, QUESTION)
    if name == 'recipe_repair':
        repair = template(TICKETS_DIR / 'prompts' / 'recipe-repair.md')
        return Prompt(repair, records.RecipeDraft, records.RepairQuestion, QUESTION, FILL_RECIPE)
    if name == 'merge_review':
        merge = template(EXTRACT_DIR / 'prompts' / 'merge-review.md')
        return Prompt(merge, records.MergeAnswer, records.MergeQuestion, f'Pair:\n{QUESTION}')
    pass_ = next(p for p in PASSES if p.name == name)
    template_ = template(EXTRACT_DIR / 'prompts' / f'{pass_.template}.md')
    return Prompt(template_, answer(pass_), pass_.question, FRAMING)


def is_current(name: Name, hash_: str) -> bool:
    """Whether an answer or a first read naming this hash answered the current prompt."""
    return hash_ == current(name).hash


def asked(hash_: str) -> str:
    """The text of an archived prompt, which its hash names still."""
    path = data(ASKED) / f'{hash_}.md'
    if not path.exists():
        raise LookupError(f'prompt {hash_}: no {ASKED}/{hash_}.md')
    if records.digest(text := path.read_text(encoding='utf-8')) != hash_:
        raise ValueError(f'{ASKED}/{hash_}.md: its text has another hash, {records.digest(text)}')
    return text
