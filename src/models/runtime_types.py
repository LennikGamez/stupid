import enum
from dataclasses import dataclass, field
from typing import Sequence, Optional

from models.courses import Course
from models.files import File
from models.semesters import Semester
from models.users import User


class ResState(enum.Enum):
    WIN = "SUCCESS"
    PART = "PARTIAL"
    FAIL = "FAILED"


class FileSyncMode(enum.Enum):
    ALL = "ALL"
    HERE = "HERE"
    LIST = "LIST"


@dataclass
class Progress[T: (File, Course, Semester)]:
    step: int
    total: int
    message: str
    is_error: bool = False


@dataclass
class SyncItem[T: (File, Course, Semester, User)]:
    item: T


class SyncFailedItem[T: (File, Course, Semester, User)]:
    item: T
    error_msg: str


@dataclass
class BulkResult[T: (File, Course, Semester, User)]:
    success: ResState
    items: Sequence[T] = field(default_factory=list)
    failed_items: list[SyncFailedItem[T]] = field(default_factory=list)
    errors: list[Exception] = field(default_factory=list)


@dataclass
class ModelAddChangeResult[T]:
    success: ResState
    item: Optional[T] = None
    errors: list[Exception] = field(default_factory=list)
