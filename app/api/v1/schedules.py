"""
Schedule Router

FastAPI Best Practices:
- 모든 라우트는 async
- Dependencies를 활용한 검증
- Service는 session을 받아서 CRUD 직접 사용
"""
from datetime import datetime
from typing import Optional, List
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlmodel import Session

from app.core.auth import CurrentUser, get_current_user
from app.core.constants import ResourceScope
from app.db.session import get_db_transactional
from app.domain.dateutil.service import parse_timezone
from app.domain.schedule.schema.dto import (
    ScheduleCreate,
    ScheduleRead,
    ScheduleUpdate,
)
from app.domain.schedule.enums import SourceTodoPolicy
from app.domain.schedule.query_service import TITLE_PATTERN_MAX_LENGTH
from app.domain.schedule.service import ScheduleService
from app.domain.timer.enums import LinkedTimerPolicy
from app.domain.timer.schema.dto import TimerRead
from app.domain.timer.service import TimerService

router = APIRouter(prefix="/schedules", tags=["Schedules"])

INSTANCE_START_DESCRIPTION = "반복 일정 인스턴스 시작 시간 (ISO 8601 형식)"


@router.post("", response_model=ScheduleRead, status_code=status.HTTP_201_CREATED)
async def create_schedule(
        data: ScheduleCreate,
        tz: Optional[str] = Query(
            None,
            alias="timezone",
            description="타임존 (예: UTC, +09:00, Asia/Seoul). 지정하지 않으면 UTC로 반환"
        ),
        session: Session = Depends(get_db_transactional),
        current_user: CurrentUser = Depends(get_current_user),
):
    """
    새 일정 생성
    
    FastAPI Best Practices:
    - async 라우트 사용
    - 트랜잭션 자동 관리 (context manager)
    - Exception Handler가 예외 처리
    """
    service = ScheduleService(session, current_user)
    schedule = service.create_schedule(data)

    # Schedule 모델을 ScheduleRead로 변환
    schedule_read = ScheduleRead.model_validate(schedule)

    # 타임존 변환
    tz_obj = parse_timezone(tz) if tz else None
    return schedule_read.to_timezone(tz_obj)


@router.get("", response_model=list[ScheduleRead])
async def read_schedules(
        start_date: datetime = Query(
            ...,
            description="조회 시작 날짜/시간 (ISO 8601 형식)"
        ),
        end_date: datetime = Query(
            ...,
            description="조회 종료 날짜/시간 (ISO 8601 형식)"
        ),
        scope: ResourceScope = Query(
            ResourceScope.MINE,
            description="조회 범위: mine(내 일정만), shared(공유된 일정만), all(모두)"
        ),
        tag_ids: Optional[List[UUID]] = Query(
            None,
            description="태그 ID 리스트 (AND 방식: 모든 지정 태그를 포함한 일정만 반환)"
        ),
        group_ids: Optional[List[UUID]] = Query(
            None,
            description="태그 그룹 ID 리스트 (해당 그룹의 태그를 가진 일정 반환)"
        ),
        title: Optional[str] = Query(
            None,
            min_length=1,
            max_length=TITLE_PATTERN_MAX_LENGTH,
            description=(
                "제목 정규식 (PostgreSQL 문법, 부분 일치, 대소문자 구분. 앞에 (?i)를 붙이면 무시, 단어 경계는 \\y). "
                "반복 일정의 회차는 그 회차의 제목으로 견준다. 해석할 수 없거나 너무 오래 걸리면 422"
            ),
        ),
        tz: Optional[str] = Query(
            None,
            alias="timezone",
            description="타임존 (예: UTC, +09:00, Asia/Seoul). 지정하지 않으면 UTC로 반환"
        ),
        session: Session = Depends(get_db_transactional),
        current_user: CurrentUser = Depends(get_current_user),
):
    """
    날짜 범위 기반 일정 조회 (반복 일정 포함, 태그 필터링 지원)
    
    조회 범위 (scope):
    - mine: 내 일정만 (기본값)
    - shared: 공유된 타인의 일정만
    - all: 내 일정 + 공유된 일정
    
    날짜 범위:
    - start_date: 조회 시작 날짜/시간 (필수)
    - end_date: 조회 종료 날짜/시간 (필수)
    - 지정된 날짜 범위와 겹치는 모든 일정을 반환 (반복 일정은 가상 인스턴스로 확장)
    
    태그 필터링:
    - tag_ids: AND 방식 (모든 지정 태그를 포함한 일정만 반환)
    - group_ids: 해당 그룹의 태그 중 하나라도 있는 일정 반환
    - 둘 다 지정 시: 그룹 필터링 후 태그 필터링 적용

    제목 필터링 (title):
    - 내 일정과 공유된 일정 모두에 적용

    FastAPI Best Practices:
    - async 라우트 사용
    """
    service = ScheduleService(session, current_user)
    tz_obj = parse_timezone(tz) if tz else None
    result = []

    # 내 일정 조회 (scope=mine 또는 scope=all)
    if scope in (ResourceScope.MINE, ResourceScope.ALL):
        my_schedules = service.get_schedules_by_date_range(
            start_date=start_date,
            end_date=end_date,
            tag_ids=tag_ids,
            group_ids=group_ids,
            title=title,
        )
        for schedule in my_schedules:
            schedule_read = service.to_read_dto(schedule, is_shared=False)
            result.append(schedule_read.to_timezone(tz_obj))

    # 공유된 일정 조회 (scope=shared 또는 scope=all)
    if scope in (ResourceScope.SHARED, ResourceScope.ALL):
        shared_schedules = service.get_shared_schedules_by_date_range(
            start_date=start_date,
            end_date=end_date,
            title=title,
        )
        for schedule in shared_schedules:
            schedule_read = service.to_read_dto(schedule, is_shared=True)
            result.append(schedule_read.to_timezone(tz_obj))

    return result


@router.get("/{schedule_id}", response_model=ScheduleRead)
async def read_schedule(
        schedule_id: UUID,
        instance_start: datetime | None = Query(None, description=INSTANCE_START_DESCRIPTION),
        tz: Optional[str] = Query(
            None,
            alias="timezone",
            description="타임존 (예: UTC, +09:00, Asia/Seoul). 지정하지 않으면 UTC로 반환"
        ),
        session: Session = Depends(get_db_transactional),
        current_user: CurrentUser = Depends(get_current_user),
):
    """
    ID로 일정 조회 (공유된 일정, 반복 일정 인스턴스 포함)

    본인 소유 일정 또는 공유 접근 권한이 있는 일정을 조회합니다.
    없거나 접근 권한이 없으면 404를 반환합니다.

    반복 일정 인스턴스: schedule_id를 parent_id로 사용하고 instance_start를 쿼리 파라미터로 전송.
    목록의 인스턴스와 같은 모양(parent_id, 회차 시간, 예외 반영)을 반환하며,
    규칙에 해당 회차가 없거나 삭제된 회차면 404, 반복 일정이 아니면 400을 반환합니다.
    """
    service = ScheduleService(session, current_user)
    if instance_start:
        schedule, is_shared = service.get_recurring_instance(schedule_id, instance_start)
    else:
        schedule, is_shared = service.get_schedule_with_access_check(schedule_id)

    # Schedule 모델을 ScheduleRead로 변환 (접근권한 정보 포함)
    schedule_read = service.to_read_dto(schedule, is_shared=is_shared)

    # 타임존 변환
    tz_obj = parse_timezone(tz) if tz else None
    return schedule_read.to_timezone(tz_obj)


@router.patch("/{schedule_id}", response_model=ScheduleRead)
async def update_schedule(
        schedule_id: UUID,
        data: ScheduleUpdate,
        instance_start: datetime | None = Query(None, description=INSTANCE_START_DESCRIPTION),
        tz: Optional[str] = Query(
            None,
            alias="timezone",
            description="타임존 (예: UTC, +09:00, Asia/Seoul). 지정하지 않으면 UTC로 반환"
        ),
        session: Session = Depends(get_db_transactional),
        current_user: CurrentUser = Depends(get_current_user),
):
    """
    일정 업데이트 (반복 일정 인스턴스 포함)
    
    일반 일정과 가상 인스턴스 모두 지원:
    - 일반 일정: schedule_id로 조회하여 업데이트
    - 가상 인스턴스: schedule_id를 parent_id로 사용하고 instance_start를 쿼리 파라미터로 전송
    
    ### 요청 예시
    ```json
    {
        "title": "업데이트된 제목"
    }
    ```
    
    FastAPI Best Practices:
    - Service는 session을 받아서 CRUD 직접 사용
    - 가상 인스턴스인 경우 instance_start 쿼리 파라미터로 처리
    """
    service = ScheduleService(session, current_user)
    if instance_start:
        schedule = service.update_recurring_instance(schedule_id, instance_start, data)
    else:
        schedule = service.update_schedule(schedule_id, data)

    # Schedule 모델을 ScheduleRead로 변환
    schedule_read = ScheduleRead.model_validate(schedule)

    # 타임존 변환
    tz_obj = parse_timezone(tz) if tz else None
    return schedule_read.to_timezone(tz_obj)


@router.delete("/{schedule_id}", status_code=status.HTTP_200_OK)
async def delete_schedule(
        schedule_id: UUID,
        instance_start: datetime | None = Query(None, description=INSTANCE_START_DESCRIPTION),
        source_todo_policy: SourceTodoPolicy | None = Query(
            None,
            description=(
                "source Todo 처리 정책 — 이 일정이 Todo의 마감 투영(source-linked)인 경우 필수, "
                "서버 기본값 없음. clear_deadline: Todo의 마감도 제거 / keep_deadline: 마감 유지"
            ),
        ),
        linked_timer_policy: LinkedTimerPolicy | None = Query(
            None,
            description=(
                "연결 타이머 처리 정책 — 연결 타이머가 있는 경우 필수, 서버 기본값 없음. "
                "delete: 타이머 삭제 + 접근권한 정리 / unlink: 연결만 해제(타이머 보존, 실행 중이면 계속 실행). "
                "마지막 반복 인스턴스 삭제로 원본이 지워질 때는 생략하면 unlink"
            ),
        ),
        session: Session = Depends(get_db_transactional),
        current_user: CurrentUser = Depends(get_current_user),
):
    """
    일정 삭제 (반복 일정 인스턴스 포함)

    일반 일정과 가상 인스턴스 모두 지원:
    - 일반 일정: schedule_id로 조회하여 삭제
    - 가상 인스턴스: schedule_id를 parent_id로 사용하고 instance_start를 쿼리 파라미터로 전송

    source-linked 일정인데 `source_todo_policy`가 누락되거나, 연결 타이머가 있는데
    `linked_timer_policy`가 누락되면 422를 반환합니다.
    """
    service = ScheduleService(session, current_user)
    if instance_start:
        service.delete_recurring_instance(
            schedule_id, instance_start, source_todo_policy, linked_timer_policy
        )
    else:
        service.delete_schedule(schedule_id, source_todo_policy, linked_timer_policy)

    return {"ok": True}


@router.get("/{schedule_id}/timers", response_model=list[TimerRead])
async def get_schedule_timers(
        schedule_id: UUID,
        include_schedule: bool = Query(
            False,
            description="Schedule 정보 포함 여부 (기본값: false)"
        ),
        tz: Optional[str] = Query(
            None,
            alias="timezone",
            description="타임존 (예: UTC, +09:00, Asia/Seoul). 지정하지 않으면 UTC로 반환"
        ),
        session: Session = Depends(get_db_transactional),
        current_user: CurrentUser = Depends(get_current_user),
):
    """
    일정의 모든 타이머 조회 (공유된 일정 포함)
    """
    from app.domain.schedule.schema.dto import ScheduleRead
    from app.domain.timer.schema.dto import TimerRead

    schedule_service = ScheduleService(session, current_user)
    schedule, _ = schedule_service.get_schedule_with_access_check(schedule_id)

    timer_service = TimerService(session, current_user)
    timers = timer_service.get_timers_by_schedule(schedule.id)

    # Schedule 정보 처리
    schedule_read = None
    if include_schedule:
        schedule_read = ScheduleRead.model_validate(schedule)

    tz_obj = parse_timezone(tz) if tz else None
    return [
        TimerRead.from_model(
            timer,
            include_schedule=include_schedule,
            schedule=schedule_read,
        ).to_timezone(tz_obj, validate=False)
        for timer in timers
    ]


@router.get("/{schedule_id}/timers/active", response_model=TimerRead)
async def get_active_timer(
        schedule_id: UUID,
        include_schedule: bool = Query(
            False,
            description="Schedule 정보 포함 여부 (기본값: false)"
        ),
        tz: Optional[str] = Query(
            None,
            alias="timezone",
            description="타임존 (예: UTC, +09:00, Asia/Seoul). 지정하지 않으면 UTC로 반환"
        ),
        session: Session = Depends(get_db_transactional),
        current_user: CurrentUser = Depends(get_current_user),
):
    """
    일정의 현재 활성 타이머 조회 (RUNNING 또는 PAUSED, 공유된 일정 포함)
    
    활성 타이머가 없으면 404를 반환합니다.
    """
    from app.domain.timer.exceptions import TimerNotFoundError
    from app.domain.schedule.schema.dto import ScheduleRead
    from app.domain.timer.schema.dto import TimerRead

    schedule_service = ScheduleService(session, current_user)
    schedule, _ = schedule_service.get_schedule_with_access_check(schedule_id)

    timer_service = TimerService(session, current_user)
    timer = timer_service.get_active_timer(schedule.id)
    if not timer:
        raise TimerNotFoundError()

    # Schedule 정보 처리
    schedule_read = None
    if include_schedule:
        schedule_read = ScheduleRead.model_validate(schedule)

    # Timer 모델을 TimerRead로 변환 (안전한 변환 - 관계 필드 제외)
    timer_read = TimerRead.from_model(
        timer,
        include_schedule=include_schedule,
        schedule=schedule_read,
    )

    # 타임존 변환 (from_model로 이미 검증된 인스턴스이므로 validate=False)
    tz_obj = parse_timezone(tz) if tz else None
    return timer_read.to_timezone(tz_obj, validate=False)


@router.post("/{schedule_id}/todo", status_code=status.HTTP_201_CREATED)
async def create_todo_from_schedule(
        schedule_id: UUID,
        todo_group_id: Optional[UUID] = Query(
            None,
            description="Todo가 속할 할 일 그룹 ID. 없으면 기본 그룹"
        ),
        session: Session = Depends(get_db_transactional),
        current_user: CurrentUser = Depends(get_current_user),
):
    """
    기존 Schedule에서 연관된 Todo 생성
    
    Schedule의 정보를 기반으로 새로운 Todo를 생성합니다:
    - Todo의 title, description은 Schedule에서 복사
    - Todo의 deadline은 Schedule의 start_time으로 설정
    - Schedule의 태그가 Todo에도 복사됨
    - 생성된 Todo와 Schedule이 source_todo_id로 연결됨
    
    제약사항:
    - 이미 Todo와 연결된 Schedule에서는 호출 불가 (400 에러)
    - todo_group_id가 남의 그룹이면 404
    
    :param schedule_id: Schedule ID
    :param todo_group_id: Todo가 속할 할 일 그룹 ID (없으면 기본 그룹)
    :return: 생성된 Todo
    """
    from app.domain.todo.service import TodoService

    schedule_service = ScheduleService(session, current_user)
    todo = schedule_service.create_todo_from_schedule(schedule_id, todo_group_id)

    # TodoService를 사용하여 TodoRead DTO로 변환
    todo_service = TodoService(session, current_user)
    return todo_service.to_read_dto(todo)
