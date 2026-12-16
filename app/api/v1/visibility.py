"""
Visibility Router

리소스 접근권한 설정 REST API 엔드포인트
모든 도메인(todo, schedule, timer, meeting)의 접근권한을 중앙에서 관리합니다.
"""
from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlmodel import Session

from app.core.auth import CurrentUser, get_current_user
from app.db.session import get_db_transactional
from app.domain.visibility.enums import ResourceType
from app.domain.visibility.exceptions import VisibilityNotFoundError
from app.domain.visibility.schema.dto import VisibilityPatch, VisibilityUpdate, VisibilityRead
from app.domain.visibility.service import VisibilityService
from app.models.meeting import Meeting
from app.models.schedule import Schedule
from app.models.timer import TimerSession
from app.models.todo import Todo

router = APIRouter(prefix="/visibility", tags=["Visibility"])

_RESOURCE_MODELS = {
    ResourceType.TODO: Todo,
    ResourceType.SCHEDULE: Schedule,
    ResourceType.TIMER: TimerSession,
    ResourceType.MEETING: Meeting,
}


def _require_resource_owner(
        session: Session,
        resource_type: ResourceType,
        resource_id: UUID,
        current_user: CurrentUser,
        for_update: bool = False,
) -> None:
    """리소스 소유권 검증. 리소스가 없거나 소유자가 아니면 VisibilityNotFoundError 발생.

    for_update=True면 리소스 행을 트랜잭션 끝까지 잠근다(FOR NO KEY UPDATE, SQLite에서는 무시). 같은 리소스의 공개 범위
    쓰기와 리소스 삭제는 차례로 일어나고, 기다리는 동안 리소스가 지워졌으면 VisibilityNotFoundError다.
    """
    resource = session.get(
        _RESOURCE_MODELS[resource_type],
        resource_id,
        with_for_update={"key_share": True} if for_update else None,
        populate_existing=for_update,
    )
    if not resource or resource.owner_id != current_user.sub:
        raise VisibilityNotFoundError()


@router.put(
    "/{resource_type}/{resource_id}",
    response_model=VisibilityRead,
    status_code=status.HTTP_200_OK,
)
async def set_visibility(
        resource_type: ResourceType,
        resource_id: UUID,
        data: VisibilityUpdate,
        session: Session = Depends(get_db_transactional),
        current_user: CurrentUser = Depends(get_current_user),
):
    """
    리소스 접근권한 설정/업데이트

    소유자만 접근권한을 설정할 수 있습니다.
    """
    _require_resource_owner(session, resource_type, resource_id, current_user, for_update=True)

    service = VisibilityService(session, current_user)
    service.set_visibility(
        resource_type=resource_type,
        resource_id=resource_id,
        level=data.level,
        allowed_user_ids=data.allowed_user_ids,
        allowed_emails=data.allowed_emails,
        allowed_domains=data.allowed_domains,
    )

    return service.get_visibility(resource_type, resource_id)


@router.patch(
    "/{resource_type}/{resource_id}",
    response_model=VisibilityRead,
    status_code=status.HTTP_200_OK,
)
async def patch_visibility(
        resource_type: ResourceType,
        resource_id: UUID,
        data: VisibilityPatch,
        session: Session = Depends(get_db_transactional),
        current_user: CurrentUser = Depends(get_current_user),
):
    """
    리소스 접근권한 부분 변경

    소유자만 바꿀 수 있습니다. 준 필드만 바꾸고, add_*·remove_*는 지금 허용 목록에 더하고 뺍니다.
    레벨을 다른 레벨로 바꾸면 이전 레벨의 허용 목록은 지워집니다.
    """
    _require_resource_owner(session, resource_type, resource_id, current_user, for_update=True)

    service = VisibilityService(session, current_user)
    service.patch_visibility(resource_type, resource_id, data)

    return service.get_visibility(resource_type, resource_id)


@router.get(
    "/{resource_type}/{resource_id}",
    response_model=VisibilityRead,
)
async def get_visibility(
        resource_type: ResourceType,
        resource_id: UUID,
        session: Session = Depends(get_db_transactional),
        current_user: CurrentUser = Depends(get_current_user),
):
    """
    리소스 접근권한 설정 조회

    소유자만 접근권한 설정을 조회할 수 있습니다.
    """
    _require_resource_owner(session, resource_type, resource_id, current_user)

    service = VisibilityService(session, current_user)
    visibility = service.get_visibility(resource_type, resource_id)
    if not visibility:
        raise VisibilityNotFoundError()

    return visibility


@router.delete(
    "/{resource_type}/{resource_id}",
    status_code=status.HTTP_200_OK,
)
async def delete_visibility(
        resource_type: ResourceType,
        resource_id: UUID,
        session: Session = Depends(get_db_transactional),
        current_user: CurrentUser = Depends(get_current_user),
):
    """
    리소스 접근권한 설정 삭제 (PRIVATE으로 복귀)

    소유자만 접근권한을 삭제할 수 있습니다.
    """
    _require_resource_owner(session, resource_type, resource_id, current_user, for_update=True)

    service = VisibilityService(session, current_user)
    service.delete_visibility(resource_type, resource_id)
    return {"ok": True}
