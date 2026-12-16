from datetime import datetime
from uuid import UUID

from sqlalchemy import exists, func, literal
from sqlalchemy.exc import DBAPIError
from sqlmodel import Session, select

from app.db.session import sqlstate
from app.domain.dateutil.service import get_datetime_range
from app.domain.schedule.exceptions import InvalidScheduleTitlePatternError, ScheduleTitlePatternTimeoutError
from app.domain.schedule.schema.dto import ScheduleCreate, ScheduleUpdate
from app.models.schedule import Schedule, ScheduleException


TITLE_PATTERN_TIMEOUT = "1s"
_QUERY_CANCELED = "57014"
_INVALID_REGULAR_EXPRESSION = "2201B"


def _title_query(session: Session, statement):
    """정규식을 평가하는 SQL 한 문장에만 시간 제한을 둔다. DB 오류 시 요청 트랜잭션이 롤백된다."""
    dialect = session.get_bind().dialect.name
    previous = None
    if dialect == "postgresql":
        previous = session.scalar(select(func.current_setting("statement_timeout")))
        session.scalar(select(func.set_config("statement_timeout", TITLE_PATTERN_TIMEOUT, True)))
    try:
        result = session.execute(statement).scalars().all()
    except DBAPIError as error:
        code = sqlstate(error)
        if code == _QUERY_CANCELED:
            raise ScheduleTitlePatternTimeoutError() from None
        # SQLite에서는 SQLAlchemy가 등록한 정규식 함수가 문법 오류를 보고한다.
        if code == _INVALID_REGULAR_EXPRESSION or (
                dialect == "sqlite" and "user-defined function raised exception" in str(error.orig)
        ):
            raise InvalidScheduleTitlePatternError() from None
        raise
    if previous is not None:
        session.scalar(select(func.set_config("statement_timeout", previous, True)))
    return result


def _select_schedules(session: Session, statement, pattern: str | None) -> list[Schedule]:
    """원본이나 수정된 회차의 제목이 일치하는 일정을 조회한다."""
    if pattern is None:
        return list(session.exec(statement).all())
    matching_exception = exists().where(
        ScheduleException.parent_id == Schedule.id,
        ScheduleException.title.regexp_match(pattern),
    )
    statement = statement.where(Schedule.title.regexp_match(pattern) | matching_exception)
    return _title_query(session, statement)


def create_schedule(session: Session, data: ScheduleCreate, owner_id: str) -> Schedule:
    """
    새 Schedule을 DB에 생성합니다.
    
    FastAPI Best Practices:
    - commit은 get_db_transactional이 처리
    - CRUD는 데이터 접근만 담당
    
    :param session: DB 세션
    :param data: 일정 생성 데이터
    :param owner_id: 소유자 ID (OIDC sub claim)
    """
    schedule_data = data.model_dump()
    schedule_data['owner_id'] = owner_id
    schedule = Schedule.model_validate(schedule_data)
    session.add(schedule)
    # commit은 get_db_transactional이 처리
    session.flush()  # ID를 얻기 위해 flush
    session.refresh(schedule)
    return schedule


def get_schedules(session: Session, owner_id: str) -> list[Schedule]:
    """
    소유자의 모든 Schedule 객체를 조회합니다.
    """
    statement = select(Schedule).where(Schedule.owner_id == owner_id)
    results = session.exec(statement)
    return results.all()


def get_schedules_by_date_range(
        session: Session,
        start_date: datetime,
        end_date: datetime,
        owner_id: str,
        title_pattern: str | None = None,
) -> list[Schedule]:
    """
    날짜 범위로 Schedule 객체를 조회합니다.
    
    :param session: DB 세션
    :param start_date: 시작 날짜 (이 날짜 이후에 시작하는 일정 포함)
    :param end_date: 종료 날짜 (이 날짜 이전에 종료하는 일정 포함)
    :param owner_id: 소유자 ID
    :param title_pattern: 주면 제목(또는 수정된 회차 제목)이 이 정규식에 맞는 일정만
    :return: 해당 날짜 범위와 겹치는 모든 일정
    """
    # 일반 일정은 종료 시각, 반복 원본은 반복 종료일로 범위와 겹치는지 판단한다.
    regular = Schedule.recurrence_rule.is_(None) & (Schedule.end_time >= start_date)
    recurring = Schedule.recurrence_rule.isnot(None) & (
        Schedule.recurrence_end.is_(None) | (Schedule.recurrence_end >= start_date)
    )
    statement = (
        select(Schedule)
        .where(Schedule.owner_id == owner_id)
        .where(Schedule.start_time <= end_date)
        .where(regular | recurring)
        .order_by(Schedule.start_time)
    )
    return _select_schedules(session, statement, title_pattern)


def get_schedule(
        session: Session,
        schedule_id: UUID,
        owner_id: str,
        for_update: bool = False,
        key_share: bool = True,
) -> Schedule | None:
    """
    ID로 Schedule 조회 (owner_id 검증 포함, 없으면 None 반환)

    for_update=True면 트랜잭션 끝까지 행을 잠그고(FOR NO KEY UPDATE, key_share=False면 FOR UPDATE,
    SQLite에서는 무시), 세션에 이미 올라온 객체도 잠근 뒤의 DB 값으로 덮어쓴다.
    """
    statement = (
        select(Schedule)
        .where(Schedule.id == schedule_id)
        .where(Schedule.owner_id == owner_id)
    )
    if for_update:
        statement = statement.with_for_update(key_share=key_share).execution_options(
            populate_existing=True
        )
    return session.exec(statement).first()


def lock_schedule_for_share(session: Session, schedule_id: UUID, owner_id: str) -> bool:
    """owner_id의 일정 행을 트랜잭션 끝까지 공유 잠금으로 잡고(FOR KEY SHARE, SQLite에서는 무시) 있으면 True.

    일정에 다른 행을 연결하기 전에 부른다. 일정 삭제가 진행 중이면 기다리고, 그동안 지워졌으면 False.
    일정을 바꾸는 요청(FOR NO KEY UPDATE)과는 겹치지 않고, 삭제는 연결된 것을 읽기 전에 FOR UPDATE로 이 잠금이
    풀리기를 기다린다(ScheduleService.delete_schedule).
    """
    statement = (
        select(Schedule.id)
        .where(Schedule.id == schedule_id)
        .where(Schedule.owner_id == owner_id)
        .with_for_update(read=True, key_share=True)
    )
    return session.exec(statement).first() is not None


def get_schedule_by_id(session: Session, schedule_id: UUID) -> Schedule | None:
    """
    ID로 Schedule 조회 (소유자 검증 없음 - 접근 제어는 Service에서 처리)
    
    공유 리소스 접근 시 사용
    """
    return session.get(Schedule, schedule_id)


def get_schedules_by_ids(
        session: Session,
        schedule_ids: list[UUID],
        title_pattern: str | None = None,
) -> list[Schedule]:
    """
    여러 ID로 Schedule 배치 조회 (소유자 검증 없음)
    
    공유 리소스 조회 시 N+1 문제 방지를 위해 사용
    
    :param session: DB 세션
    :param schedule_ids: 조회할 Schedule ID 목록
    :param title_pattern: 주면 제목(또는 수정된 회차 제목)이 이 정규식에 맞는 일정만
    :return: Schedule 리스트
    """
    if not schedule_ids:
        return []
    statement = select(Schedule).where(Schedule.id.in_(schedule_ids))
    return _select_schedules(session, statement, title_pattern)


def update_schedule(
        session: Session,
        schedule: Schedule,
        data: ScheduleUpdate,
) -> Schedule:
    """
    Schedule 객체의 변경된 필드만 반영해 업데이트합니다.

    FastAPI Best Practices:
    - commit은 get_db_transactional이 처리
    """
    update_data = data.model_dump()
    schedule.apply_update(update_data)
    session.flush()
    session.refresh(schedule)
    return schedule


def update_schedule_exception(
        session: Session,
        exception: ScheduleException,
        update_data: dict,
) -> ScheduleException:
    """
    예외 인스턴스 필드 업데이트
    """
    exception.apply_update(update_data)
    session.flush()
    session.refresh(exception)
    return exception


def delete_schedule(session: Session, schedule: Schedule) -> None:
    """
    Schedule 객체를 삭제합니다.
    
    FastAPI Best Practices:
    - commit은 get_db_transactional이 처리
    """
    session.delete(schedule)
    # commit은 get_db_transactional이 처리


def get_schedule_exception(
        session: Session,
        exception_id: UUID,
        owner_id: str,
) -> ScheduleException | None:
    """
    ID로 예외 인스턴스를 조회합니다.
    
    :param session: DB 세션
    :param exception_id: 예외 인스턴스 ID
    :param owner_id: 소유자 ID
    :return: 예외 인스턴스 또는 None
    """
    statement = (
        select(ScheduleException)
        .where(ScheduleException.id == exception_id)
        .where(ScheduleException.owner_id == owner_id)
    )
    return session.exec(statement).first()


def get_schedule_exceptions(
        session: Session,
        start_date: datetime,
        end_date: datetime,
        owner_id: str,
) -> list[ScheduleException]:
    """
    날짜 범위 내의 예외 인스턴스를 조회합니다.
    
    :param session: DB 세션
    :param start_date: 조회 시작 날짜
    :param end_date: 조회 종료 날짜
    :param owner_id: 소유자 ID
    :return: 예외 인스턴스 리스트
    """
    statement = (
        select(ScheduleException)
        .where(ScheduleException.owner_id == owner_id)
        .where(ScheduleException.exception_date >= start_date)
        .where(ScheduleException.exception_date <= end_date)
    )
    results = session.exec(statement)
    return results.all()


def get_schedule_exceptions_by_parent_ids(
        session: Session,
        parent_ids: list[UUID],
        start_date: datetime,
        end_date: datetime,
) -> list[ScheduleException]:
    """
    지정한 반복 일정들의 날짜 범위 내 예외 인스턴스를 배치 조회합니다 (소유자 검증 없음).

    접근 권한이 확인된 일정의 ID만 넘겨야 합니다.

    :param session: DB 세션
    :param parent_ids: 원본 일정 ID 목록
    :param start_date: 조회 시작 날짜
    :param end_date: 조회 종료 날짜
    :return: 예외 인스턴스 리스트
    """
    if not parent_ids:
        return []
    statement = (
        select(ScheduleException)
        .where(ScheduleException.parent_id.in_(parent_ids))
        .where(ScheduleException.exception_date >= start_date)
        .where(ScheduleException.exception_date <= end_date)
    )
    return list(session.exec(statement).all())


def get_schedule_exception_by_date(
        session: Session,
        parent_id: UUID,
        exception_date: datetime,
        owner_id: str,
) -> ScheduleException | None:
    """
    특정 인스턴스의 예외를 조회합니다.
    
    Bug Fix: 시간까지 비교하여 정확한 인스턴스 매칭
    - 날짜만 비교하면 하루에 여러 인스턴스가 있을 때 구분하지 못함
    - 시간까지 비교하여 정확한 인스턴스와 매칭 (1분 이내 허용 오차)
    
    :param session: DB 세션
    :param parent_id: 원본 일정 ID
    :param exception_date: 예외 날짜/시간
    :param owner_id: 소유자 ID
    :return: 예외 인스턴스 또는 None
    """
    # 시간까지 비교하기 위해 범위로 조회
    # 1분 이내 허용 오차
    start_range, end_range = get_datetime_range(exception_date)

    statement = (
        select(ScheduleException)
        .where(ScheduleException.owner_id == owner_id)
        .where(ScheduleException.parent_id == parent_id)
        .where(ScheduleException.exception_date >= start_range)
        .where(ScheduleException.exception_date <= end_range)
    )
    result = session.exec(statement).first()
    return result


def create_schedule_exception(
        session: Session,
        parent_id: UUID,
        exception_date: datetime,
        owner_id: str,
        is_deleted: bool = False,
        title: str | None = None,
        description: str | None = None,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
) -> ScheduleException:
    """
    예외 인스턴스를 생성합니다.
    
    :param session: DB 세션
    :param parent_id: 원본 일정 ID
    :param exception_date: 예외 날짜
    :param owner_id: 소유자 ID
    :param is_deleted: 삭제된 인스턴스인지
    :param title: 수정된 제목 (수정 시)
    :param description: 수정된 설명 (수정 시)
    :param start_time: 수정된 시작 시간 (수정 시)
    :param end_time: 수정된 종료 시간 (수정 시)
    :return: 생성된 예외 인스턴스
    """
    exception = ScheduleException(
        owner_id=owner_id,
        parent_id=parent_id,
        exception_date=exception_date,
        is_deleted=is_deleted,
        title=title,
        description=description,
        start_time=start_time,
        end_time=end_time,
    )
    session.add(exception)
    session.flush()
    session.refresh(exception)
    return exception


def get_schedules_by_source_todo_id(session: Session, todo_id: UUID, owner_id: str) -> list[Schedule]:
    """
    Todo에서 생성된 Schedule 조회
    
    :param session: DB 세션
    :param todo_id: Todo ID
    :param owner_id: 소유자 ID
    :return: 해당 Todo에서 생성된 Schedule 리스트
    """
    statement = (
        select(Schedule)
        .where(Schedule.owner_id == owner_id)
        .where(Schedule.source_todo_id == todo_id)
        .order_by(Schedule.start_time)
    )
    results = session.exec(statement)
    return list(results.all())


def validate_title_pattern(session: Session, pattern: str) -> None:
    """조회할 행이 없어도 DB의 정규식 문법으로 검사한다."""
    _title_query(session, select(literal("").regexp_match(pattern)))


def get_matching_titles(session: Session, parent_ids: list[UUID], pattern: str) -> set[str]:
    """접근 권한이 확인된 반복 일정의 원본과 수정된 회차에서 일치하는 제목을 한 번에 조회한다."""
    originals = select(Schedule.title).where(
        Schedule.id.in_(parent_ids), Schedule.title.regexp_match(pattern),
    )
    overrides = select(ScheduleException.title).where(
        ScheduleException.parent_id.in_(parent_ids), ScheduleException.title.regexp_match(pattern),
    )
    return set(_title_query(session, originals.union_all(overrides)))
