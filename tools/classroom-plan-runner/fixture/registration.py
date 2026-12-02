from .contracts import Status
from .promotion import promote_oldest


def register(store, activity, account):
    with store.write() as db:
        record = db.execute("SELECT capacity FROM activity WHERE id=?", (activity,)).fetchone()
        if record is None:
            raise LookupError("ACTIVITY_NOT_FOUND")
        prior = db.execute(
            "SELECT status FROM enrollment WHERE activity_id=? AND account_id=?",
            (activity, account),
        ).fetchone()
        if prior and prior[0] != Status.CANCELLED:
            return Status(prior[0])
        confirmed = db.execute(
            "SELECT COUNT(*) FROM enrollment WHERE activity_id=? AND status=?",
            (activity, Status.CONFIRMED),
        ).fetchone()[0]
        status = Status.CONFIRMED if confirmed < record[0] else Status.WAITLISTED
        seq = db.execute(
            "SELECT COALESCE(MAX(seq), 0) + 1 FROM enrollment WHERE activity_id=?",
            (activity,),
        ).fetchone()[0]
        db.execute(
            """INSERT INTO enrollment VALUES (?, ?, ?, ?)
            ON CONFLICT(activity_id, account_id) DO UPDATE
               SET seq=excluded.seq, status=excluded.status""",
            (activity, account, seq, status),
        )
        return status


def cancel(store, activity, account):
    with store.write() as db:
        row = db.execute(
            "SELECT status FROM enrollment WHERE activity_id=? AND account_id=?",
            (activity, account),
        ).fetchone()
        if row is None:
            raise LookupError("ENROLLMENT_NOT_FOUND")
        db.execute(
            "UPDATE enrollment SET status=? WHERE activity_id=? AND account_id=?",
            (Status.CANCELLED, activity, account),
        )
        if row[0] == Status.CONFIRMED:
            promote_oldest(db, activity)
        return Status.CANCELLED
