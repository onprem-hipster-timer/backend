"""
Push Router

Web Push 구독 API. 회원만 쓴다(게스트 토큰은 403).
앱은 열 때마다 구독을 다시 등록하고, 로그아웃할 때 지운다.
"""
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Response, status
from sqlmodel import Session

import app.core.config as app_config
from app.core.auth import CurrentUser, get_current_user
from app.db.session import CommittingSession
from app.domain.push.dependencies import get_push_sender, require_push_enabled
from app.domain.push.schema.dto import (
    PushConfigRead,
    PushSubscriptionDelete,
    PushSubscriptionUpsert,
    PushTestRead,
    PushTestResult,
)
from app.domain.push.service import PushService
from app.webpush.sender import PushSender

router = APIRouter(prefix="/push", tags=["Push"])


@router.get("/config", response_model=PushConfigRead)
async def get_push_config():
    """푸시를 쓸 수 있는지와 구독할 때 쓰는 VAPID 공개 키. VAPID 설정이 없으면 `enabled`가 `false`입니다."""
    settings = app_config.settings
    return PushConfigRead(
        enabled=settings.push_enabled,
        vapid_public_key=settings.VAPID_PUBLIC_KEY if settings.push_enabled else None,
    )


@router.put(
    "/subscriptions",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_push_enabled)],
)
async def put_push_subscription(
        data: PushSubscriptionUpsert,
        user_agent: Annotated[str | None, Header()] = None,
        session: Session = CommittingSession,
        current_user: CurrentUser = Depends(get_current_user),
) -> Response:
    """
    구독 등록. 같은 `endpoint`가 이미 있으면 내용을 바꾸고 소유자를 현재 사용자로 둡니다.

    `endpoint`는 허용한 푸시 서버(`PUSH_ENDPOINT_ALLOWED_HOSTS`)의 https 주소여야 합니다(아니면 422).
    사용자의 구독이 `PUSH_SUBSCRIPTION_LIMIT`를 넘으면 가장 오래 등록되지 않은 구독부터 지웁니다.
    """
    PushService(session, current_user).register(data, user_agent)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/subscriptions", status_code=status.HTTP_204_NO_CONTENT)
async def delete_push_subscription(
        data: PushSubscriptionDelete,
        session: Session = CommittingSession,
        current_user: CurrentUser = Depends(get_current_user),
) -> Response:
    """구독 삭제. 그 `endpoint`의 내 구독이 없으면 404입니다."""
    PushService(session, current_user).unregister(data.endpoint)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/test", response_model=PushTestRead)
def send_test_push(
        session: Session = CommittingSession,
        current_user: CurrentUser = Depends(get_current_user),
        sender: PushSender = Depends(get_push_sender),
):
    """
    내 모든 구독으로 시험 알림을 보냅니다.

    `results`는 구독마다 하나입니다. `outcome`은 `ok`(푸시 서버가 접수함), `gone`(구독이 없어져 지움),
    `retry`(일시 오류), `rejected`(푸시 서버가 거절했거나 보낼 수 없는 구독)입니다.
    """
    results = PushService(session, current_user).send_test(sender)
    return PushTestRead(results=[PushTestResult(outcome=r.outcome, status=r.status) for r in results])
