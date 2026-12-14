# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
#
# Copyright (c) 2026 Hipster Timer Project Contributors

import logging
from contextlib import asynccontextmanager, contextmanager
from typing import AsyncGenerator, Generator
from urllib.parse import urlparse

from fastapi import Depends
from sqlalchemy import event
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlmodel import SQLModel, create_engine, Session
from starlette.requests import HTTPConnection

from app.core.config import settings

logger = logging.getLogger(__name__)


def sqlstate(error: DBAPIError) -> str | None:
    """PostgreSQL 드라이버가 제공하는 SQLSTATE를 읽는다."""
    return getattr(error.orig, "sqlstate", None) or getattr(error.orig, "pgcode", None)


def _is_sqlite() -> bool:
    """SQLite 데이터베이스 여부 확인"""
    return settings.DATABASE_URL.startswith("sqlite")


def _is_postgresql() -> bool:
    """PostgreSQL 데이터베이스 여부 확인"""
    return settings.DATABASE_URL.startswith("postgresql")


# 세션이 연결을 받을 때마다 적용한다. 연결이 풀로 돌아가면 SQLAlchemy가 되돌린다. postgresql 밖의 dialect는 이 옵션을 보지 않는다
_READ_ONLY_EXECUTION_OPTIONS = {"postgresql_readonly": True}


class SessionManager:
    """세션 관리자 - Context Manager 패턴"""

    def __init__(self):
        self.engine = None
        self._init_engine()

    def _init_engine(self):
        """엔진 초기화 - DB 타입에 따라 최적화된 설정 적용"""
        if _is_sqlite():
            self._init_sqlite_engine()
        elif _is_postgresql():
            self._init_postgresql_engine()
        else:
            # 기타 DB: 기본 설정으로 생성
            self._init_default_engine()

    def _init_sqlite_engine(self):
        """SQLite 엔진 초기화"""
        connect_args = {"check_same_thread": False}

        self.engine = create_engine(
            settings.DATABASE_URL,
            echo=settings.DEBUG,
            connect_args=connect_args,
        )

        # SQLite 외래 키 제약 조건 활성화 (각 연결마다)
        @event.listens_for(self.engine, "connect")
        def set_sqlite_pragma(dbapi_conn, connection_record):
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        logger.info("✅ SQLite engine initialized")

    def _init_postgresql_engine(self):
        """PostgreSQL 엔진 초기화 - 프로덕션 최적화 설정"""
        self.engine = create_engine(
            settings.DATABASE_URL,
            echo=settings.DEBUG,
            pool_size=settings.POOL_SIZE,
            max_overflow=settings.MAX_OVERFLOW,
            pool_pre_ping=settings.DB_POOL_PRE_PING,  # 연결 유효성 검사
            pool_recycle=settings.DB_POOL_RECYCLE,  # 연결 재활용 시간
        )

        logger.info("✅ PostgreSQL engine initialized (pool_size=%d, pool_pre_ping=%s)",
                    settings.POOL_SIZE, settings.DB_POOL_PRE_PING)

    def _init_default_engine(self):
        """기본 엔진 초기화 (기타 DB)"""
        self.engine = create_engine(
            settings.DATABASE_URL,
            echo=settings.DEBUG,
            pool_size=settings.POOL_SIZE,
            max_overflow=settings.MAX_OVERFLOW,
            pool_pre_ping=settings.DB_POOL_PRE_PING,
            pool_recycle=settings.DB_POOL_RECYCLE,
        )

        logger.info("✅ Database engine initialized: %s", settings.DATABASE_URL.split("://")[0])

    @contextmanager
    def get_session(self, read_only: bool = False):
        """
        Context Manager를 통한 세션 관리
        - with 블록 종료 시 자동 close
        - read_only면 PostgreSQL에서 세션의 모든 트랜잭션을 READ ONLY로 연다 (SQLite는 그대로)
        """
        execution_options = _READ_ONLY_EXECUTION_OPTIONS if read_only else {}
        with Session(self.engine, execution_options=execution_options) as session:
            yield session

    def init_db(self):
        """데이터베이스 초기화"""
        SQLModel.metadata.create_all(self.engine)


# 전역 인스턴스
_session_manager = SessionManager()


def init_db():
    """데이터베이스 초기화 (main.py에서 호출)"""
    _session_manager.init_db()


def get_db() -> Generator[Session, None, None]:
    """
    읽기 전용 세션 (commit 없음)
    - GET 요청 등 읽기 작업에 사용
    - PostgreSQL에서는 트랜잭션을 READ ONLY로 열어 쓰기가 DB에서 실패한다 (SQLite는 요청 끝의 rollback만)
    - FastAPI가 자동으로 세션 close 처리

    테스트: tests/db/test_read_only_session.py
    """
    from app.shared.uow import clear_events

    with _session_manager.get_session(read_only=True) as session:
        try:
            yield session
        except Exception:
            session.rollback()
            raise
        finally:
            if session.new or session.dirty or session.deleted:
                logger.warning(
                    "Read-only session rolled back with pending changes. "
                    "new=%d dirty=%d deleted=%d",
                    len(session.new),
                    len(session.dirty),
                    len(session.deleted),
                )
            session.rollback()
            # session.info는 트랜잭션 aware가 아님 → rollback 경계에서 clear
            clear_events(session)


async def require_write_permission(connection: HTTPConnection) -> None:
    """쓰기 세션을 내주기 전의 권한 확인. GET이 아닌 MCP 도구 호출은 그 도구의 scope가 있는 토큰의 사용자만 통과한다
    (app/core/auth/mcp.py)

    테스트: tests/core/test_auth_mcp.py, tests/mcp/test_permissions.py
    """
    # 지연 import: app.core.auth.dependencies가 이 모듈을 import하므로 순환 회피
    from app.core.auth.mcp import require_mcp_write_scope

    await require_mcp_write_scope(connection)


def read_only_request(connection: HTTPConnection) -> bool:
    """MCP 읽기 도구의 호출이면 True (app/core/auth/mcp.py is_mcp_read_call)"""
    from app.core.auth.mcp import is_mcp_read_call

    return is_mcp_read_call(connection)


def get_db_transactional(
        _: None = Depends(require_write_permission),
        read_only: bool = Depends(read_only_request),
) -> Generator[Session, None, None]:
    """
    트랜잭션 자동 관리 세션
    - POST/PUT/DELETE 등 쓰기 작업에 사용
    - 세션을 열기 전에 require_write_permission을 거친다 (get_db_committing도 이 세션을 쓰므로 함께 거친다)
    - MCP 읽기 도구의 호출은 읽기 세션(get_db)을 받는다. 읽기 scope 토큰으로는 DB가 바뀌지 않는다
    - 함수 종료 성공: 미처리 도메인 이벤트 dispatch(안전망) 후 commit 자동
    - 예외 발생: rollback 자동 + 이벤트 큐 clear
    """
    from app.shared.uow import clear_events, commit_with_events

    if read_only:
        yield from get_db()
        return

    with _session_manager.get_session() as session:
        try:
            yield session
            commit_with_events(session)
        except Exception:
            session.rollback()
            # session.info는 트랜잭션 aware가 아님 → rollback 경계에서 clear
            clear_events(session)
            raise


def get_db_committing(
        session: Session = Depends(get_db_transactional),
) -> Generator[Session, None, None]:
    """
    응답 전에 커밋하는 쓰기 세션 — 라우트에서 `session: Session = CommittingSession`으로 쓴다

    - 세션은 get_db_transactional이 만든 요청 세션 그대로다 (get_current_user_synced와 공유)
    - scope="function"이면 엔드포인트가 반환한 직후, 응답을 보내기 전에 커밋한다.
      응답을 받은 클라이언트가 곧바로 조회해도 변경이 보이고, 커밋 후 큐
      (app/shared/uow.py, 실시간 push)도 응답 전에 처리된다
    - 예외가 나면 커밋하지 않는다. rollback은 get_db_transactional이 한다
    - get_db_transactional 자체에 scope="function"을 주면 캐시 키가 달라져 세션이 둘로 나뉜다

    테스트: tests/db/test_get_db_committing.py
    """
    from app.shared.uow import commit_with_events

    yield session
    commit_with_events(session)


CommittingSession = Depends(get_db_committing, scope="function")  # NOSONAR python:S930 FastAPI 0.142의 scope 인자


# ============ 비동기 세션 (제한적 사용) ============

def _get_async_database_url() -> str:
    """
    동기 DATABASE_URL을 비동기 URL로 변환
    
    SQLite: sqlite:/// -> sqlite+aiosqlite:///
    PostgreSQL: postgresql:// -> postgresql+asyncpg://
    Oracle: oracle:// -> oracle+oracledb://
    """
    url = settings.DATABASE_URL

    # SQLite인 경우
    if url.startswith("sqlite:///"):
        return url.replace("sqlite:///", "sqlite+aiosqlite:///", 1)

    # PostgreSQL인 경우
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+asyncpg://", 1)

    # Oracle인 경우
    if url.startswith("oracle://"):
        return url.replace("oracle://", "oracle+oracledb://", 1)

    # 이미 비동기 URL인 경우 그대로 반환
    if "+" in urlparse(url).scheme:
        return url

    logger.warning(f"Unknown database URL format: {url}, using as-is")
    return url


def _create_async_engine():
    """비동기 엔진 생성 - DB 타입에 따라 최적화된 설정 적용"""
    async_url = _get_async_database_url()

    if _is_sqlite():
        # SQLite: connect_args 필요, pool 설정 불필요
        return create_async_engine(
            async_url,
            echo=settings.DEBUG,
            connect_args={"check_same_thread": False},
        )
    elif _is_postgresql():
        # PostgreSQL: 프로덕션 최적화 설정
        return create_async_engine(
            async_url,
            echo=settings.DEBUG,
            pool_size=settings.POOL_SIZE,
            max_overflow=settings.MAX_OVERFLOW,
            pool_pre_ping=settings.DB_POOL_PRE_PING,
            pool_recycle=settings.DB_POOL_RECYCLE,
        )
    else:
        # 기타 DB: 기본 설정
        return create_async_engine(
            async_url,
            echo=settings.DEBUG,
            pool_size=settings.POOL_SIZE,
            max_overflow=settings.MAX_OVERFLOW,
            pool_pre_ping=settings.DB_POOL_PRE_PING,
            pool_recycle=settings.DB_POOL_RECYCLE,
        )


# 비동기 엔진 생성
async_engine = _create_async_engine()

# 비동기 Session factory
async_session_maker = async_sessionmaker(
    async_engine, class_=AsyncSession, expire_on_commit=False
)


@asynccontextmanager
async def get_async_db() -> AsyncGenerator[AsyncSession, None]:
    """
    비동기 트랜잭션 자동 관리 세션
    - Background tasks 등에서 사용
    - 함수 종료 성공: commit 자동
    - 예외 발생: rollback 자동
    - 도메인 이벤트 drain/clear가 없다 — 이 세션에서 collect_event 금지
      (docs/development/domain-events.ko.md §4.5)
    """
    async with async_session_maker() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def init_db_async() -> None:
    """
    비동기 DB 테이블 자동 생성
    
    startup 시 호출되어 모든 SQLModel 테이블 생성
    """
    async with async_engine.begin() as conn:
        # 모든 모델 import (테이블 메타데이터 등록)
        from app.models.holiday import HolidayModel, HolidayHashModel  # noqa: F401

        # 테이블 생성
        await conn.run_sync(SQLModel.metadata.create_all)
        logger.info("✅ Database tables initialized (async)")
