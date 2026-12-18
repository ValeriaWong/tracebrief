"""Selective-prediction statistics for verbalised confidence (M6).

Pure functions, no model calls: given (confidence, supported) pairs,
compute AUC, expected calibration error (ECE), binned support rates,
the risk-coverage curve, and a threshold chosen on a calibration set
for a target selective risk. The M6 exploration
(docs/exploration-m6.md) uses these to test whether the verbalised
confidence collected on direct-answer sentences (M3) predicts
citation support well enough to threshold on. Nothing in the shipped
pipeline thresholds on confidence yet; this module is the measuring
instrument, kept dependency-free and unit-testable.
"""


def _pairs(rows):
    """Normalise rows to (confidence, supported_bool), dropping rows
    whose confidence is missing or outside [0, 1]. A missing
    confidence is never invented (same rule as the synthesizer)."""
    out = []
    for row in rows:
        conf = row.get("confidence")
        try:
            conf = float(conf)
        except (TypeError, ValueError):
            continue
        if not 0.0 <= conf <= 1.0:
            continue
        out.append((conf, bool(row.get("supported"))))
    return out


def auc(rows):
    """Mann-Whitney AUC: P(confidence of a supported claim exceeds
    that of an unsupported one), ties counting half. None when either
    class is empty (AUC is undefined, not 0.5)."""
    pairs = _pairs(rows)
    pos = [c for c, s in pairs if s]
    neg = [c for c, s in pairs if not s]
    if not pos or not neg:
        return None
    wins = 0.0
    for p in pos:
        for n in neg:
            if p > n:
                wins += 1.0
            elif p == n:
                wins += 0.5
    return wins / (len(pos) * len(neg))


def binned_support(rows, edges=(0.0, 0.5, 0.7, 0.85, 0.95, 1.000001)):
    """Support rate per confidence bin. The last edge is nudged past
    1.0 so confidence exactly 1.0 lands in the top bin."""
    pairs = _pairs(rows)
    bins = []
    for lo, hi in zip(edges, edges[1:]):
        inside = [(c, s) for c, s in pairs if lo <= c < hi]
        bins.append({
            "lo": lo,
            "hi": min(hi, 1.0),
            "n": len(inside),
            "mean_confidence": (sum(c for c, _ in inside) / len(inside)
                                if inside else None),
            "support_rate": (sum(1 for _, s in inside if s)
                             / len(inside) if inside else None),
        })
    return bins


def ece(rows, edges=(0.0, 0.5, 0.7, 0.85, 0.95, 1.000001)):
    """Expected calibration error: bin-size-weighted mean of
    |mean confidence - support rate|. None on empty input."""
    pairs = _pairs(rows)
    if not pairs:
        return None
    total = 0.0
    for b in binned_support(rows, edges):
        if b["n"]:
            total += (b["n"] / len(pairs)
                      * abs(b["mean_confidence"] - b["support_rate"]))
    return total


def evaluate_threshold(rows, threshold):
    """Answer claims with confidence >= threshold, abstain below.
    Selective risk = unsupported share among answered; coverage =
    answered share of all scored claims. Risk is None when nothing
    is answered (abstaining on everything is not zero risk, it is
    no answer)."""
    pairs = _pairs(rows)
    answered = [(c, s) for c, s in pairs if c >= threshold]
    return {
        "threshold": threshold,
        "n": len(pairs),
        "answered": len(answered),
        "coverage": (len(answered) / len(pairs)) if pairs else None,
        "selective_risk": (
            sum(1 for _, s in answered if not s) / len(answered)
            if answered else None),
    }


def risk_coverage_curve(rows):
    """(threshold, coverage, selective_risk) at every distinct
    confidence value, plus the answer-everything point at 0.0."""
    pairs = _pairs(rows)
    thresholds = sorted({0.0} | {c for c, _ in pairs})
    return [evaluate_threshold(rows, t) for t in thresholds]


def choose_threshold(rows, target_risk=0.05):
    """Pick the threshold maximising coverage subject to calibration
    selective risk <= target_risk. Returns the evaluate_threshold
    dict for the chosen point, or None when no threshold that
    answers anything meets the target (the honest answer then is
    abstain-all, which is not a usable threshold). Ties in coverage
    break toward the higher threshold (same coverage, stricter)."""
    best = None
    for point in risk_coverage_curve(rows):
        if not point["answered"]:
            continue
        if point["selective_risk"] is None:
            continue
        if point["selective_risk"] > target_risk:
            continue
        if (best is None
                or point["coverage"] > best["coverage"]
                or (point["coverage"] == best["coverage"]
                    and point["threshold"] > best["threshold"])):
            best = point
    return best
