"""
Todo 모델

Todo는 독립적인 엔티티로 Schedule과 분리됩니다.
deadline이 있으면 별도의 Schedule을 생성할 수 있습니다.
"""
from typing import Optional, TYPE_CHECKING, List
from uuid import UUID

from pydantic import NaiveDatetime
from sqlalchemy import Column, ForeignKey, Enum as SQLEnum
from sqlmodel import Field, Relationship

from app.domain.todo.enums import TodoStatus
from app.models.base import UUIDBase, TimestampMixin
from app.models.tag import TodoTag

if TYPE_CHECKING:
    from app.models.schedule import Schedule
    from app.models.tag import Tag
    from app.models.timer import TimerSession


class Todo(UUIDBase, TimestampMixin, table=True):
    """Todo 모델"""
    __tablename__ = "todo"

    # 소유자 (OIDC sub claim)
    owner_id: str = Field(index=True)

    title: str
    description: Optional[str] = None
    deadline: Optional[NaiveDatetime] = None  # 마감기간

    # 할 일 그룹 참조 (필수). 그룹을 지울 때는 서비스가 할 일을 기본 그룹으로 먼저 옮긴다
    todo_group_id: UUID = Field(
        sa_column=Column(
            ForeignKey("todo_group.id", ondelete="RESTRICT", name="fk_todo_todo_group_id"),
            nullable=False,
            index=True,
        )
    )

    # Todo self-reference (트리 구조)
    # 부모 삭제 시 자식은 삭제되지 않고 parent_id가 NULL로 설정됨 (루트로 승격)
    parent_id: Optional[UUID] = Field(
        default=None,
        sa_column=Column(
            ForeignKey("todo.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        )
    )

    # Status enum
    status: TodoStatus = Field(
        default=TodoStatus.UNSCHEDULED,
        sa_column=Column(
            SQLEnum(TodoStatus, native_enum=False, values_callable=lambda x: [e.value for e in x]),
            nullable=False,
            default=TodoStatus.UNSCHEDULED.value,
        )
    )

    # Relationships
    parent: Optional["Todo"] = Relationship(
        back_populates="children",
        sa_relationship_kwargs={"remote_side": "Todo.id"}
    )
    # 부모 삭제 시 자식이 함께 삭제되지 않도록 cascade 제거
    children: List["Todo"] = Relationship(
        back_populates="parent",
    )
    schedules: List["Schedule"] = Relationship(
        back_populates="source_todo"
    )
    timers: List["TimerSession"] = Relationship(
        back_populates="todo"
    )
    # 읽기 전용: 연결 행은 TodoTag로 쓰고(app/crud/tag.py), 항목이나 태그를 지우면 DB가 지운다(ON DELETE CASCADE)
    tags: List["Tag"] = Relationship(
        link_model=TodoTag,
        sa_relationship_kwargs={"lazy": "selectin", "viewonly": True}  # N+1 방지
    )
