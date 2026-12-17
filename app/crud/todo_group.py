"""
TodoGroup CRUD Operations

- CRUD는 단순 데이터베이스 작업만 수행
- 비즈니스 로직은 Service에서 처리
- commit은 세션 의존성이 처리
"""
from typing import List, Optional
from uuid import UUID

from sqlmodel import Session, select

from app.domain.todo_group.schema.dto import TodoGroupUpdate
from app.models.todo_group import TodoGroup


def create_todo_group(session: Session, todo_group: TodoGroup) -> TodoGroup:
    """할 일 그룹 생성. todo_group에는 owner_id가 설정되어 있어야 한다"""
    session.add(todo_group)
    session.flush()
    session.refresh(todo_group)
    return todo_group


def get_todo_group(
        session: Session,
        group_id: UUID,
        owner_id: str,
        for_update: bool = False,
        key_share: bool = False,
) -> Optional[TodoGroup]:
    """할 일 그룹 조회 (owner_id 검증 포함)

    for_update=True면 트랜잭션 끝까지 행을 잠근다(FOR UPDATE, 지우지 않고 바꿀 때는 key_share=True로 FOR NO KEY UPDATE,
    SQLite에서는 무시). 다른 트랜잭션이 잡고 있으면 기다리고, 그동안 지워졌으면 None
    """
    statement = (
        select(TodoGroup)
        .where(TodoGroup.id == group_id)
        .where(TodoGroup.owner_id == owner_id)
    )
    if for_update:
        statement = statement.with_for_update(key_share=key_share).execution_options(populate_existing=True)
    return session.exec(statement).first()


def lock_todo_group_for_share(session: Session, group_id: UUID) -> bool:
    """그룹 행을 트랜잭션 끝까지 잠그고(FOR KEY SHARE, SQLite에서는 무시) 아직 있으면 True.
    그룹 삭제가 잡고 있으면 기다리고, 그동안 지워졌으면 False. 그룹을 바꾸는 요청은 기다리지 않는다"""
    statement = select(TodoGroup.id).where(TodoGroup.id == group_id).with_for_update(read=True, key_share=True)
    return session.exec(statement).first() is not None


def get_default_todo_group(session: Session, owner_id: str) -> Optional[TodoGroup]:
    """소유자의 기본 할 일 그룹. 없으면 None"""
    statement = (
        select(TodoGroup)
        .where(TodoGroup.owner_id == owner_id)
        .where(TodoGroup.is_default)
    )
    return session.exec(statement).first()


def get_all_todo_groups(session: Session, owner_id: str) -> List[TodoGroup]:
    """소유자의 모든 할 일 그룹. 기본 그룹이 먼저, 나머지는 이름순"""
    statement = (
        select(TodoGroup)
        .where(TodoGroup.owner_id == owner_id)
        .order_by(TodoGroup.is_default.desc(), TodoGroup.name)
    )
    return list(session.exec(statement).all())


def update_todo_group(session: Session, todo_group: TodoGroup, data: TodoGroupUpdate) -> TodoGroup:
    """할 일 그룹 업데이트"""
    todo_group.apply_update(data.model_dump())
    session.flush()
    session.refresh(todo_group)
    return todo_group


def delete_todo_group(session: Session, todo_group: TodoGroup) -> None:
    """할 일 그룹 삭제"""
    session.delete(todo_group)
