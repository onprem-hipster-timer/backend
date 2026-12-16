from typing import Optional, TYPE_CHECKING, List
from uuid import UUID

from pydantic import NaiveDatetime
from sqlalchemy import Column, ForeignKey, Enum as SQLEnum, Index, text
from sqlmodel import Field, Relationship

from app.domain.schedule.enums import ScheduleState
from app.models.base import UUIDBase, TimestampMixin
# ScheduleTag, ScheduleExceptionTag는 순환 참조 없이 import 가능
# (tag.py에서 Schedule을 import하지 않으므로)
from app.models.tag import ScheduleTag, ScheduleExceptionTag

if TYPE_CHECKING:
    from app.models.timer import TimerSession
    from app.models.tag import Tag
    from app.models.todo import Todo


class Schedule(UUIDBase, TimestampMixin, table=True):
    # 할일당 투영 일정은 정확히 1개 — API 입력 차단과 별개로 DB가 최종 보장
    __table_args__ = (
        Index(
            "uq_schedule_source_todo_id",
            "source_todo_id",
            unique=True,
            postgresql_where=text("source_todo_id IS NOT NULL"),
            sqlite_where=text("source_todo_id IS NOT NULL"),
        ),
    )

    # 소유자 (OIDC sub claim)
    owner_id: str = Field(index=True)

    title: str
    description: Optional[str] = None
    start_time: NaiveDatetime
    end_time: NaiveDatetime

    # 반복 일정 필드
    recurrence_rule: Optional[str] = None  # RRULE 형식: "FREQ=WEEKLY;BYDAY=MO"
    recurrence_end: Optional[NaiveDatetime] = None  # 반복 종료일
    parent_id: Optional[UUID] = None  # 원본 일정 ID (예외 인스턴스용)

    # Todo에서 생성된 Schedule 추적 (논리적 참조)
    source_todo_id: Optional[UUID] = Field(
        default=None,
        sa_column=Column(
            ForeignKey("todo.id", ondelete="SET NULL"),
            nullable=True,
            index=True,  # 성능 최적화: Todo 삭제 시 연관 Schedule 조회용
        )
    )

    # Schedule 상태 enum
    state: ScheduleState = Field(
        default=ScheduleState.PLANNED,
        sa_column=Column(
            SQLEnum(ScheduleState, native_enum=False, values_callable=lambda x: [e.value for e in x]),
            nullable=False,
        )
    )

    # Relationship
    # 일정을 지우면 DB가 타이머의 schedule_id를 비운다(ON DELETE SET NULL). ORM은 타이머를 불러 따로 비우지 않아,
    # 그사이 다른 요청이 지운 타이머를 다시 쓰지 않는다
    timers: List["TimerSession"] = Relationship(
        back_populates="schedule",
        sa_relationship_kwargs={"passive_deletes": True},
    )
    source_todo: Optional["Todo"] = Relationship(back_populates="schedules")

    # 태그 관계 (다대다)
    # 읽기 전용: 연결 행은 ScheduleTag로 쓰고(app/crud/tag.py), 항목이나 태그를 지우면 DB가 지운다(ON DELETE CASCADE)
    tags: List["Tag"] = Relationship(
        link_model=ScheduleTag,
        sa_relationship_kwargs={"lazy": "selectin", "viewonly": True}  # N+1 방지
    )


class ScheduleException(UUIDBase, TimestampMixin, table=True):
    """반복 일정의 예외 인스턴스 (특정 날짜만 수정/삭제)"""
    # 소유자 (OIDC sub claim)
    owner_id: str = Field(index=True)

    parent_id: UUID = Field(
        sa_column=Column(
            ForeignKey("schedule.id", ondelete="CASCADE"),
            nullable=False
        )
    )
    exception_date: NaiveDatetime  # 예외가 발생한 날짜
    is_deleted: bool = False  # 삭제된 인스턴스인지
    # 수정된 경우: 새로운 일정 데이터
    title: Optional[str] = None
    description: Optional[str] = None
    start_time: Optional[NaiveDatetime] = None
    end_time: Optional[NaiveDatetime] = None

    # 태그 관계 (다대다)
    # 읽기 전용: 연결 행은 ScheduleExceptionTag로 쓰고(app/crud/tag.py), 항목이나 태그를 지우면 DB가 지운다(ON DELETE CASCADE)
    tags: List["Tag"] = Relationship(
        link_model=ScheduleExceptionTag,
        sa_relationship_kwargs={"lazy": "selectin", "viewonly": True}  # N+1 방지
    )
