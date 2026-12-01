"""Late same-bead records and per-card blind-validation holds."""
from uuid import uuid4


LATE_SUMMARY = ("id, dataset_id, record_id, same_as, source_id, chroma, "
                "red_green_ratio, blue_green_ratio, note, created_at")
HOLD_SUMMARY = ("id, dataset_id, run_id, exemplar_id, status, reason, trigger_record_id, "
                "tolerance_line, original_sha256, expected_samples, independent_samples, "
                "max_swatch_distance, link_sequence, suspended_at, resumed_at")


def insert_late(conn, dataset_id, record_id, same_as, source_id, values, note, actor_id):
    return conn.execute(
        f"""INSERT INTO late_records(dataset_id,record_id,same_as,source_id,chroma,
        red_green_ratio,blue_green_ratio,note,created_by)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(dataset_id,record_id) DO NOTHING
        RETURNING {LATE_SUMMARY}""",
        (dataset_id, record_id, same_as, source_id, values["chroma"],
         values["red_green_ratio"], values["blue_green_ratio"], note, actor_id),
    ).fetchone()


def late(conn, dataset_id, record_id):
    return conn.execute(
        f"SELECT {LATE_SUMMARY} FROM late_records WHERE dataset_id=%s AND record_id=%s",
        (dataset_id, record_id),
    ).fetchone()


def late_records(conn, dataset_id, only_repeats=False):
    where = "AND same_as IS NOT NULL" if only_repeats else ""
    return conn.execute(
        f"SELECT {LATE_SUMMARY} FROM late_records WHERE dataset_id=%s {where} ORDER BY id",
        (dataset_id,),
    ).fetchall()


def late_sequence(conn, dataset_id):
    """Highest late-record id: the ledger cursor used to detect stale checks."""
    return conn.execute(
        "SELECT COALESCE(max(id), 0) AS sequence FROM late_records WHERE dataset_id=%s",
        (dataset_id,),
    ).fetchone()["sequence"]


def holds(conn, dataset_id, status=None):
    if status is None:
        return conn.execute(
            f"SELECT {HOLD_SUMMARY} FROM blind_holds WHERE dataset_id=%s ORDER BY exemplar_id",
            (dataset_id,),
        ).fetchall()
    return conn.execute(
        f"SELECT {HOLD_SUMMARY} FROM blind_holds WHERE dataset_id=%s AND status=%s "
        "ORDER BY exemplar_id", (dataset_id, status),
    ).fetchall()


def hold(conn, run_id, exemplar_id, lock=False):
    clause = "FOR UPDATE" if lock else ""
    return conn.execute(
        f"SELECT {HOLD_SUMMARY} FROM blind_holds WHERE run_id=%s AND exemplar_id=%s {clause}",
        (run_id, exemplar_id),
    ).fetchone()


def run_holds(conn, run_id, lock=False):
    clause = "FOR UPDATE" if lock else ""
    return conn.execute(
        f"SELECT {HOLD_SUMMARY} FROM blind_holds WHERE run_id=%s ORDER BY exemplar_id {clause}",
        (run_id,),
    ).fetchall()


def suspend(conn, dataset_id, run_id, exemplar_id, reason, trigger_record_id, tolerance,
            original_sha256, expected_samples, link_sequence):
    """Open or re-open a per-card hold; an already suspended card is refreshed."""
    existing = hold(conn, run_id, exemplar_id, lock=True)
    if existing is not None:
        if existing["status"] == "suspended" and existing["trigger_record_id"] == trigger_record_id:
            return existing
        conn.execute(
            """UPDATE blind_holds SET status='suspended', reason=%s, trigger_record_id=%s,
            tolerance_line=%s, original_sha256=%s, expected_samples=%s, link_sequence=%s,
            independent_samples=NULL, max_swatch_distance=NULL, resumed_at=NULL,
            resumed_by=NULL, suspended_at=now() WHERE run_id=%s AND exemplar_id=%s""",
            (reason, trigger_record_id, tolerance, original_sha256, expected_samples,
             link_sequence, run_id, exemplar_id),
        )
        return hold(conn, run_id, exemplar_id)
    conn.execute(
        """INSERT INTO blind_holds(id,dataset_id,run_id,exemplar_id,status,reason,
        trigger_record_id,tolerance_line,original_sha256,expected_samples,link_sequence)
        VALUES (%s,%s,%s,%s,'suspended',%s,%s,%s,%s,%s,%s)""",
        (uuid4(), dataset_id, run_id, exemplar_id, reason, trigger_record_id,
         tolerance, original_sha256, expected_samples, link_sequence),
    )
    return hold(conn, run_id, exemplar_id)


def resume(conn, run_id, exemplar_id, actor_id, independent_samples, max_distance, link_sequence):
    conn.execute(
        """UPDATE blind_holds SET status='resumed', independent_samples=%s,
        max_swatch_distance=%s, link_sequence=%s, resumed_at=now(), resumed_by=%s
        WHERE run_id=%s AND exemplar_id=%s AND status='suspended'""",
        (independent_samples, max_distance, link_sequence, actor_id, run_id, exemplar_id),
    )
    return hold(conn, run_id, exemplar_id)
