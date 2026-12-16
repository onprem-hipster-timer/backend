"""
Todo CRUD Operations

FastAPI Best Practices:
- CRUD는 데이터 접근만 담당
- 비즈니스 로직 없음
- commit은 get_db_transactional이 처리
"""
from typing import List, Optional
from uuid import UUID

from sqlalchemy import case, update
from sqlmodel import Session, select

from app.domain.todo.enums import TodoStatus
from app.domain.todo.schema.dto import TodoUpdate
from app.models.tag import Tag, TodoTag
from app.models.todo import Todo

# 정렬 우선순위용 상태 순서
STATUS_ORDER: dict[TodoStatus, int] = {
    TodoStatus.UNSCHEDULED: 0,
    TodoStatus.SCHEDULED: 1,
    TodoStatus.DONE: 2,
    TodoStatus.CANCELLED: 3,
}


def get_todo(
        session: Session,
        todo_id: UUID,
        owner_id: str,
        for_update: bool = False,
        key_share: bool = True,
) -> Todo | None:
    """
    ID로 Todo 조회 (owner_id 검증 포함)

    for_update=True면 트랜잭션 끝까지 행을 잠그고(FOR NO KEY UPDATE, key_share=False면 FOR UPDATE,
    SQLite에서는 무시), 세션에 이미 올라온 객체도 잠근 뒤의 DB 값으로 덮어쓴다.
    """
    statement = (
        select(Todo)
        .where(Todo.id == todo_id)
        .where(Todo.owner_id == owner_id)
    )
    if for_update:
        statement = statement.with_for_update(key_share=key_share).execution_options(
            populate_existing=True
        )
    return session.exec(statement).first()


def lock_todo_for_share(session: Session, todo_id: UUID, owner_id: str) -> bool:
    """owner_id의 Todo 행을 트랜잭션 끝까지 공유 잠금으로 잡고(FOR KEY SHARE, SQLite에서는 무시) 있으면 True.

    Todo에 다른 행을 연결하기 전에 부른다. Todo 삭제가 진행 중이면 기다리고, 그동안 지워졌으면 False.
    Todo를 바꾸는 요청(FOR NO KEY UPDATE)과는 겹치지 않고, 삭제는 연결된 것을 읽기 전에 FOR UPDATE로 이 잠금이
    풀리기를 기다린다(TodoService.delete_todo).
    """
    statement = (
        select(Todo.id)
        .where(Todo.id == todo_id)
        .where(Todo.owner_id == owner_id)
        .with_for_update(read=True, key_share=True)
    )
    return session.exec(statement).first() is not None


def get_todo_by_id(session: Session, todo_id: UUID) -> Todo | None:
    """
    ID로 Todo 조회 (소유자 검증 없음 - 접근 제어는 Service에서 처리)
    
    공유 리소스 접근 시 사용
    """
    return session.get(Todo, todo_id)


def get_todos_by_ids(session: Session, todo_ids: list[UUID]) -> list[Todo]:
    """
    여러 ID로 Todo 배치 조회 (소유자 검증 없음)
    
    공유 리소스 조회 시 N+1 문제 방지를 위해 사용
    
    :param session: DB 세션
    :param todo_ids: 조회할 Todo ID 목록
    :return: Todo 리스트
    """
    if not todo_ids:
        return []
    statement = select(Todo).where(Todo.id.in_(todo_ids))
    return list(session.exec(statement).all())


def get_todos_sorted(
        session: Session,
        owner_id: str,
        todo_group_ids: Optional[List[UUID]] = None,
        parent_id: Optional[UUID] = None,
) -> List[Todo]:
    """
    Todo 목록 조회 (정렬 적용)
    
    정렬: STATUS_ORDER → deadline(null last) → created_at desc
    """
    status_order_expr = case(
        {status.value: order for status, order in STATUS_ORDER.items()},
        value=Todo.status,
        else_=999,
    )
    deadline_null_expr = case(
        (Todo.deadline.is_(None), 1),
        else_=0,
    )

    statement = (
        select(Todo)
        .where(Todo.owner_id == owner_id)
        .order_by(
            status_order_expr,
            deadline_null_expr,
            Todo.deadline.asc(),
            Todo.created_at.desc(),
        )
    )

    if todo_group_ids:
        statement = statement.where(Todo.todo_group_id.in_(todo_group_ids))
    if parent_id is not None:
        statement = statement.where(Todo.parent_id == parent_id)

    return list(session.exec(statement).all())


def get_todo_tag_map(
        session: Session,
        todo_ids: List[UUID],
) -> dict[UUID, set[UUID]]:
    """
    Todo ID 목록에 대한 태그 매핑 조회
    
    :return: {todo_id: {tag_id, ...}, ...}
    """
    if not todo_ids:
        return {}

    statement = (
        select(TodoTag.todo_id, TodoTag.tag_id)
        .where(TodoTag.todo_id.in_(todo_ids))
    )
    rows = session.exec(statement).all()

    result: dict[UUID, set[UUID]] = {}
    for todo_id, tag_id in rows:
        result.setdefault(todo_id, set()).add(tag_id)

    return result


def get_children_by_parent_id(session: Session, parent_id: UUID, owner_id: str) -> List[Todo]:
    """
    특정 부모의 자식 Todo 조회
    """
    statement = (
        select(Todo)
        .where(Todo.owner_id == owner_id)
        .where(Todo.parent_id == parent_id)
    )
    return list(session.exec(statement).all())


def detach_children(session: Session, parent_id: UUID, owner_id: str) -> int:
    """
    부모의 자식 Todo들을 루트로 승격 (parent_id를 NULL로 설정)
    
    부모 삭제 전에 호출하여 자식 Todo가 삭제되지 않고 루트로 이동하도록 함.
    
    :param session: DB 세션
    :param parent_id: 부모 Todo ID
    :param owner_id: 소유자 ID
    :return: 업데이트된 자식 수
    """
    children = get_children_by_parent_id(session, parent_id, owner_id)
    for child in children:
        child.parent_id = None
    session.flush()
    return len(children)


def create_todo(session: Session, todo: Todo) -> Todo:
    """
    Todo 생성 (모델 객체를 받아 저장)

    Note: todo 객체는 이미 owner_id가 설정되어 있어야 합니다.
    """
    session.add(todo)
    session.flush()
    session.refresh(todo)
    return todo


def update_todo(session: Session, todo: Todo, data: TodoUpdate) -> Todo:
    """
    Todo 필드 업데이트
    """
    update_data = data.model_dump()
    todo.apply_update(update_data)
    session.flush()
    session.refresh(todo)
    return todo


def get_todo_tag_stats(
        session: Session,
        todo_ids: List[UUID],
) -> list[tuple[UUID, str]]:
    """
    Todo ID 목록의 태그별 통계 조회 (어느 태그 그룹의 태그든 센다)

    :return: [(tag_id, tag_name), ...]
    """
    statement = (
        select(TodoTag.tag_id, Tag.name)
        .join(Tag)
        .where(TodoTag.todo_id.in_(todo_ids))
    )
    return list(session.exec(statement).all())


def get_descendant_ids(session: Session, root_id: UUID, owner_id: str) -> List[UUID]:
    """root의 모든 하위 할 일 id (root 제외). 깊이마다 한 번 조회하고, 이미 본 id는 다시 따라가지 않는다"""
    found: List[UUID] = []
    seen = {root_id}
    frontier = [root_id]
    while frontier:
        children = session.exec(
            select(Todo.id).where(Todo.owner_id == owner_id).where(Todo.parent_id.in_(frontier))
        ).all()
        frontier = [child for child in children if child not in seen]
        seen.update(frontier)
        found.extend(frontier)
    return found


def set_todos_group(session: Session, todo_ids: List[UUID], owner_id: str, group_id: UUID) -> None:
    """todo_ids의 할 일을 group_id 그룹으로 옮긴다"""
    if not todo_ids:
        return
    session.execute(
        update(Todo)
        .where(Todo.owner_id == owner_id)
        .where(Todo.id.in_(todo_ids))
        .values(todo_group_id=group_id)
        .execution_options(synchronize_session="fetch")
    )


def move_todos_to_group(
        session: Session,
        owner_id: str,
        from_group_id: UUID,
        to_group_id: UUID,
) -> None:
    """from 그룹의 할 일을 모두 to 그룹으로 옮긴다. 그룹 안의 트리는 함께 옮겨져 모양이 그대로다"""
    session.execute(
        update(Todo)
        .where(Todo.owner_id == owner_id)
        .where(Todo.todo_group_id == from_group_id)
        .values(todo_group_id=to_group_id)
        .execution_options(synchronize_session="fetch")
    )


def delete_todo(session: Session, todo: Todo) -> None:
    """
    Todo 삭제
    """
    session.delete(todo)
