from dataclasses import dataclass
from enum import StrEnum


class Status(StrEnum):
    CONFIRMED = "CONFIRMED"
    WAITLISTED = "WAITLISTED"
    CANCELLED = "CANCELLED"


@dataclass(frozen=True)
class EnrollmentView:
    status: Status
    queue_position: int | None = None


STATUS_NOTICE = "仅能主动查询，不推送通知"
