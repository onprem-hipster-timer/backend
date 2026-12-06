"""
읽기 세션(get_db)의 READ ONLY 트랜잭션

PostgreSQL에서는 get_db 세션의 트랜잭션이 READ ONLY라 쓰기가 DB에서 실패한다. 같은 풀 연결을 다음에 받는
쓰기 세션(get_db_transactional)은 평소처럼 쓴다. SQLite는 그대로다(요청 끝의 rollback만).
"""
import os
import uuid

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import DBAPIError
from sqlmodel import create_engine

from app.db.session import _session_manager, get_db, get_db_transactional

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "")
TABLE = sa.Table("read_only_session_probe", sa.MetaData(), sa.Column("id", sa.String(36), primary_key=True))


@pytest.fixture
def engine():
    """연결 하나짜리 풀 (읽기 세션과 쓰기 세션이 같은 연결을 차례로 받는다)"""
    if TEST_DATABASE_URL.startswith("postgresql"):
        engine = create_engine(TEST_DATABASE_URL, pool_size=1, max_overflow=0)
    else:
        engine = create_engine("sqlite://", poolclass=sa.pool.StaticPool, connect_args={"check_same_thread": False})
    TABLE.drop(engine, checkfirst=True)
    TABLE.create(engine)
    original = _session_manager.engine
    _session_manager.engine = engine
    try:
        yield engine
    finally:
        _session_manager.engine = original
        TABLE.drop(engine)
        engine.dispose()


def _read_session():
    generator = get_db()
    return generator, next(generator)


def _write_session():
    generator = get_db_transactional(None, read_only=False)
    return generator, next(generator)


def _close(generator):
    with pytest.raises(StopIteration):
        next(generator)


def _insert(session):
    session.execute(TABLE.insert().values(id=str(uuid.uuid4())))
    session.flush()


def _count(engine) -> int:
    with engine.connect() as conn:
        return conn.execute(sa.select(sa.func.count()).select_from(TABLE)).scalar_one()


postgresql_only = pytest.mark.skipif(
    not TEST_DATABASE_URL.startswith("postgresql"), reason="requires PostgreSQL via TEST_DATABASE_URL"
)


@postgresql_only
def test_PostgreSQL에서_읽기_세션으로_쓰면_DB가_거절한다(engine):
    generator, session = _read_session()
    with pytest.raises(DBAPIError, match="read-only transaction"):
        _insert(session)
    generator.close()
    assert _count(engine) == 0


@postgresql_only
def test_PostgreSQL의_읽기_세션은_트랜잭션이_READ_ONLY다(engine):
    generator, session = _read_session()
    assert session.execute(sa.text("SHOW transaction_read_only")).scalar_one() == "on"
    _close(generator)


@postgresql_only
def test_읽기_세션이_커밋한_뒤의_트랜잭션도_READ_ONLY다(engine):
    generator, session = _read_session()
    session.execute(sa.select(1))
    session.commit()
    with pytest.raises(DBAPIError, match="read-only transaction"):
        _insert(session)
    generator.close()


@postgresql_only
def test_PostgreSQL에서_읽기_세션은_행을_잠그지_못한다(engine):
    generator, session = _read_session()
    with pytest.raises(DBAPIError, match="read-only transaction"):
        session.execute(sa.select(TABLE).with_for_update())
    generator.close()


@postgresql_only
def test_읽기_세션이_쓴_연결을_다음에_받은_쓰기_세션은_쓴다(engine):
    generator, session = _read_session()
    session.execute(sa.select(1))
    _close(generator)

    generator, session = _write_session()
    assert session.execute(sa.text("SHOW transaction_read_only")).scalar_one() == "off"
    _insert(session)
    _close(generator)
    assert _count(engine) == 1


def test_쓰기_세션은_커밋한다(engine):
    generator, session = _write_session()
    _insert(session)
    _close(generator)
    assert _count(engine) == 1


def test_읽기_세션으로_읽는다(engine):
    generator, session = _write_session()
    _insert(session)
    _close(generator)

    generator, session = _read_session()
    assert session.execute(sa.select(sa.func.count()).select_from(TABLE)).scalar_one() == 1
    _close(generator)


@pytest.mark.skipif(TEST_DATABASE_URL.startswith("postgresql"), reason="SQLite 동작")
def test_SQLite의_읽기_세션은_쓴_것을_요청_끝에_되돌린다(engine):
    generator, session = _read_session()
    _insert(session)
    _close(generator)
    assert _count(engine) == 0
