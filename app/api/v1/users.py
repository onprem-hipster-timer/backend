"""
Users Router

본인 표시 프로필 조회 API.

친구 추가는 검색이 아니라 **친구코드**로 한다(열거 표면 제거). 사용자는 여기서
자기 `friend_code`를 받아 친추 URL 등으로 공유하고, 상대는 그 코드로 친구 요청을
보낸다(POST /v1/friends/requests). 타인 프로필을 검색/조회하는 엔드포인트는 없다.

회원 탈퇴: 신청하면 휴면이 되어 다른 사용자에게 보이지 않고, 이 라우터의 조회·탈퇴 신청·취소 외
인증 요청은 403이다(app/core/auth/dependencies.py). ACCOUNT_DELETION_GRACE_DAYS가 지나면
POST /internal/accounts/purge가 파기한다. 테스트: tests/test_account_deletion_e2e.py
"""
from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response, status
from sqlmodel import Session

from app.core import kratos_admin
from app.core.audit import log_account_access
from app.core.auth import CurrentUser, get_current_user
from app.db.session import CommittingSession, get_db_transactional
from app.domain.consent.schema.dto import ConsentCreate, ConsentNoticeSeenCreate
from app.domain.consent.service import current_consent, member_notice, required_version
from app.domain.user.model import UserProfile
from app.domain.user.schema.dto import MyProfileRead
from app.domain.user.service import UserProfileService, deletion_scheduled_at

router = APIRouter(prefix="/users", tags=["Users"])


@router.get("/me", response_model=MyProfileRead)
async def get_my_profile(
        session: Session = Depends(get_db_transactional),
        current_user: CurrentUser = Depends(get_current_user),
):
    """
    본인 표시 프로필 조회 (없으면 토큰 클레임으로 생성).

    `friend_code`를 공유하면 상대가 그 코드로 친구 요청을 보낼 수 있다.
    """
    profile = UserProfileService(session, current_user).sync_from_current_user()
    return _to_read(session, profile)


@router.put("/me/consent", response_model=MyProfileRead)
async def put_my_consent(
        data: ConsentCreate,
        session: Session = Depends(get_db_transactional),
        current_user: CurrentUser = Depends(get_current_user),
):
    """
    만 14세 이상 확인, 이용약관, 개인정보처리방침 동의 기록. 사용성 분석 동의(`analytics`)는 선택이다.

    `version`은 응답 전에 받은 현재 약관 시행일이어야 한다(다르면 409).
    같은 버전에 다시 보내면 `analytics`만 바꾼다(빠졌거나 null이거나 저장된 값과 같으면 그대로).
    """
    profile = UserProfileService(session, current_user).record_consent(data)
    return _to_read(session, profile)


@router.put("/me/consent-notice", status_code=status.HTTP_204_NO_CONTENT)
async def put_my_consent_notice(
        data: ConsentNoticeSeenCreate,
        session: Session = Depends(get_db_transactional),
        current_user: CurrentUser = Depends(get_current_user),
) -> Response:
    """
    다음 약관 예고(`consent_notice`)를 확인한 기록. 지금의 예고 내용을 처음 확인한 시각을 남기고(프로필의
    `consent_notice.seen_at`), 다시 보내도 바꾸지 않는다. 같은 버전의 예고 내용이 바뀌면 다시 확인할 수 있다.

    `version`은 프로필 응답의 `consent_notice.version`이어야 한다(다르거나 예고가 없으면 409).
    """
    UserProfileService(session, current_user).record_notice_seen(data)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/me/deletion", response_model=MyProfileRead)
async def request_my_deletion(
        request: Request,
        background_tasks: BackgroundTasks,
        session: Session = CommittingSession,
        current_user: CurrentUser = Depends(get_current_user),
):
    """
    회원 탈퇴 신청. 계정이 휴면이 되고 `deletion_scheduled_at` 뒤 파기된다.

    다시 보내도 처음 신청 시각을 유지한다. 새로 신청하면 커밋 뒤 모든 기기의 로그인 세션을 끊는다.
    """
    profile, requested = UserProfileService(session, current_user).request_deletion()
    if requested:
        background_tasks.add_task(_after_deletion_requested, current_user.sub, _client_ip(request))
    return _to_read(session, profile)


@router.delete("/me/deletion", response_model=MyProfileRead)
async def cancel_my_deletion(
        request: Request,
        background_tasks: BackgroundTasks,
        session: Session = CommittingSession,
        current_user: CurrentUser = Depends(get_current_user),
):
    """회원 탈퇴 신청 취소. 신청하지 않았으면 아무것도 바꾸지 않는다."""
    profile, cancelled = UserProfileService(session, current_user).cancel_deletion()
    if cancelled:
        background_tasks.add_task(log_account_access, "deletion_cancelled", current_user.sub, _client_ip(request))
    return _to_read(session, profile)


async def _after_deletion_requested(sub: str, ip: str | None) -> None:
    log_account_access("deletion_requested", sub, ip)
    await kratos_admin.revoke_sessions(sub)


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _to_read(session: Session, profile: UserProfile) -> MyProfileRead:
    consent = current_consent(session, profile.sub)
    return MyProfileRead(
        id=profile.sub,
        display_name=profile.display_name,
        avatar_url=profile.avatar_url,
        friend_code=profile.friend_code,
        consent_version=required_version(),
        consent_required=consent is None,
        deletion_requested_at=profile.deletion_requested_at,
        deletion_scheduled_at=deletion_scheduled_at(profile),
        analytics_consent=consent.analytics if consent else None,
        analytics_consent_updated_at=consent.analytics_updated_at if consent else None,
        consent_notice=member_notice(session, profile.sub),
    )
