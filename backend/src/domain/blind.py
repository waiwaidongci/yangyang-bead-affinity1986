"""Blind verification of a signed color card against later same-bead readings.

Late re-test readings arrive after a report was signed and approved.  Such a
record is booked under a new id (「复测会换号」) and linked to the record it
repeats.  The affected color card's blind validation is then suspended
(「停用盲验」).  To resume acceptance the original rule must be met again:

* the *original* exemplars and distance ruler are used, never a refit
  (「复核沿用原代表珠和量尺」);
* a retained sample that resolves to the same physical bead as a fitted record
  is dropped - it is not independent blind evidence
  (「剔除与拟合珠同源的留样」);
* several readings of one physical bead count as one, scored by its maximum
  error (「同珠多次读数按最大误差算一颗」);
* only independent retained samples may make up the original card count
  (「独立留样补足原数量」);
* the card resumes only when the original count is met on independent samples
  *and* every collapsed reading passes the original error line
  (「过原误差线才恢复验收」).

Pure functions only; persistence lives in ``services.blind``.
"""
from src.domain.algorithm import score_against_fit
from src.domain.samebead import link_index, resolve_source


STATUS_OK = "ok"
STATUS_SHORT = "short"
STATUS_OVER_LINE = "over_line"


def collapse_by_source(rows, index):
    """Collapse repeat readings of one physical bead into a single entry.

    ``rows``: dicts with ``id`` and ``swatch_distance`` (plus optional
    ``review``).  ``index``: ``record_id -> same_as``.  The survivor keeps the
    maximum ``swatch_distance`` across all readings and the earliest id, so a
    retried supplementary sample is not counted twice.
    """
    grouped = {}
    order = []
    for row in rows:
        source = resolve_source(index, row["id"])
        if source not in grouped:
            grouped[source] = {"id": row["id"],
                               "swatch_distance": float(row["swatch_distance"]),
                               "review": bool(row.get("review"))}
            order.append(source)
        else:
            kept = grouped[source]
            kept["id"] = min(kept["id"], row["id"])
            kept["swatch_distance"] = max(kept["swatch_distance"],
                                          float(row["swatch_distance"]))
            kept["review"] = kept["review"] or bool(row.get("review"))
    return [grouped[source] for source in order]


def verify_card(fit, records, heldout_ids, exemplar_id, late_rows, links):
    """Re-check one color card using the original exemplars and ruler.

    ``fit``: the signed run's ``fit`` context.  ``records``: the signed run's
    per-bead records.  ``heldout_ids``: the retained (blind) record ids of the
    signed run.  ``exemplar_id``: the card's original representative bead.
    ``late_rows``: late records scored against ``fit`` (``id``, ``exemplar_id``,
    ``swatch_distance``).  ``links``: booked same-bead links.
    """
    index = link_index(links)
    heldout = set(heldout_ids)
    fitted_sources = {resolve_source(index, record["id"])
                      for record in records if record["id"] not in heldout}
    card_heldout = [record for record in records
                    if record["id"] in heldout and record["exemplar_id"] == exemplar_id]
    expected = len(card_heldout)
    card_sources = {resolve_source(index, record["id"]) for record in card_heldout}

    # Retained-sample pool: the original blind readings plus late readings of
    # the same card (by exemplar, or by a share source with a retained sample).
    pool = [{"id": record["id"], "swatch_distance": float(record["swatch_distance"]),
             "review": bool(record.get("review"))} for record in card_heldout]
    for row in late_rows:
        source = resolve_source(index, row["id"])
        if row["exemplar_id"] == exemplar_id or source in card_sources:
            pool.append({"id": row["id"], "swatch_distance": float(row["swatch_distance"]),
                         "review": bool(row.get("review"))})

    independent = []
    fit_overlap = []
    for row in collapse_by_source(pool, index):
        source = resolve_source(index, row["id"])
        if source in fitted_sources:
            # Same physical bead as fitted evidence: not independent blind proof.
            fit_overlap.append(source)
            continue
        independent.append(row)

    independent.sort(key=lambda row: row["id"])
    tolerance = float(fit["tolerance"])
    errors = [row["swatch_distance"] for row in independent]
    over_line = sorted(row["id"] for row in independent
                       if row["swatch_distance"] > tolerance)
    if len(independent) < expected:
        status = STATUS_SHORT
    elif over_line:
        status = STATUS_OVER_LINE
    else:
        status = STATUS_OK
    return {
        "status": status,
        "resumed": status == STATUS_OK,
        "card_exemplar_id": exemplar_id,
        "tolerance_line": round(tolerance, 6),
        "expected_samples": expected,
        "independent_samples": len(independent),
        "max_swatch_distance": round(max(errors), 6) if errors else None,
        "accepted_readings": [
            {"id": row["id"], "swatch_distance": round(row["swatch_distance"], 6)}
            for row in independent
        ],
        "fit_source_bead_ids": sorted(set(fit_overlap)),
        "over_line_bead_ids": over_line,
    }


def score_late(fit, rows):
    """Score late observations against the original fit (exemplar + ruler)."""
    return score_against_fit(fit, rows)
