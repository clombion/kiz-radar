# Prompts and answers

Why an answer is used, or asked again.

## A prompt is known by its hash

Line-ups, highlights, rooms, genres and pass prices are read from each description by Claude (claude-haiku-5-5), one
festival and one pass per question; ticket pages get first reads (Opus and Sonnet, Fable when they disagree), pairs of
artists a merge review, and a ticket site's broken recipe a repair: a statement of what its pages show (Opus and Sonnet,
Fable when they disagree), then a draft held to it (Opus), or an agent's of either
([Writing a recipe](../guides/writing-a-recipe.md)). A prompt is known by the hash of what is fixed in its request and
shapes its answer: its text (the template in `pipeline/extract/prompts/` or `pipeline/tickets/prompts/`, with the
definitions of its states filled in from `pipeline/states.py`), its record's schema as the checker holds the answer to
it and as sent, and the record of its question and the framing it is sent in (`pipeline/prompt.py`). A recipe's draft is
past what structured outputs take of a schema, so the repair's is the input of a tool the model calls, whose name and
description are in the text in place of a schema as sent, and the checker alone holds the input to it. The model and the
reply's token ceiling are fixed in the request too but no part of the hash: an answer records its model, and a reply
that reaches the ceiling is no answer. Saving an answer first saves the prompt's text in
`pipeline/prompts/asked/<hash>.md`, whose digest is checked again when it is read.

## An answer is current, stale or none

Each answer file holds its answer with where it comes from: the prompt's hash, the model, when, who asked, and the
digest of the message it answered.

| The answer | Its state | In the database |
| -- | -- | -- |
| answers the current prompt, about the message the festival would be asked with today | current | yes |
| answers another prompt | stale | no, until asked again |
| answers another message (the description, title, dates or country changed; for prices, the styles its genres give) | stale | no, until asked again |
| none | none | no |

So editing a template, a state's criterion or a record asks every answer to that prompt again: start **Refresh events**
at once after the push ([Refreshing the events](../guides/refreshing-events.md)). The prices pass is asked with the
styles its festival's current rooms-genres answer gives, so extraction and rooms-genres are asked first, then prices.

A merge review's answer is current while it answers the current prompt about its pair: a claim about two artists is made
on the evidence of its day, so new mentions of either side leave it as it is.

## An answer is checked before it counts

A checker confirms that the answer is its record (`pipeline/records.py`), that every name, quote and price marked
verbatim appears in the description, and that a pass has a style only at a festival whose genres name two dance styles
or more. A failing answer goes back to Claude once, with the checker's lines; a second failure leaves it due for the
next run, as does any call that gives no answer (`pipeline/calls.py`: cut short, busy, unreachable), and the run fails
naming each. A call that can never succeed as made (a bad key) stops the run's requests.

A statement of a ticket page is checked against the page's text: each name, price and quote is in it, and a price and
its fee add up to what a buyer pays. It goes back to its model once. What two of three models say is the statement, and
a page no two of them say the same of is a `disputed` repair, with nothing drafted.

A repair's answer, a recipe's draft, is checked by reading the site's kept pages with it, and by holding what it reads
to that statement, which its drafter is given and cannot change ([Writing a recipe](../guides/writing-a-recipe.md)). Its
errors go back to the model as its tool call's result, for three requests in all; the last draft, when it is refused, is
recorded as a `refused` repair, and nothing asks again by itself. A repair names the prompt it answered and never goes
stale: a change to the repair prompt asks nothing again.

Each festival's answer of a pass is one file, `pipeline/extract/answers/<pass>/event-<id>.json`, which a new answer
replaces; the first extraction's batches of several festivals, every festival of which has its own file since, are gone.
