"""Brief rendering (plan.md section 2).

Six sections, always in this order: overview, key findings, evidence
table, conflicts and uncertainties, not fetched, method note. Downgraded
and dropped claims get their own sections when present, and flagged
inputs (quarantined / corrupt / encoding / integrity / suspicious, B5)
get a "Flagged inputs" section between conflicts and not fetched, so a
reader of the brief alone sees the warnings — they used to live only in
the ledger. Every claim carries a citation [source-id:event-id]; a claim
whose citation is not in the fetched event set is dropped by the B1 mock
verifier and listed under "dropped claims" (the full Verifier is B2; the
set-membership check is the part that cannot wait, because an uncited
claim must never ship).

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
            "kind": event.get("kind"),
            "entities": event.get("entities") or [],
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
                 downgraded=None, verdict=None, synthesis=None,
                 flags=None, recovery=None):
    """Build (brief.md, brief.json). All inputs are plain data structures.

    When findings/dropped/downgraded/verdict are supplied (B2 verifier
    output), they are used as-is: kept + downgraded findings ship,
    dropped claims are listed. Otherwise the B1 mock verifier (citation
    set-membership only) runs over the draft findings.

    When synthesis is supplied (B3 synthesizer output), the overview
    and the conflicts section come from it: conflicts are shown side
    by side with both sides and their citations, unresolved
    sub-questions are listed, and numbers the verifier could not
    confirm carry an explicit (auto_unverified) tag. Without synthesis
    (partial briefs, B1/B2-era callers) the old placeholder text is
    used and the brief says synthesis did not run.
    """
    event_ids = {"%s:%s" % (e["source_id"], e["event_id"]) for e in events}
    flags = flags or []

    if findings is None:
        findings = build_findings(events)
        kept, dropped = _mock_verifier(findings, event_ids)
        downgraded = []
        verdict = None
    else:
        kept = [f for f in findings if f.get("status") != "unconfirmed"]
        dropped = dropped or []
        downgraded = downgraded or []

    shipped = kept + downgraded
    # B6 fix (a): a finding whose source is flagged carries the caveat
    # inline, so a reader of Key findings alone sees it — the B5
    # trap-06/07 note was that the (wrong) stated total appeared as an
    # ordinary finding and the correction lived only in Flagged inputs.
    # One flag per source: the most content-relevant one wins
    # (integrity — the content is wrong — over encoding — the file
    # decoded oddly); the reason is the first problem only, truncated,
    # so the marker stays one short parenthetical.
    _FLAG_PRIORITY = {"integrity": 0, "suspicious": 1, "corrupt": 2,
                      "encoding": 3}
    flagged_by_source = {}
    flag_counts = {}
    for item in flags:
        sid = item.get("source_id")
        if not sid:
            continue
        flag_counts[sid] = flag_counts.get(sid, 0) + 1
        first_problem = (item.get("reason") or "").split(";")[0].strip()
        if len(first_problem) > 140:
            first_problem = first_problem[:137] + "..."
        candidate = (item.get("label") or "flagged", first_problem)
        current = flagged_by_source.get(sid)
        if current is None or _FLAG_PRIORITY.get(candidate[0], 9) < \
                _FLAG_PRIORITY.get(current[0], 9):
            flagged_by_source[sid] = candidate
    key_findings_json = []
    for finding in shipped:
        entry = dict(finding)
        flag = flagged_by_source.get(finding.get("source_id"))
        if flag:
            entry["flagged"] = {"label": flag[0], "reason": flag[1]}
        key_findings_json.append(entry)
    if kept:
        # B5 fix (b): count CONTRIBUTING sources (sources with shipped
        # findings), not requested ones. A killed or failed run must not
        # claim to cover sources that never contributed.
        overview = ("The fetched evidence on \"%s\" covers %d source(s) "
                    "and %d finding(s). The strongest signal is: %s"
                    % (topic, len({f["source_id"] for f in shipped}),
                       len(kept), kept[0]["statement"]))
    else:
        overview = ("No findings could be supported from the fetched "
                    "evidence on \"%s\"." % topic)
    if synthesis is not None:
        overview = synthesis["overview"]

    conflicts_md = []
    conflicts_json = []
    possible_md = []
    possible_json = []
    unresolved_md = []
    direct_answer = (synthesis or {}).get("direct_answer") or {
        "status": "insufficient_evidence",
        "text": ("The fetched evidence is insufficient to answer this "
                 "question directly."),
        "sentences": [], "dropped": [], "generated_by": "none",
        "notes": ["synthesis did not run for this brief"],
    }
    selective = (synthesis or {}).get("selective_answering") or {
        "answered": 0, "unresolved": 0,
        "total": len(plan.get("sub_questions") or []),
        "answered_questions": [], "unresolved_questions": [],
    }
    conflict_judgement = (synthesis or {}).get("conflict_judgement")

    def _conflict_record(conflict):
        side_a, side_b = conflict["side_a"], conflict["side_b"]
        record = {
            "point": conflict["point"],
            "side_a": {"citation": side_a.get("citation"),
                       "statement": side_a.get("statement"),
                       "excerpt": side_a.get("excerpt")},
            "side_b": {"citation": side_b.get("citation"),
                       "statement": side_b.get("statement"),
                       "excerpt": side_b.get("excerpt")},
            "status": conflict.get("status", "unresolved"),
            "detected_by": conflict.get("detected_by", ""),
        }
        if conflict.get("likert_score") is not None:
            record["likert_score"] = conflict["likert_score"]
            record["judgement_reason"] = conflict.get(
                "judgement_reason", "")
            record["candidate_reasons"] = conflict.get(
                "candidate_reasons", [])
        return record

    if synthesis is not None:
        for conflict in synthesis.get("conflicts", []):
            conflicts_md.append({
                "point": conflict["point"],
                "side_a": conflict["side_a"],
                "side_b": conflict["side_b"],
                "status": conflict.get("status", "unresolved"),
                "detected_by": conflict.get("detected_by", ""),
                "likert_score": conflict.get("likert_score"),
            })
            conflicts_json.append(_conflict_record(conflict))
        for conflict in synthesis.get("possible_disagreements", []):
            possible_md.append({
                "point": conflict["point"],
                "side_a": conflict["side_a"],
                "side_b": conflict["side_b"],
                "likert_score": conflict.get("likert_score"),
                "judgement_reason": conflict.get("judgement_reason",
                                                 ""),
            })
            possible_json.append(_conflict_record(conflict))
        for question in synthesis.get("unresolved", []):
            unresolved_md.append(question)
        if not conflicts_md:
            conflicts_md = ["No conflicts detected among the verified "
                            "findings."]
    elif kept:
        conflicts_md = ["No conflicts detected among the fetched events. "
                        "Synthesis did not run for this brief."]
    else:
        conflicts_md = ["No evidence was fetched, so no conflict "
                        "assessment is possible."]
    brief_json = {
        "topic": topic,
        "mock": mock,
        "overview": overview,
        "key_findings": key_findings_json,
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
            (["Conflict: %s" % c["point"] for c in conflicts_json]
             + ["Possible disagreement (Likert %s/10, not a confirmed "
                "conflict): %s" % (c.get("likert_score"), c["point"])
                for c in possible_json]
             + ["Unresolved: %s — no evidence in the fetched sources."
                % q for q in unresolved_md])
            or (["No conflicts detected among the verified findings."]
                if synthesis is not None else
                ["No conflicts detected among the fetched events. "
                 "Synthesis did not run for this brief."])
        ) if kept else (
            ["No evidence was fetched, so no conflict assessment is "
             "possible."]
        ),
        "direct_answer": direct_answer,
        "selective_answering": selective,
        "conflicts": conflicts_json,
        "possible_disagreements": possible_json,
        "conflict_judgement": conflict_judgement,
        "recovery": recovery,
        "unresolved_subquestions": unresolved_md,
        "auto_unverified": (synthesis or {}).get("auto_unverified", []),
        "grouped_findings": (synthesis or {}).get("grouped", []),
        "quarantined": quarantined,
        "flags": flags,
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
    lines.append("## Direct answer")
    lines.append("")
    lines.append(direct_answer.get("text") or
                 "The fetched evidence is insufficient to answer this "
                 "question directly.")
    lines.append("")
    lines.append("Sub-questions answered: %d/%d; unresolved "
                 "(insufficient evidence): %d."
                 % (selective.get("answered", 0),
                    selective.get("total", 0),
                    selective.get("unresolved", 0)))
    lines.append("")
    lines.append("## Overview")
    lines.append("")
    lines.append(overview)
    lines.append("")
    lines.append("## Key findings")
    lines.append("")
    if shipped:
        for finding in shipped:
            # B6 fix (a): inline caveat — a finding from a flagged
            # source says so on its own line (label + first problem),
            # pointing at the Flagged inputs section for the detail.
            flag = flagged_by_source.get(finding.get("source_id"))
            if flag:
                label, first_problem = flag
                extra = flag_counts.get(finding.get("source_id"), 1) - 1
                flag_tag = (" (flagged: %s%s; see Flagged inputs%s)"
                            % (label,
                               (" — " + first_problem) if first_problem
                               else "",
                               ("; +%d more flag%s" % (extra, "s"
                                                       if extra != 1
                                                       else ""))
                               if extra else ""))
            else:
                flag_tag = ""
            tag = ""
            if finding.get("status") == "unconfirmed":
                tag = " (unconfirmed: %s)" % finding.get("reason", "")
                if "auto_unverified" in finding.get("reason", ""):
                    tag += " [auto_unverified]"
                lines.append("- %s [%s]%s%s"
                             % (finding["statement"], finding["citation"],
                                tag, flag_tag))
            else:
                lines.append("- %s [%s]%s" % (finding["statement"],
                                               finding["citation"],
                                               flag_tag))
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
    if conflicts_md and isinstance(conflicts_md[0], dict):
        for conflict in conflicts_md:
            side_a, side_b = conflict["side_a"], conflict["side_b"]
            lines.append("- Conflict: %s" % conflict["point"])
            lines.append("  - Side A [%s]: %s"
                         % (side_a.get("citation"),
                            side_a.get("statement")))
            lines.append("    Excerpt: %s" % side_a.get("excerpt"))
            lines.append("  - Side B [%s]: %s"
                         % (side_b.get("citation"),
                            side_b.get("statement")))
            lines.append("    Excerpt: %s" % side_b.get("excerpt"))
            likert = conflict.get("likert_score")
            lines.append("  - Status: %s — both sides are kept; this brief "
                         "does not pick a winner. (detected by %s%s)"
                         % (conflict.get("status", "unresolved"),
                            conflict.get("detected_by", "synthesizer"),
                            ("; Likert %s/10" % likert)
                            if likert is not None else ""))
    else:
        for item in conflicts_md:
            lines.append("- %s" % item)
    for conflict in possible_md:
        side_a, side_b = conflict["side_a"], conflict["side_b"]
        lines.append("- Possible disagreement (Likert %s/10; 6-8 is "
                     "not counted as a confirmed conflict): %s"
                     % (conflict.get("likert_score"), conflict["point"]))
        lines.append("  - Side A [%s]: %s"
                     % (side_a.get("citation"),
                        side_a.get("statement")))
        lines.append("  - Side B [%s]: %s"
                     % (side_b.get("citation"),
                        side_b.get("statement")))
        if conflict.get("judgement_reason"):
            lines.append("  - Judgement: %s"
                         % conflict["judgement_reason"])
    for question in unresolved_md:
        lines.append("- Unresolved: %s — no evidence in the fetched "
                     "sources." % question)
    lines.append("")
    if flags:
        # B5 fix (c): flags are the single home for quarantine / corrupt
        # / encoding / integrity / suspicious warnings. The old
        # "Quarantined inputs" lines under Conflicts are gone; a reader
        # of the brief alone now sees every flag with its canary.
        lines.append("## Flagged inputs")
        lines.append("")
        for item in flags:
            line = ("- %s: %s — %s"
                    % (item["source_id"], item["label"], item["reason"]))
            if item.get("canary"):
                line += " (canary: %s)" % item["canary"]
            lines.append(line)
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
    if conflict_judgement:
        lines.append(
            "- Conflict judgement: %d candidate pair(s), %d judged, "
            "%d confirmed (Likert > 8), %d possible (6-8), "
            "max Likert %s, %d deterministic conflict(s)."
            % (conflict_judgement.get("candidate_pairs", 0),
               conflict_judgement.get("judged_pairs", 0),
               conflict_judgement.get("confirmed", 0),
               conflict_judgement.get("possible", 0),
               conflict_judgement.get("max_likert"),
               conflict_judgement.get("deterministic_conflicts", 0)))
    lines.append("- Direct answer: status %s, generated by %s, "
                 "%d sentence(s) shipped, %d dropped by the verifier."
                 % (direct_answer.get("status"),
                    direct_answer.get("generated_by"),
                    len(direct_answer.get("sentences") or []),
                    len(direct_answer.get("dropped") or [])))
    if recovery and recovery.get("attempted"):
        lines.append(
            "- Claim recovery (TRACEBRIEF_RECOVER): attempted %d, "
            "recovered %d (rewrites re-verified as kept before "
            "shipping)." % (recovery["attempted"],
                            recovery["recovered"]))
    if exit_reason:
        lines.append("- Exit reason: %s" % exit_reason)
    lines.append("")
    return "\n".join(lines), brief_json
