"""
Tag CRUD Operations

아키텍처 원칙:
- CRUD는 단순 데이터베이스 작업만 수행
- 비즈니스 로직은 Service에서 처리
- commit은 get_db_transactional이 처리
"""
from typing import List, Optional
from uuid import UUID

from sqlalchemy import delete
from sqlmodel import Session, select

from app.domain.tag.schema.dto import TagGroupUpdate, TagUpdate
from app.models.tag import TagGroup, Tag, ScheduleTag, ScheduleExceptionTag, TimerTag, TodoTag


# ============================================================
# TagGroup CRUD
# ============================================================

def create_tag_group(session: Session, tag_group: TagGroup) -> TagGroup:
    """
    태그 그룹 생성
    
    Note: tag_group 객체는 이미 owner_id가 설정되어 있어야 합니다.
    """
    session.add(tag_group)
    session.flush()  # ID를 얻기 위해 flush
    session.refresh(tag_group)
    return tag_group


def get_tag_group(
        session: Session,
        group_id: UUID,
        owner_id: str,
        for_update: bool = False,
        key_share: bool = False,
) -> Optional[TagGroup]:
    """태그 그룹 조회 (owner_id 검증 포함)

    for_update=True면 트랜잭션 끝까지 행을 잠근다(FOR UPDATE, 지우지 않고 바꿀 때는 key_share=True로 FOR NO KEY UPDATE,
    SQLite에서는 무시). 다른 트랜잭션이 잡고 있으면 기다리고, 그동안 지워졌으면 None
    """
    statement = (
        select(TagGroup)
        .where(TagGroup.id == group_id)
        .where(TagGroup.owner_id == owner_id)
    )
    if for_update:
        statement = statement.with_for_update(key_share=key_share).execution_options(populate_existing=True)
    return session.exec(statement).first()


def get_all_tag_groups(session: Session, owner_id: str) -> List[TagGroup]:
    """소유자의 모든 태그 그룹 조회"""
    statement = (
        select(TagGroup)
        .where(TagGroup.owner_id == owner_id)
        .order_by(TagGroup.name)
    )
    return list(session.exec(statement).all())


def update_tag_group(session: Session, tag_group: TagGroup, data: TagGroupUpdate) -> TagGroup:
    """태그 그룹 업데이트"""
    update_data = data.model_dump()
    tag_group.apply_update(update_data)
    session.flush()
    session.refresh(tag_group)
    return tag_group


def delete_tag_group(session: Session, tag_group: TagGroup) -> None:
    """태그 그룹 삭제"""
    session.delete(tag_group)
    # commit은 get_db_transactional이 처리


# ============================================================
# Tag CRUD
# ============================================================

def create_tag(session: Session, tag: Tag) -> Tag:
    """
    태그 생성
    
    Note: tag 객체는 이미 owner_id가 설정되어 있어야 합니다.
    """
    session.add(tag)
    session.flush()  # ID를 얻기 위해 flush
    session.refresh(tag)
    return tag


def get_tag(session: Session, tag_id: UUID, owner_id: str, for_update: bool = False) -> Optional[Tag]:
    """태그 조회 (owner_id 검증 포함)

    for_update=True면 트랜잭션 끝까지 행을 잠그고(FOR NO KEY UPDATE, SQLite에서는 무시), 세션에 이미 올라온 객체도
    잠근 뒤의 DB 값으로 덮어쓴다. 그동안 지워졌으면 None
    """
    statement = (
        select(Tag)
        .where(Tag.id == tag_id)
        .where(Tag.owner_id == owner_id)
    )
    if for_update:
        statement = statement.with_for_update(key_share=True).execution_options(populate_existing=True)
    return session.exec(statement).first()


def lock_tags(session: Session, tag_ids: List[UUID], owner_id: str) -> set[UUID]:
    """tag_ids 중 owner_id의 태그를 id 순서로 트랜잭션 끝까지 잠그고(FOR KEY SHARE, SQLite에서는 무시) 남은 id를 돌려준다.

    태그 연결을 만들기 전에 부른다. 태그 삭제가 잡고 있으면 기다리고, 그동안 지워진 태그는 빠진다.
    잠그는 동안 태그 삭제는 이 트랜잭션을 기다렸다가 새 연결까지 지운다(ON DELETE CASCADE).
    """
    if not tag_ids:
        return set()
    statement = (
        select(Tag.id)
        .where(Tag.id.in_(tag_ids))
        .where(Tag.owner_id == owner_id)
        .order_by(Tag.id)
        .with_for_update(read=True, key_share=True)
    )
    return set(session.exec(statement).all())


def get_tags_by_group(session: Session, group_id: UUID, owner_id: str) -> List[Tag]:
    """그룹별 태그 조회"""
    statement = (
        select(Tag)
        .where(Tag.owner_id == owner_id)
        .where(Tag.group_id == group_id)
        .order_by(Tag.name)
    )
    return list(session.exec(statement).all())


def get_all_tags(session: Session, owner_id: str) -> List[Tag]:
    """소유자의 모든 태그 조회"""
    statement = (
        select(Tag)
        .where(Tag.owner_id == owner_id)
        .order_by(Tag.name)
    )
    return list(session.exec(statement).all())


def get_tag_by_name_in_group(session: Session, group_id: UUID, name: str, owner_id: str) -> Optional[Tag]:
    """그룹 내 이름으로 태그 조회"""
    statement = (
        select(Tag)
        .where(Tag.owner_id == owner_id)
        .where(Tag.group_id == group_id)
        .where(Tag.name == name)
    )
    return session.exec(statement).first()


def update_tag(session: Session, tag: Tag, data: TagUpdate) -> Tag:
    """태그 업데이트"""
    update_data = data.model_dump()
    tag.apply_update(update_data)
    session.flush()
    session.refresh(tag)
    return tag


def delete_tag(session: Session, tag: Tag) -> None:
    """태그 삭제"""
    session.delete(tag)
    # commit은 get_db_transactional이 처리


# ============================================================
# Schedule-Tag 관계 CRUD
# ============================================================

def add_schedule_tag(session: Session, schedule_id: UUID, tag_id: UUID) -> ScheduleTag:
    """일정에 태그 추가"""
    schedule_tag = ScheduleTag(schedule_id=schedule_id, tag_id=tag_id)
    session.add(schedule_tag)
    session.flush()  # ID를 얻기 위해 flush
    session.refresh(schedule_tag)
    return schedule_tag


def get_schedule_tag(session: Session, schedule_id: UUID, tag_id: UUID) -> Optional[ScheduleTag]:
    """일정-태그 관계 조회"""
    statement = select(ScheduleTag).where(
        ScheduleTag.schedule_id == schedule_id,
        ScheduleTag.tag_id == tag_id
    )
    return session.exec(statement).first()


def get_schedule_tags(session: Session, schedule_id: UUID) -> List[Tag]:
    """일정의 모든 태그 조회"""
    statement = (
        select(Tag)
        .join(ScheduleTag)
        .where(ScheduleTag.schedule_id == schedule_id)
        .order_by(Tag.name)
    )
    return list(session.exec(statement).all())


def delete_schedule_tag(session: Session, schedule_tag: ScheduleTag) -> None:
    """일정에서 태그 제거"""
    session.delete(schedule_tag)
    # commit은 get_db_transactional이 처리


def delete_all_schedule_tags(session: Session, schedule_id: UUID) -> None:
    """일정의 모든 태그 제거 (한 DELETE 문. 태그 삭제가 함께 지운 연결은 건너뛴다)"""
    session.execute(delete(ScheduleTag).where(ScheduleTag.schedule_id == schedule_id))


# ============================================================
# ScheduleException-Tag 관계 CRUD
# ============================================================

def add_schedule_exception_tag(
        session: Session, exception_id: UUID, tag_id: UUID
) -> ScheduleExceptionTag:
    """예외 일정에 태그 추가"""
    exception_tag = ScheduleExceptionTag(schedule_exception_id=exception_id, tag_id=tag_id)
    session.add(exception_tag)
    session.flush()  # ID를 얻기 위해 flush
    session.refresh(exception_tag)
    return exception_tag


def get_schedule_exception_tag(
        session: Session, exception_id: UUID, tag_id: UUID
) -> Optional[ScheduleExceptionTag]:
    """예외 일정-태그 관계 조회"""
    statement = select(ScheduleExceptionTag).where(
        ScheduleExceptionTag.schedule_exception_id == exception_id,
        ScheduleExceptionTag.tag_id == tag_id
    )
    return session.exec(statement).first()


def get_schedule_exception_tags(session: Session, exception_id: UUID) -> List[Tag]:
    """예외 일정의 모든 태그 조회"""
    statement = (
        select(Tag)
        .join(ScheduleExceptionTag)
        .where(ScheduleExceptionTag.schedule_exception_id == exception_id)
        .order_by(Tag.name)
    )
    return list(session.exec(statement).all())


def delete_schedule_exception_tag(session: Session, exception_tag: ScheduleExceptionTag) -> None:
    """예외 일정에서 태그 제거"""
    session.delete(exception_tag)
    # commit은 get_db_transactional이 처리


def delete_all_schedule_exception_tags(session: Session, exception_id: UUID) -> None:
    """예외 일정의 모든 태그 제거 (한 DELETE 문. 태그 삭제가 함께 지운 연결은 건너뛴다)"""
    session.execute(
        delete(ScheduleExceptionTag).where(ScheduleExceptionTag.schedule_exception_id == exception_id)
    )


# ============================================================
# Timer-Tag 관계 CRUD
# ============================================================

def add_timer_tag(session: Session, timer_id: UUID, tag_id: UUID) -> TimerTag:
    """타이머에 태그 추가"""
    timer_tag = TimerTag(timer_id=timer_id, tag_id=tag_id)
    session.add(timer_tag)
    session.flush()  # ID를 얻기 위해 flush
    session.refresh(timer_tag)
    return timer_tag


def get_timer_tag(session: Session, timer_id: UUID, tag_id: UUID) -> Optional[TimerTag]:
    """타이머-태그 관계 조회"""
    statement = select(TimerTag).where(
        TimerTag.timer_id == timer_id,
        TimerTag.tag_id == tag_id
    )
    return session.exec(statement).first()


def get_timer_tags(session: Session, timer_id: UUID) -> List[Tag]:
    """타이머의 모든 태그 조회"""
    statement = (
        select(Tag)
        .join(TimerTag)
        .where(TimerTag.timer_id == timer_id)
        .order_by(Tag.name)
    )
    return list(session.exec(statement).all())


def delete_timer_tag(session: Session, timer_tag: TimerTag) -> None:
    """타이머에서 태그 제거"""
    session.delete(timer_tag)
    # commit은 get_db_transactional이 처리


def delete_all_timer_tags(session: Session, timer_id: UUID) -> None:
    """타이머의 모든 태그 제거 (한 DELETE 문. 태그 삭제가 함께 지운 연결은 건너뛴다)"""
    session.execute(delete(TimerTag).where(TimerTag.timer_id == timer_id))


# ============================================================
# Todo-Tag 관계 CRUD
# ============================================================

def add_todo_tag(session: Session, todo_id: UUID, tag_id: UUID) -> "TodoTag":
    """Todo에 태그 추가"""
    from app.models.tag import TodoTag
    todo_tag = TodoTag(todo_id=todo_id, tag_id=tag_id)
    session.add(todo_tag)
    session.flush()  # ID를 얻기 위해 flush
    session.refresh(todo_tag)
    return todo_tag


def get_todo_tag(session: Session, todo_id: UUID, tag_id: UUID) -> Optional["TodoTag"]:
    """Todo-태그 관계 조회"""
    from app.models.tag import TodoTag
    statement = select(TodoTag).where(
        TodoTag.todo_id == todo_id,
        TodoTag.tag_id == tag_id
    )
    return session.exec(statement).first()


def get_todo_tags(session: Session, todo_id: UUID) -> List[Tag]:
    """Todo의 모든 태그 조회"""
    from app.models.tag import TodoTag
    statement = (
        select(Tag)
        .join(TodoTag)
        .where(TodoTag.todo_id == todo_id)
        .order_by(Tag.name)
    )
    return list(session.exec(statement).all())


def delete_todo_tag(session: Session, todo_tag: "TodoTag") -> None:
    """Todo에서 태그 제거"""
    session.delete(todo_tag)
    # commit은 get_db_transactional이 처리


def delete_all_todo_tags(session: Session, todo_id: UUID) -> None:
    """Todo의 모든 태그 제거 (한 DELETE 문. 태그 삭제가 함께 지운 연결은 건너뛴다)"""
    session.execute(delete(TodoTag).where(TodoTag.todo_id == todo_id))
