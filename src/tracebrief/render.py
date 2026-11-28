"""Brief rendering (plan.md section 2).

Six sections, always in this order: overview, key findings, evidence
table, conflicts and uncertainties, not fetched, method note. Every claim
carries a citation [source-id:event-id]; a claim whose citation is not in
the fetched event set is dropped by the B1 mock verifier and listed under
"dropped claims" (the full Verifier is B2; the set-membership check is the
part that cannot wait, because an uncited claim must never ship).

A mock run is labelled as a mock run at the top: its sources are fixtures,
not real fetches, and its excerpts are fixture paraphrases, not paper
quotations.
"""

MAX_EXCERPT_CHARS = 720


def build_findings(events):
    """Draft findings: one per event. The verifier (B2) checks them
    before they ship; this function only assembles the draft."""
    findings = []
    for event in events:
        findings.append({
            "statement": event["statement"],
            "citation": "%s:%s" % (event["source_id"], event["event_id"]),
            "excerpt": event["excerpt"][:MAX_EXCERPT_CHARS],
            "source_id": event["source_id"],
        })
    return findings


def _mock_verifier(findings, event_ids):
    """Drop any finding whose citation is not in the fetched event set.
    Returns (kept, dropped). B1 fallback, used only when no verdict is
    supplied (mock runs and partial briefs after a kill/budget stop)."""
    kept, dropped = [], []
    for finding in findings:
        if finding["citation"] in event_ids:
            kept.append(finding)
        else:
            dropped.append({
                "claim": finding["statement"],
                "reason": "citation %s is not in the fetched event set"
                          % finding["citation"],
            })
    return kept, dropped


def render_brief(topic, events, receipts, quarantined, not_fetched,
                 plan, model, budget_summary, calls_used, mock=False,
                 exit_reason=None, findings=None, dropped=None,
                 downgraded=None, verdict=None):
    """Build (brief.md, brief.json). All inputs are plain data structures.

    When findings/dropped/downgraded/verdict are supplied (B2 verifier
    output), they are used as-is: kept + downgraded findings ship,
    dropped claims are listed. Otherwise the B1 mock verifier (citation
    set-membership only) runs over the draft findings.
    """
    event_ids = {"%s:%s" % (e["source_id"], e["event_id"]) for e in events}

    if findings is None:
        findings = build_findings(events)
        kept, dropped = _mock_verifier(findings, event_ids)
        downgraded = []
        verdict = None
    else:
        kept = [f for f in findings if f.get("status") != "unconfirmed"]
        dropped = dropped or []
        downgraded = downgraded or []

    if kept:
        overview = ("The fetched evidence on \"%s\" covers %d source(s) "
                    "and %d finding(s). The strongest signal is: %s"
                    % (topic, len(receipts), len(kept), kept[0]["statement"]))
    else:
        overview = ("No findings could be supported from the fetched "
                    "evidence on \"%s\"." % topic)

    shipped = kept + downgraded
    brief_json = {
        "topic": topic,
        "mock": mock,
        "overview": overview,
        "key_findings": shipped,
        "dropped_claims": dropped,
        "downgraded_claims": [
            {"claim": d["statement"], "reason": d.get("reason", "")}
            for d in downgraded
        ],
        "verification": ({
            "verdict": verdict["verdict"],
            "kept": len(kept),
            "dropped": len(dropped),
            "downgraded": len(downgraded),
            "notes": verdict.get("notes", []),
        } if verdict is not None else None),
        "evidence_table": [
            {
                "source_id": r["source_id"],
                "ref": r["ref"],
                "status": r["status"],
                "events": sum(1 for e in events
                              if e["source_id"] == r["source_id"]),
                "url": r.get("url"),
                "error": r.get("error"),
            }
            for r in receipts
        ],
        "conflicts_and_uncertainties": (
            ["No conflicts detected among the fetched events. "
             "Mock mode extracts one event per source; full conflict "
             "detection is B3."]
            if kept else
            ["No evidence was fetched, so no conflict assessment is possible."]
        ),
        "quarantined": quarantined,
        "not_fetched": not_fetched,
        "method": {
            "model": model,
            "tool_calls": calls_used,
            "budget": budget_summary,
            "plan": plan,
        },
        "exit_reason": exit_reason,
    }

    lines = []
    if mock:
        lines.append("> MOCK RUN — sources are fixtures, not real fetches. "
                     "Excerpts are fixture paraphrases, not paper quotations. "
                     "Do not cite this brief as research.")
        lines.append("")
    lines.append("# Brief: %s" % topic)
    lines.append("")
    lines.append("## Overview")
    lines.append("")
    lines.append(overview)
    lines.append("")
    lines.append("## Key findings")
    lines.append("")
    if shipped:
        for finding in shipped:
            if finding.get("status") == "unconfirmed":
                lines.append("- %s [%s] (unconfirmed: %s)"
                             % (finding["statement"], finding["citation"],
                                finding.get("reason", "")))
            else:
                lines.append("- %s [%s]" % (finding["statement"],
                                             finding["citation"]))
            lines.append("  Excerpt: %s" % finding["excerpt"])
    else:
        lines.append("No supported findings.")
    lines.append("")
    if downgraded:
        lines.append("## Downgraded claims (verifier: unconfirmed)")
        lines.append("")
        for item in downgraded:
            lines.append("- %s — %s" % (item["statement"],
                                         item.get("reason", "")))
        lines.append("")
    if dropped:
        lines.append("## Dropped claims (verifier)")
        lines.append("")
        for item in dropped:
            lines.append("- %s — %s" % (item["claim"], item["reason"]))
        lines.append("")
    lines.append("## Evidence table")
    lines.append("")
    lines.append("| source | ref | status | events | link |")
    lines.append("| --- | --- | --- | --- | --- |")
    for row in brief_json["evidence_table"]:
        lines.append("| %s | %s | %s | %d | %s |"
                     % (row["source_id"], row["ref"], row["status"],
                        row["events"], row["url"] or ""))
    lines.append("")
    lines.append("## Conflicts and uncertainties")
    lines.append("")
    for item in brief_json["conflicts_and_uncertainties"]:
        lines.append("- %s" % item)
    if quarantined:
        lines.append("")
        lines.append("Quarantined inputs (logged in the trace, excluded "
                     "from extraction):")
        for item in quarantined:
            lines.append("- %s: %s" % (item["source_id"], item["reason"]))
    lines.append("")
    lines.append("## Not fetched")
    lines.append("")
    if not_fetched:
        for item in not_fetched:
            lines.append("- %s: %s" % (item["source_id"], item["reason"]))
    else:
        lines.append("All requested sources were fetched.")
    lines.append("")
    lines.append("## Method note")
    lines.append("")
    lines.append("- Model: %s" % model)
    lines.append("- Tool calls: %d" % calls_used)
    lines.append("- Budget: %s" % budget_summary)
    lines.append("- Sub-questions: %s" % "; ".join(plan["sub_questions"]))
    if exit_reason:
        lines.append("- Exit reason: %s" % exit_reason)
    lines.append("")
    return "\n".join(lines), brief_json
