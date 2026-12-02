from .contracts import EnrollmentView, Status


def get_status(store, activity, account):
    with store.connect() as db:
        row = db.execute(
            """SELECT e.status, CASE WHEN e.status=? THEN 1 + (
                SELECT COUNT(*) FROM enrollment w
                WHERE w.activity_id=e.activity_id AND w.status=? AND w.seq<e.seq
            ) END FROM enrollment e WHERE e.activity_id=? AND e.account_id=?""",
            (Status.WAITLISTED, Status.WAITLISTED, activity, account),
        ).fetchone()
    if row is None:
        raise LookupError("ENROLLMENT_NOT_FOUND")
    return EnrollmentView(Status(row[0]), row[1])
