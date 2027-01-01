"""알림 테스트가 함께 쓰는 DB, 구독, 장부 조회"""
from datetime import datetime, timedelta

import pytest
from sqlmodel import Session, SQLModel, select

from app.db.session import _session_manager
from app.domain.notification.service import schedule
from app.models.notification import Notification, NotificationKind
from app.models.push_subscription import PushSubscription
from tests.conftest import _create_test_engine
from tests.webpush.helpers import turn_push_on

NOW = datetime(2027, 1, 1, 12, 0)
HOUR = timedelta(hours=1)


class Ledger:
    """커밋하는 세션으로 장부와 구독을 다룬다"""

    def session(self) -> Session:
        return Session(_session_manager.engine, expire_on_commit=False)

    def subscribe(self, owner_id: str, *names: str) -> None:
        with self.session() as session:
            for name in names:
                session.add(PushSubscription(
                    owner_id=owner_id, endpoint=f"https://push.example.com/{name}", p256dh="p", auth="a",
                    vapid_key_id="k", locale="ko-KR", timezone="Asia/Seoul",
                ))
            session.commit()

    def schedule(
            self, key: str, due_at: datetime = NOW, *, owner_id: str = "user-a", expires_at: datetime | None = None,
            kind: NotificationKind = NotificationKind.FRIEND_REQUEST, **values,
    ) -> None:
        with self.session() as session:
            schedule(
                session, owner_id=owner_id, kind=kind, dedupe_key=key, due_at=due_at,
                expires_at=expires_at or due_at + 24 * HOUR, **values,
            )
            session.commit()

    def row(self, key: str) -> Notification | None:
        with self.session() as session:
            return session.exec(select(Notification).where(Notification.dedupe_key == key)).one_or_none()

    def change(self, key: str, **values) -> None:
        with self.session() as session:
            session.exec(select(Notification).where(Notification.dedupe_key == key)).one().sqlmodel_update(values)
            session.commit()


@pytest.fixture
def ledger(monkeypatch):
    turn_push_on(monkeypatch)
    engine = _create_test_engine()
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr(_session_manager, "engine", engine)
    yield Ledger()
    SQLModel.metadata.drop_all(engine)
    engine.dispose()
