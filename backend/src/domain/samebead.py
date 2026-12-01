"""Late same-bead re-measurements and their immutable original identity.

A retained-sample bead that is measured again later is recorded under a new
observation id (「复测会换号」).  Booking that late record links it to the
record it repeats, and the link is the only place the workflow learns the two
ids describe one physical bead.

Original ids never change: signed reports keep reading back the original
records, while blind verification groups readings by their resolved source.
"""

MIN_NOTE = 4
MAX_NOTE = 300


def index_observations(rows):
    """Map record id -> observation for raw and late records alike."""
    return {row["id"]: dict(row) for row in rows}


def link_index(links):
    """Return ``record_id -> same_as`` and reject conflicting duplicate links."""
    index = {}
    for link in links:
        record_id = link["record_id"]
        target = link["same_as"]
        if record_id in index and index[record_id] != target:
            raise ValueError(f"Record {record_id} already repeats another bead.")
        index[record_id] = target
    return index


def resolve_source(index, record_id):
    """Follow same-bead links to the earliest recorded id for one physical bead."""
    seen = []
    current = record_id
    while current in index:
        if current in seen:
            raise ValueError("Same-bead links form a cycle; a bead cannot repeat itself.")
        seen.append(current)
        current = index[current]
    return current


def source_ids(links):
    """Set of record ids that repeat an earlier record (targets may be transitively)."""
    index = link_index(links)
    return {resolve_source(index, link["record_id"]) for link in links}


def plan_late(observations, links, row):
    """Validate one late row (repeat or independent) against the ledger.

    ``observations`` maps record id -> observation including this row already.
    ``links`` is the booked same-bead link list.  Independent replenishment
    samples carry no ``same_as`` and are their own source.  Returns a normalized
    plan; a repeat of an already-booked pair raises so batch retries are not
    double counted (they are skipped before calling this).
    """
    record_id = row["id"]
    if record_id not in observations:
        raise ValueError(f"Unknown late record id: {record_id}.")
    note = (row.get("note") or "").strip()
    same_as = row.get("same_as")
    if same_as is None:
        if len(note) > MAX_NOTE:
            raise ValueError(f"Note must not exceed {MAX_NOTE} characters.")
        return {"record_id": record_id, "same_as": None, "source": record_id, "note": note}

    if same_as == record_id:
        raise ValueError("A late re-test must repeat a different recorded bead.")
    if same_as not in observations:
        raise ValueError(f"Unknown repeated record id: {same_as}.")
    if not (MIN_NOTE <= len(note) <= MAX_NOTE):
        raise ValueError(f"Same-bead note must be {MIN_NOTE} to {MAX_NOTE} characters.")

    index = link_index(links)
    if record_id in index:
        if index[record_id] == same_as:
            raise ValueError(f"Record {record_id} already repeats {same_as}.")
        raise ValueError(f"Record {record_id} already repeats {index[record_id]}.")
    source = resolve_source(index, same_as)
    if source == record_id:
        raise ValueError("Those records already share one physical bead.")
    return {"record_id": record_id, "same_as": same_as, "source": source, "note": note}
