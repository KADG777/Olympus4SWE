import sqlite3
from contextlib import contextmanager


class Store:
    def __init__(self, path):
        self.path = path
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS activity (
                    id TEXT PRIMARY KEY, capacity INTEGER NOT NULL CHECK (capacity > 0)
                );
                CREATE TABLE IF NOT EXISTS enrollment (
                    activity_id TEXT NOT NULL, account_id TEXT NOT NULL,
                    seq INTEGER NOT NULL, status TEXT NOT NULL,
                    PRIMARY KEY (activity_id, account_id),
                    UNIQUE (activity_id, seq)
                );
            """)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        try:
            with db:
                yield db
        finally:
            db.close()

    @contextmanager
    def write(self):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    def add_activity(self, activity, capacity):
        with self.write() as db:
            db.execute("INSERT INTO activity VALUES (?, ?)", (activity, capacity))
