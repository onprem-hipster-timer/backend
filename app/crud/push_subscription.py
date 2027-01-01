"""
PushSubscription CRUD 함수

Web Push 구독 데이터 접근 레이어
"""
from uuid import UUID

from sqlmodel import Session, select

from app.models.push_subscription import PushSubscription


def create_subscription(session: Session, subscription: PushSubscription) -> PushSubscription:
    session.add(subscription)
    session.flush()
    return subscription


def get_subscription_for_update(session: Session, subscription_id: UUID) -> PushSubscription | None:
    """ID로 구독을 잠가서 조회"""
    statement = select(PushSubscription).where(PushSubscription.id == subscription_id).with_for_update()
    return session.exec(statement).first()


def get_by_endpoint_for_update(session: Session, endpoint: str) -> PushSubscription | None:
    """endpoint로 구독을 잠가서 조회 (소유자 무관)"""
    statement = select(PushSubscription).where(PushSubscription.endpoint == endpoint).with_for_update()
    return session.exec(statement).first()


def get_owned_by_endpoint(session: Session, endpoint: str, owner_id: str) -> PushSubscription | None:
    """소유자의 구독을 endpoint로 조회"""
    statement = select(PushSubscription).where(
        PushSubscription.endpoint == endpoint,
        PushSubscription.owner_id == owner_id,
    )
    return session.exec(statement).first()


def get_subscriptions(session: Session, owner_id: str) -> list[PushSubscription]:
    """소유자의 모든 구독. 최근에 등록한 것부터"""
    statement = (
        select(PushSubscription)
        .where(PushSubscription.owner_id == owner_id)
        .order_by(PushSubscription.last_seen_at.desc())
    )
    return list(session.exec(statement).all())


def delete_subscription(session: Session, subscription: PushSubscription) -> None:
    session.delete(subscription)
    session.flush()
