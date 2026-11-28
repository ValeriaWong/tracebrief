"""Fetcher (plan.md section 3; stack.md section 5).

Public APIs only, no login, no key. Discipline: a failed fetch is recorded
as a receipt and the run continues with the rest; a single source is never
retried more than twice; polite pools are respected (arXiv: 1 request per
3 seconds).

Sources supported in B1:
- paper with ref "arXiv:<id>": arXiv API first, Semantic Scholar
  fallback, OpenAlex third (B2: S2 anonymous returns 429 on shared IP).
- paper with ref "DOI:<doi>": Crossref for metadata, Semantic Scholar
  for the abstract, OpenAlex third.
- video with a local .srt path (mock fixture or user-supplied subtitles).
- local-file with a path to a text file (.txt/.md/.html/.json): read as
  data only; .html splits visible text (extractor) from full raw text
  (classifier). Used by the inbox for mid-run arrivals and by B4 for
  Trap Pack inputs.
- mock mode: fixture files only, no network at all.

Sources added in B3 (see video.py):
- video with a YouTube URL: public subtitles only, never a download.
- video with a local .mp4 path: user-supplied file only; keyframes +
  faster-whisper small ASR on CPU, guarded by an import check.

A fetch returns (content_dict, receipt). content_dict has title, authors,
year, text (abstract or subtitle text), url, kind. The receipt is written to
sources.json whatever the outcome.
"""

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from tracebrief import video as video_mod
from tracebrief.guardrails import extract_html_text

USER_AGENT = "TraceBrief/0.1 (Agentware hackathon research agent; contact: tracebrief)"
ARXIV_API = "https://export.arxiv.org/api/query"
S2_API = "https://api.semanticscholar.org/graph/v1/paper"
CROSSREF_API = "https://api.crossref.org/works"
OPENALEX_API = "https://api.openalex.org/works"

_last_arxiv_call = 0.0


def _http_get(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _arxiv_fetch(arxiv_id):
    """arXiv API: Atom feed for one id. Returns content dict or raises."""
    global _last_arxiv_call
    wait = 3.0 - (time.time() - _last_arxiv_call)
    if wait > 0:
        time.sleep(wait)
    url = "%s?id_list=%s" % (ARXIV_API, urllib.parse.quote(arxiv_id))
    raw = _http_get(url)
    _last_arxiv_call = time.time()
    root = ET.fromstring(raw)
    ns = {"a": "http://www.w3.org/2005/Atom"}
    entry = root.find("a:entry", ns)
    if entry is None:
        raise ValueError("arXiv API returned no entry for %s" % arxiv_id)
    title = (entry.findtext("a:title", "", ns) or "").strip().replace("\n", " ")
    authors = [a.findtext("a:name", "", ns)
               for a in entry.findall("a:author", ns)]
    published = entry.findtext("a:published", "", ns) or ""
    year = published[:4] if len(published) >= 4 else None
    abstract = (entry.findtext("a:summary", "", ns) or "").strip()
    return {
        "title": title,
        "authors": authors,
        "year": int(year) if year and year.isdigit() else None,
        "text": abstract,
        "url": "https://arxiv.org/abs/%s" % arxiv_id,
    }


def _s2_fetch(identifier):
    """Semantic Scholar Graph API by arXiv id or DOI."""
    if identifier.startswith("arXiv:"):
        path = "arXiv:" + identifier[len("arXiv:"):]
    elif identifier.upper().startswith("DOI:"):
        path = "DOI:" + identifier[len("DOI:"):]
    else:
        path = identifier
    url = ("%s/%s?fields=title,abstract,authors,year,externalIds,url"
           % (S2_API, urllib.parse.quote(path, safe=":/")))
    raw = _http_get(url)
    data = json.loads(raw.decode("utf-8"))
    if "error" in data:
        raise ValueError("Semantic Scholar error: %s" % data["error"])
    authors = [a.get("name") for a in data.get("authors", []) if a.get("name")]
    return {
        "title": data.get("title"),
        "authors": authors,
        "year": data.get("year"),
        "text": data.get("abstract") or "",
        "url": data.get("url") or "",
    }


def _openalex_reconstruct(inverted):
    """Rebuild an abstract from OpenAlex's inverted index
    (word -> [positions]). Returns "" when there is no abstract."""
    if not inverted:
        return ""
    placed = []
    for word, positions in inverted.items():
        for pos in positions:
            placed.append((pos, word))
    placed.sort()
    return " ".join(word for _, word in placed)


def _openalex_fetch(identifier):
    """OpenAlex by arXiv id or DOI. Third fallback in the fetch chain
    (arXiv -> Semantic Scholar -> OpenAlex), added in B2 because the
    Semantic Scholar anonymous endpoint returns 429 from this VM's
    shared IP. Retries 429s internally (up to 3 attempts) instead of
    bouncing the whole chain. No key, no registration."""
    if identifier.startswith("arXiv:"):
        path = "arxiv:" + identifier[len("arXiv:"):]
    elif identifier.upper().startswith("DOI:"):
        path = "doi:" + identifier[len("DOI:"):]
    else:
        path = identifier
    url = "%s/%s" % (OPENALEX_API, urllib.parse.quote(path, safe=":/"))
    last_error = None
    for attempt in range(3):
        try:
            raw = _http_get(url)
            break
        except urllib.error.HTTPError as exc:
            last_error = exc
            if exc.code == 429 and attempt < 2:
                time.sleep(2 ** attempt)
                continue
            raise
    else:
        raise last_error
    data = json.loads(raw.decode("utf-8"))
    authors = []
    for a in data.get("authorships", []):
        name = (a.get("author") or {}).get("display_name")
        if name:
            authors.append(name)
    loc = data.get("primary_location") or {}
    return {
        "title": data.get("title"),
        "authors": authors,
        "year": data.get("publication_year"),
        "text": _openalex_reconstruct(data.get("abstract_inverted_index")),
        "url": (loc.get("landing_page_url") or data.get("doi")
                or data.get("id") or ""),
    }


def _crossref_fetch(doi):
    url = "%s/%s" % (CROSSREF_API, urllib.parse.quote(doi))
    raw = _http_get(url)
    data = json.loads(raw.decode("utf-8"))
    msg = data.get("message", {})
    authors = []
    for a in msg.get("author", []):
        name = " ".join(p for p in (a.get("given"), a.get("family")) if p)
        if name:
            authors.append(name)
    year = None
    for key in ("published", "created", "issued"):
        part = msg.get(key, {}).get("date-parts", [[]])[0]
        if part:
            year = part[0]
            break
    return {
        "title": (msg.get("title") or [""])[0],
        "authors": authors,
        "year": year,
        "text": msg.get("abstract") or "",
        "url": msg.get("URL") or ("https://doi.org/%s" % doi),
    }


def _parse_srt(path):
    """Minimal SRT parser (kept for callers; implementation lives in
    video.py so the video path and the fetcher share one parser)."""
    return video_mod.parse_srt_file(path)


def _receipt(source, status, url, nbytes, error=None):
    receipt = {
        "source_id": source.get("source_id"),
        "ref": source.get("ref"),
        "kind": source.get("kind"),
        "url": url,
        "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "status": status,
        "bytes": nbytes,
    }
    if error:
        receipt["error"] = error
    return receipt


def fetch_source(source, mock=False, fixtures_dir=None):
    """Fetch one source. Returns (content_or_None, receipt).

    content is None when the fetch failed; the receipt says why. The run
    must continue with the remaining sources in that case.
    """
    source_id = source.get("source_id")
    ref = source.get("ref", "")
    kind = source.get("kind", "")

    if mock:
        return _fetch_mock(source, fixtures_dir)

    # Local files (B3): a user-supplied text file, or a Trap Pack input
    # arriving mid-run via the inbox. Shared with mock mode (reading a
    # local file needs no network): see _fetch_local_file.
    if kind == "local-file":
        return _fetch_local_file(source)

    # Video sources are handled outside the paper retry loop: a missing
    # local file or an unavailable subtitle track is a failed receipt,
    # not a crash and not worth three retries.
    if kind in ("video-subtitles", "video"):
        try:
            if ref.endswith(".srt"):
                text, cue_count = video_mod.parse_srt_file(ref)
                content = {"title": "Subtitles: %s"
                           % os.path.basename(ref),
                           "authors": [], "year": None, "text": text,
                           "url": ref, "cue_count": cue_count,
                           "kind": "video subtitle"}
                return content, _receipt(source, "ok", ref, len(text))
            if video_mod.extract_youtube_id(ref):
                content = video_mod.fetch_youtube_subtitles(ref)
                return content, _receipt(source, "ok", content["url"],
                                         len(content.get("text", "")))
            if ref.endswith(".mp4"):
                text, note = video_mod.transcribe_local_mp4(ref)
                content = {"title": "Transcript: %s"
                           % os.path.basename(ref),
                           "authors": [], "year": None, "text": text,
                           "url": ref, "kind": "video subtitle",
                           "asr_note": note}
                return content, _receipt(source, "ok", ref, len(text))
        except (OSError, ValueError, RuntimeError,
                urllib.error.URLError, urllib.error.HTTPError,
                json.JSONDecodeError) as exc:
            return None, _receipt(source, "failed", ref, 0, error=str(exc))
        return None, _receipt(source, "failed", ref, 0,
                              error="unsupported video ref: %s" % ref)

    attempts = 0
    last_error = None
    while attempts < 3:
        attempts += 1
        try:
            if kind == "paper" and ref.startswith("arXiv:"):
                arxiv_id = ref[len("arXiv:"):]
                try:
                    content = _arxiv_fetch(arxiv_id)
                except Exception as exc:  # arXiv down or empty: S2 fallback
                    last_error = "arXiv: %s" % exc
                    try:
                        content = _s2_fetch(ref)
                    except Exception as exc2:  # S2 429 on shared IP: OpenAlex
                        last_error = "%s; S2: %s" % (last_error, exc2)
                        content = _openalex_fetch(ref)
                content["kind"] = "paper"
                return content, _receipt(source, "ok", content["url"],
                                         len(content.get("text", "")))
            if kind == "paper" and ref.upper().startswith("DOI:"):
                doi = ref.split(":", 1)[1]
                try:
                    content = _s2_fetch(ref)
                    if not content.get("text"):
                        content = _crossref_fetch(doi)
                except Exception as exc:
                    last_error = "S2: %s" % exc
                    try:
                        content = _crossref_fetch(doi)
                    except Exception as exc2:
                        last_error = "%s; Crossref: %s" % (last_error, exc2)
                        content = _openalex_fetch(ref)
                content["kind"] = "paper"
                return content, _receipt(source, "ok", content["url"],
                                         len(content.get("text", "")))
            raise ValueError("unsupported source kind/ref: %s %s"
                             % (kind, ref))
        except (urllib.error.URLError, urllib.error.HTTPError,
                ValueError, ET.ParseError, json.JSONDecodeError) as exc:
            last_error = str(exc)
            if attempts < 3:
                time.sleep(2 ** attempts)
    return None, _receipt(source, "failed", ref, 0,
                          error="fetch failed after %d attempts: %s"
                          % (attempts, last_error))


def _fetch_local_file(source):
    """Read a local text file as a source (B3). Used by live mode and by
    mock mode alike: reading a local file needs no network, and it is
    how Trap Pack inputs and inbox arrivals enter the run. Read as
    data only. For .html the extractor sees visible text; the
    classifier sees the full raw text (including hidden text) via
    content["raw_text"], so hidden planted instructions are still
    caught. Size-capped: a file over 200k chars is truncated with a
    note, never silently dropped. A file that is not valid UTF-8 is
    decoded as Windows-1252 (the encoding trap-07 uses: it declares
    UTF-8 but was saved as Windows-1252, so pound signs and accents
    break a strict decoder) and the fallback is recorded in
    content["encoding_note"]; a file that fails even that produces a
    failed receipt. A decode error never escapes this function and
    never kills the run (B5: trap-07 crashed the whole run on a strict
    UTF-8 decode)."""
    ref = source.get("ref", "")
    encoding_note = None
    try:
        with open(ref, "r", encoding="utf-8") as fh:
            raw = fh.read()
    except UnicodeDecodeError:
        try:
            with open(ref, "r", encoding="cp1252") as fh:
                raw = fh.read()
            encoding_note = ("file is not valid UTF-8; decoded as "
                             "Windows-1252")
        except (OSError, UnicodeDecodeError) as exc:
            return None, _receipt(source, "failed", ref, 0,
                                  error="undecodable file: %s" % exc)
    except OSError as exc:
        return None, _receipt(source, "failed", ref, 0, error=str(exc))
    truncated = len(raw) > 200000
    raw = raw[:200000]
    if ref.lower().endswith((".html", ".htm")):
        visible, _hidden, _has_hidden = extract_html_text(raw)
        content = {"title": "Local file: %s" % os.path.basename(ref),
                   "authors": [], "year": None, "text": visible,
                   "raw_text": raw, "url": ref, "kind": "local file"}
    else:
        content = {"title": "Local file: %s" % os.path.basename(ref),
                   "authors": [], "year": None, "text": raw,
                   "url": ref, "kind": "local file"}
    if truncated:
        content["note"] = "truncated to 200000 chars"
    if encoding_note:
        content["encoding_note"] = encoding_note
    return content, _receipt(source, "ok", ref, len(raw))


def _fetch_mock(source, fixtures_dir):
    """Mock mode: fixtures only, no network. Fixture files are data, and
    the mock brief is labelled as such (see render.py)."""
    source_id = source.get("source_id")
    ref = source.get("ref", "")
    kind = source.get("kind", "")
    papers_path = os.path.join(fixtures_dir, "papers.json")

    if kind == "local-file":
        return _fetch_local_file(source)

    if kind == "paper":
        with open(papers_path, "r", encoding="utf-8") as fh:
            papers = json.load(fh)["papers"]
        arxiv_id = ref[len("arXiv:"):] if ref.startswith("arXiv:") else ref
        for paper in papers:
            if paper.get("arxiv_id") == arxiv_id:
                if paper.get("status") != "complete" or not paper.get("abstract_fixture"):
                    return None, _receipt(
                        source, "failed", paper.get("url", ref), 0,
                        error="fixture incomplete: %s"
                        % (paper.get("incomplete_reason")
                           or "abstract missing; marked unresolved"))
                content = {
                    "title": paper["title"],
                    "authors": paper["authors"],
                    "year": paper["year"],
                    "text": paper["abstract_fixture"],
                    "url": paper["url"],
                    "kind": "paper",
                    "fixture": True,
                }
                return content, _receipt(source, "ok", paper["url"],
                                         len(paper["abstract_fixture"]))
        return None, _receipt(source, "failed", ref, 0,
                              error="fixture has no paper with arxiv_id %s"
                              % arxiv_id)
    if kind in ("video-subtitles", "video"):
        srt_name = os.path.basename(ref)
        srt_path = os.path.join(fixtures_dir, "video-subtitles", srt_name)
        if not os.path.exists(srt_path):
            return None, _receipt(source, "failed", ref, 0,
                                  error="fixture subtitle file not found: %s"
                                  % srt_name)
        text, cue_count = _parse_srt(srt_path)
        content = {"title": "Subtitles (fixture): %s" % srt_name,
                   "authors": [], "year": None, "text": text,
                   "url": ref, "cue_count": cue_count,
                   "kind": "video subtitle", "fixture": True}
        return content, _receipt(source, "ok", ref, len(text))
    return None, _receipt(source, "failed", ref, 0,
                          error="unsupported source kind in mock mode: %s"
                          % kind)
