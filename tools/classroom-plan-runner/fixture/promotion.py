from .contracts import Status


def promote_oldest(db, activity):
    first = db.execute(
        "SELECT account_id FROM enrollment WHERE activity_id=? AND status=? ORDER BY seq LIMIT 1",
        (activity, Status.WAITLISTED),
    ).fetchone()
    if first is not None:
        db.execute(
            "UPDATE enrollment SET status=? WHERE activity_id=? AND account_id=?",
            (Status.CONFIRMED, activity, first[0]),
        )
    return first[0] if first is not None else None
