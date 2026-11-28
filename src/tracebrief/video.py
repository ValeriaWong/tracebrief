"""Video path (B3; plan.md section 3).

Subtitles first, always. A YouTube link is fetched as public subtitles
only — the video itself is never downloaded. A local mp4 is processed
only when the user supplies the file: keyframes trigger on content
change (plan.md thresholds), and transcription uses faster-whisper
small on CPU, guarded by an import check. When the ASR library is not
installed the mp4 path fails with a clear receipt instead of a fake
transcript.

No third-party dependency is added to the core: this module uses only
urllib + json + re. faster-whisper is an optional extra for the ASR
path only.
"""

import http.cookiejar
import json
import re
import urllib.error
import urllib.parse
import urllib.request

USER_AGENT = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")

# One opener with a cookie jar for the whole module: the watch page
# sets session cookies (VISITOR_INFO1_LIVE, YSC) that the signed
# caption URLs are bound to, so the caption fetch must reuse them.
_OPENER = urllib.request.build_opener(
    urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

# Keyframe trigger thresholds (plan.md section 3; video-keyframe-ppt
# findings, re-implemented and re-tested here, numbers are design
# references): Tier 1 inter-frame difference > 8; Tier 2 content
# growth on a white bottom >= 0.65 with reference-frame diff > 1.2;
# end-of-segment tail diff > 0.5.
TIER1_DIFF = 8.0
TIER2_WHITE_BOTTOM = 0.65
TIER2_REF_DIFF = 1.2
TAIL_DIFF = 0.5


def extract_youtube_id(url):
    """Video id from a YouTube URL (watch, youtu.be, shorts, embed,
    live). Returns None when the URL is not a YouTube video link."""
    if not url:
        return None
    parsed = urllib.parse.urlparse(url)
    host = (parsed.netloc or "").lower()
    if "youtu.be" in host:
        video_id = parsed.path.strip("/").split("/")[0]
        return video_id or None
    if "youtube.com" not in host and "youtube-nocookie.com" not in host:
        return None
    query = urllib.parse.parse_qs(parsed.query)
    if query.get("v"):
        return query["v"][0]
    parts = [p for p in parsed.path.split("/") if p]
    if len(parts) >= 2 and parts[0] in ("shorts", "embed", "live", "v"):
        return parts[1]
    return None


def _http_get(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with _OPENER.open(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _parse_caption_tracks(page_html):
    """Caption tracks from the watch page's player response. Returns a
    list of {baseUrl, languageCode, kind, name} in page order. The
    JSON is found with a brace-balanced scan, not a fixed regex, so a
    long track list still parses."""
    marker = '"captionTracks":'
    start = page_html.find(marker)
    if start < 0:
        return []
    start = page_html.find("[", start + len(marker))
    if start < 0:
        return []
    depth = 0
    for i in range(start, len(page_html)):
        char = page_html[i]
        if char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
            if depth == 0:
                try:
                    raw = json.loads(page_html[start:i + 1])
                except ValueError:
                    return []
                tracks = []
                for item in raw:
                    if not isinstance(item, dict):
                        continue
                    base = item.get("baseUrl")
                    if base:
                        tracks.append({
                            "baseUrl": base,
                            "languageCode": item.get("languageCode", ""),
                            "kind": item.get("kind", ""),
                            "name": ((item.get("name") or {})
                                     .get("simpleText", "")),
                        })
                return tracks
    return []


def _rank_tracks(tracks):
    """Caption tracks in preference order: manual English, auto English,
    any English, any manual track, then the rest. Returns a new list."""
    def rank(track):
        lang = track.get("languageCode", "")
        kind = track.get("kind", "")
        if lang == "en" and not kind:
            return 0
        if lang == "en" and kind == "asr":
            return 1
        if lang.startswith("en"):
            return 2
        if not kind:
            return 3
        return 4
    return sorted(tracks, key=rank)


def _pick_track(tracks):
    """Prefer manual English, then auto-generated English, then any
    English, then any manual track, then the first track."""
    ranked = _rank_tracks(tracks)
    return ranked[0] if ranked else None


def _fetch_track_cues(base):
    """Cues from one caption-track URL: json3 first, timedtext XML as
    fallback. Returns a (possibly empty) cue list; an HTTP error on
    both attempts raises."""
    try:
        data = json.loads(_http_get(base + "&fmt=json3"))
        cues = _parse_json3_cues(data)
        if cues:
            return cues
    except (ValueError, urllib.error.HTTPError):
        pass
    xml_text = _http_get(base)
    return _parse_ttml_cues(xml_text)


def _parse_json3_cues(data):
    """Timedtext json3 -> list of (start_seconds, end_seconds, text)."""
    cues = []
    for event in data.get("events", []):
        if "segs" not in event:
            continue
        text = "".join(seg.get("utf8", "") for seg in event["segs"])
        text = re.sub(r"\s+", " ", text).strip()
        if not text:
            continue
        start = event.get("tStartMs", 0) / 1000.0
        end = start + event.get("dDurationMs", 0) / 1000.0
        cues.append((start, end, text))
    return cues


def _parse_ttml_cues(xml_text):
    """Timedtext XML fallback -> list of (start, end, text)."""
    cues = []
    for match in re.finditer(
            r'<p[^>]*begin="([^"]+)"[^>]*end="([^"]+)"[^>]*>(.*?)</p>',
            xml_text, re.DOTALL):
        def _seconds(stamp):
            parts = stamp.split(":")
            try:
                if len(parts) == 3:
                    return (int(parts[0]) * 3600 + int(parts[1]) * 60
                            + float(parts[2]))
                return float(stamp)
            except ValueError:
                return 0.0
        text = re.sub(r"<[^>]+>", " ", match.group(3))
        text = re.sub(r"\s+", " ", text).strip()
        if text:
            cues.append((_seconds(match.group(1)),
                         _seconds(match.group(2)), text))
    return cues


def fetch_youtube_subtitles(url):
    """Fetch public subtitles for a YouTube link. Subtitles only: no
    video is downloaded. Returns a content dict like the paper
    fetcher's (title, authors, year, text, url, cue_count, kind).
    Raises on any failure; the caller records a failed receipt."""
    video_id = extract_youtube_id(url)
    if not video_id:
        raise ValueError("not a YouTube video URL: %s" % url)
    page_url = "https://www.youtube.com/watch?v=%s" % video_id
    try:
        html = _http_get(page_url)
    except urllib.error.HTTPError as exc:
        raise ValueError("YouTube watch page returned HTTP %s" % exc.code)
    title_match = re.search(r"<title>(.*?)</title>", html, re.DOTALL)
    title = "YouTube video %s" % video_id
    if title_match:
        title = re.sub(r"\s+", " ", title_match.group(1)).strip()
        title = re.sub(r"\s*-\s*YouTube\s*$", "", title) or title
    tracks = _parse_caption_tracks(html)
    if not tracks:
        raise ValueError("no caption tracks on this video")
    # Try tracks in preference order until one returns cues: a track
    # can be listed yet return empty (YouTube serves an empty timedtext
    # body when the signed session cannot be established from this
    # network). At most 3 tracks are tried; the error names what was
    # tried so a failed receipt says why.
    errors = []
    seen_urls = set()
    for track in _rank_tracks(tracks)[:3]:
        base = track["baseUrl"]
        if base in seen_urls:
            continue
        seen_urls.add(base)
        try:
            cues = _fetch_track_cues(base)
        except (ValueError, urllib.error.HTTPError) as exc:
            errors.append("%s (%s): %s" % (track.get("languageCode"),
                                            track.get("kind") or "manual",
                                            exc))
            continue
        if not cues:
            errors.append("%s (%s): timedtext returned no cues"
                          % (track.get("languageCode"),
                             track.get("kind") or "manual"))
            continue
        text = "\n".join(cue[2] for cue in cues)
        return {
            "title": "Subtitles: %s" % title,
            "authors": [],
            "year": None,
            "text": text,
            "url": page_url,
            "cue_count": len(cues),
            "kind": "video subtitle",
            "video_id": video_id,
            "track_kind": track.get("kind") or "manual",
            "track_lang": track.get("languageCode", ""),
        }
    raise ValueError("no caption track returned cues (%s)"
                     % "; ".join(errors))


def parse_srt_text(text):
    """Minimal SRT parser: returns (joined cue text, cue count).
    Header blocks without a time-range line are skipped."""
    blocks = re.split(r"\n\s*\n", (text or "").strip())
    cues = []
    for block in blocks:
        lines = block.strip().splitlines()
        if not any("-->" in ln for ln in lines):
            continue
        body = [ln for ln in lines
                if not ln.strip().isdigit() and "-->" not in ln]
        if body:
            cues.append(" ".join(ln.strip() for ln in body))
    return "\n".join(cues), len(cues)


def parse_srt_file(path):
    """Read an .srt file and return (joined cue text, cue count)."""
    with open(path, "r", encoding="utf-8") as fh:
        return parse_srt_text(fh.read())


def detect_keyframes(frames):
    """Keyframe trigger on a sequence of frame scores (plan.md
    section 3 thresholds). frames is a list of dicts:
    {"t": seconds, "tier1_diff": float, "white_bottom": float,
     "ref_diff": float, "tail_diff": float}.
    Returns a list of trigger dicts {"t", "tier", "reason"}. A frame
    fires on Tier 1 (content change, diff > 8) or Tier 2 (content
    growth on a white bottom >= 0.65 with reference diff > 1.2) or
    the segment-tail rule (tail diff > 0.5). Consecutive Tier 1 hits
    within 1 second of a fired trigger are deferred into the queue
    and reported once, so a burst does not flood the transcript."""
    triggers = []
    last_t = None
    for frame in frames:
        t = frame.get("t", 0)
        tier = None
        reason = ""
        if frame.get("tier1_diff", 0) > TIER1_DIFF:
            tier, reason = 1, "inter-frame diff %.2f > %.1f" % (
                frame["tier1_diff"], TIER1_DIFF)
        elif (frame.get("white_bottom", 0) >= TIER2_WHITE_BOTTOM
                and frame.get("ref_diff", 0) > TIER2_REF_DIFF):
            tier, reason = 2, ("white-bottom %.2f with reference diff "
                               "%.2f" % (frame["white_bottom"],
                                         frame["ref_diff"]))
        elif frame.get("tail_diff", 0) > TAIL_DIFF:
            tier, reason = 3, "segment-tail diff %.2f > %.1f" % (
                frame["tail_diff"], TAIL_DIFF)
        if tier is None:
            continue
        if tier == 1 and last_t is not None and t - last_t < 1.0:
            continue  # deferred burst: one trigger per second max
        triggers.append({"t": t, "tier": tier, "reason": reason})
        last_t = t
    return triggers


def keyframes_from_fixture(data):
    """Convert the fixture keyframes JSON (slide titles + timestamps)
    into timed segments: [{"t", "slide"}]. The fixture is synthetic;
    it exercises the trigger wiring, not a real video."""
    out = []
    for item in (data or {}).get("keyframes", []):
        out.append({"t": item.get("t", 0), "slide": item.get("slide", "")})
    return out


def transcribe_local_mp4(path):
    """Transcribe a user-supplied local mp4 with faster-whisper
    small on CPU. Returns (text, note). Raises RuntimeError with a
    clear reason when faster-whisper is not installed: the mp4 path
    then fails with a receipt instead of a fake transcript. Never
    downloads anything; the file must already exist locally."""
    import os
    if not os.path.exists(path):
        raise ValueError("local file not found: %s" % path)
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        raise RuntimeError(
            "faster-whisper is not installed; local mp4 transcription "
            "needs it (pip install faster-whisper). Subtitles remain "
            "available for video links.")
    model = WhisperModel("small", device="cpu", compute_type="int8")
    segments, _info = model.transcribe(path, beam_size=1)
    parts = []
    for segment in segments:
        parts.append(segment.text.strip())
    text = " ".join(p for p in parts if p)
    if not text:
        raise RuntimeError("faster-whisper returned no transcript")
    return text, "faster-whisper small, CPU, beam 1"
