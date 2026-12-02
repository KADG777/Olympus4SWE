from .contracts import STATUS_NOTICE
from .query import get_status
from .registration import cancel, register


class Waitlist:
    def __init__(self, store):
        self.store = store

    def register(self, activity, account):
        return register(self.store, activity, account)

    def cancel(self, activity, account):
        return cancel(self.store, activity, account)

    def status(self, activity, account):
        info = get_status(self.store, activity, account)
        return {
            "status": info.status.value,
            "queue_position": info.queue_position,
            "notice": STATUS_NOTICE,
        }
