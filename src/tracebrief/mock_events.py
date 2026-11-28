"""Mock-mode event adapter (B1 only).

Turns fixture content into SAG-style events so the mock run can walk the
whole pipeline end to end and produce a brief skeleton. This is NOT the
real extractor: the real extractor (model-based, 3-5 events per source,
verbatim excerpts) is B2.

Deliberate B1 simplification, stated in the brief itself: one event per
fetched source, kind main_result, statement and excerpt taken from the
fixture text. Fixture abstracts are short paraphrase summaries, NOT the
papers' original abstracts, so mock excerpts are never presented as
quotations from the papers.
"""

import re

MAX_EXCERPT_CHARS = 720


def events_from_fixture(source_id, content):
    """Build the B1 mock events for one fetched fixture source."""
    text = (content.get("text") or "").strip()
    if not text:
        return []
    excerpt = text[:MAX_EXCERPT_CHARS]
    # Statement: the first substantive sentence (longer than 40 chars),
    # not a greeting or a fragment. Falls back to the first sentence.
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
    first = ""
    for sentence in sentences:
        if len(sentence) > 40:
            first = sentence
            break
    if not first and sentences:
        first = sentences[0]
    title = content.get("title") or source_id
    entities = []
    if content.get("authors"):
        last = content["authors"][0].split()[-1]
        entities.append(last)
    if content.get("year"):
        entities.append(str(content["year"]))
    key_term = title.split(":")[0].split("-")[0].strip()
    if key_term:
        entities.append(key_term)
    return [{
        "event_id": "E1",
        "source_id": source_id,
        "kind": "main_result",
        "statement": first,
        "entities": entities[:4],
        "excerpt": excerpt,
        "excerpt_offset": "fixture text, start",
        "mock": True,
    }]
