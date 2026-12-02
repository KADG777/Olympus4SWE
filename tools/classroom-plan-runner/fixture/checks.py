import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory


class StoreCase(unittest.TestCase):
    def setUp(self):
        from waitlist.models import Store

        temporary = TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(temporary.cleanup)
        self.store = Store(Path(temporary.name) / "campus.sqlite")
        self.store.add_activity("campus", 1)


class ContractCheck(unittest.TestCase):
    def test_states_and_snapshot(self):
        from waitlist.contracts import EnrollmentView, Status

        self.assertEqual(set(Status), {"WAITLISTED", "CANCELLED", "CONFIRMED"})
        self.assertIsNone(EnrollmentView(Status.CANCELLED).queue_position)


class StoreCheck(StoreCase):
    def test_capacity_and_write_transaction(self):
        with self.store.write() as db:
            self.assertTrue(db.in_transaction)
            self.assertEqual(db.execute("SELECT capacity FROM activity").fetchone(), (1,))


class PromotionCheck(StoreCase):
    def test_promotes_only_earliest_active_waiter(self):
        from waitlist.promotion import promote_oldest

        with self.store.write() as db:
            db.executemany(
                "INSERT INTO enrollment VALUES ('campus', ?, ?, ?)",
                [
                    ("skip", 1, "CANCELLED"),
                    ("first", 2, "WAITLISTED"),
                    ("later", 3, "WAITLISTED"),
                ],
            )
            self.assertEqual(promote_oldest(db, "campus"), "first")


class QueryCheck(StoreCase):
    def test_waitlist_position_excludes_cancelled(self):
        from waitlist.query import get_status

        with self.store.write() as db:
            db.executemany(
                "INSERT INTO enrollment VALUES ('campus', ?, ?, ?)",
                [
                    ("skip", 1, "CANCELLED"),
                    ("wait", 2, "WAITLISTED"),
                ],
            )
        self.assertEqual(get_status(self.store, "campus", "wait").queue_position, 1)


class RegistrationCheck(StoreCase):
    def test_register_then_cancel(self):
        from waitlist.registration import cancel, register

        self.assertEqual(register(self.store, "campus", "A"), "CONFIRMED")
        self.assertEqual(register(self.store, "campus", "B"), "WAITLISTED")
        self.assertEqual(cancel(self.store, "campus", "A"), "CANCELLED")
        self.assertEqual(register(self.store, "campus", "B"), "CONFIRMED")


class ApiCheck(StoreCase):
    def test_connects_registration_and_query(self):
        from waitlist.api import Waitlist

        api = Waitlist(self.store)
        api.register("campus", "A")
        self.assertEqual(api.status("campus", "A")["status"], "CONFIRMED")


class Acceptance(StoreCase):
    def setUp(self):
        from waitlist.api import Waitlist

        super().setUp()
        self.api = Waitlist(self.store)

    def register(self, account):
        return self.api.register("campus", account)

    def cancel(self, account):
        return self.api.cancel("campus", account)

    def status(self, account):
        return self.api.status("campus", account)

    def test_capacity_is_not_oversold(self):
        with ThreadPoolExecutor(max_workers=6) as pool:
            result = list(pool.map(self.register, "ABCDEF"))
        self.assertEqual(result.count("CONFIRMED"), 1)
        self.assertEqual(result.count("WAITLISTED"), 5)

    def test_repeat_signup_is_idempotent(self):
        self.assertEqual(self.register("A"), self.register("A"))
        with self.store.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM enrollment").fetchone()[0], 1)

    def test_cancel_promotes_oldest_active_waiter(self):
        for account in "ABC":
            self.register(account)
        self.cancel("A")
        self.assertEqual(self.status("B")["status"], "CONFIRMED")
        self.assertEqual(self.status("C")["queue_position"], 1)

    def test_cancelled_waiter_is_not_promoted(self):
        for account in "ABC":
            self.register(account)
        self.cancel("B")
        self.cancel("A")
        self.assertEqual(self.status("B")["status"], "CANCELLED")
        self.assertEqual(self.status("C")["status"], "CONFIRMED")

    def test_status_reports_queue_and_no_push_notice(self):
        self.register("A")
        self.register("B")
        self.assertEqual(
            self.status("B"),
            {
                "status": "WAITLISTED",
                "queue_position": 1,
                "notice": "仅能主动查询，不推送通知",
            },
        )


if __name__ == "__main__":
    sys.path.insert(0, str(Path.cwd() / "src"))
    unittest.main(verbosity=2)
