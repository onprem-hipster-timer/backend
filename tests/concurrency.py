"""PostgreSQL에서 두 요청이 겹칠 때를 재현하는 도구

run_behind는 앞 요청을 커밋 직전에 멈춰 두고 뒤 요청을 보낸다. 뒤 요청이 앞 요청의 행 잠금을 기다리는지 본 뒤
앞 요청을 놓고, 두 응답을 돌려준다. 요청은 TestClient 호출처럼 응답을 돌려주는 함수다.

SQLite는 행을 잠그지 않으므로 이 도구를 쓰는 모듈은 pytestmark에 POSTGRES_ONLY를 둔다. 이미 지워진 행을 지우거나
바꾸려 하면 나는 SQLAlchemy의 SAWarning도 오류로 본다.
"""
import os
import threading
from concurrent.futures import ThreadPoolExecutor, wait

import pytest
from sqlalchemy import create_engine, event, text
from sqlmodel import Session

DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "")

POSTGRES_ONLY = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not DATABASE_URL.startswith("postgresql"), reason="requires PostgreSQL via TEST_DATABASE_URL for row locks",
    ),
    pytest.mark.filterwarnings("error::sqlalchemy.exc.SAWarning"),
]

# 멈춘 요청 뒤에서 다른 요청이 끝나지 않는지 지켜보는 시간과, 어떤 기다림이든 넘지 않는 시간
HOLD_SECONDS = 1
BOUND_SECONDS = 30


def lock_waiters() -> int:
    """이 DB에서 행 잠금을 기다리는 연결 수"""
    probe = create_engine(DATABASE_URL)
    try:
        with probe.connect() as conn:
            return conn.execute(text(
                "SELECT count(*) FROM pg_stat_activity "
                "WHERE datname = current_database() AND wait_event_type = 'Lock'"
            )).scalar()
    finally:
        probe.dispose()


class _CommitHold:
    """켠 뒤 처음 커밋하는 세션을 커밋 직전에 멈춘다 (SAVEPOINT는 건너뛴다)"""

    def __init__(self):
        self.reached = threading.Event()
        self.released = threading.Event()
        self._armed = threading.Event()

    def arm(self):
        self._armed.set()

    def __call__(self, session):
        if session.in_nested_transaction() or not self._armed.is_set():
            return
        self._armed.clear()
        self.reached.set()
        self.released.wait(BOUND_SECONDS)


def run_behind(held_request, waiting_request):
    """held_request를 커밋 직전에 멈춰 두고 waiting_request가 그 뒤에서 행 잠금을 기다리는지 본 뒤 놓는다.
    (앞 응답, 뒤 응답)"""
    hold = _CommitHold()
    event.listen(Session, "before_commit", hold)
    pool = ThreadPoolExecutor(max_workers=2)
    try:
        hold.arm()
        first = pool.submit(held_request)
        assert hold.reached.wait(BOUND_SECONDS)
        second = pool.submit(waiting_request)
        done, _ = wait([second], timeout=HOLD_SECONDS)
        assert not done
        assert lock_waiters() == 1
    finally:
        hold.released.set()
        pool.shutdown(wait=True)
        event.remove(Session, "before_commit", hold)
    return first.result(), second.result()
