"""Web Push 구독 push_subscription을 만드는 마이그레이션

alembic/versions/2027_01_01_1200-7c1e5a9d3b60_add_push_subscription.py
"""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory

from tests.db.conftest import database_url_for, migration_database

PREVIOUS_REVISION = "322be7808d56"
TABLE = "push_subscription"

INSERT = sa.text(
    "INSERT INTO push_subscription (id, created_at, updated_at, owner_id, endpoint, p256dh, auth, vapid_key_id,"
    " locale, timezone, last_seen_at, failure_count)"
    " VALUES (:id, '2027-01-01 03:00:00', '2027-01-01 03:00:00', :owner_id, :endpoint, 'p', 'a', 'k',"
    " 'ko-KR', 'Asia/Seoul', '2027-01-01 03:00:00', 0)"
)


@pytest.fixture(params=["sqlite", "postgresql"])
def database_url(request, tmp_path: Path) -> str:
    return database_url_for(request.param, tmp_path / "push_subscription.db")


def _tables(engine: sa.Engine) -> set[str]:
    return set(sa.inspect(engine).get_table_names())


def _columns(engine: sa.Engine) -> dict[str, tuple[str, bool]]:
    return {c["name"]: (str(c["type"]), c["nullable"]) for c in sa.inspect(engine).get_columns(TABLE)}


def _indexes(engine: sa.Engine) -> dict[str, tuple[list[str], bool]]:
    return {i["name"]: (i["column_names"], bool(i["unique"])) for i in sa.inspect(engine).get_indexes(TABLE)}


def test_upgrade하면_테이블이_생기고_같은_endpoint는_한_행만_받고_downgrade하면_지운다(database_url, monkeypatch) -> None:
    with migration_database(monkeypatch, database_url) as (engine, config):
        command.stamp(config, "head")
        command.downgrade(config, PREVIOUS_REVISION)
        assert TABLE not in _tables(engine)

        command.upgrade(config, "head")

        with engine.begin() as connection:
            connection.execute(INSERT, {"id": uuid4().hex, "owner_id": "a", "endpoint": "https://push/1"})
            connection.execute(INSERT, {"id": uuid4().hex, "owner_id": "a", "endpoint": "https://push/2"})
            with pytest.raises(sa.exc.IntegrityError):
                with connection.begin_nested():
                    connection.execute(INSERT, {"id": uuid4().hex, "owner_id": "b", "endpoint": "https://push/1"})
        with engine.connect() as connection:
            current = MigrationContext.configure(connection).get_current_revision()
        assert ScriptDirectory.from_config(config).get_heads() == [current]

        command.downgrade(config, PREVIOUS_REVISION)
        assert TABLE not in _tables(engine)


def test_create_all이_먼저_만든_DB를_올려도_실패하지_않는다(database_url, monkeypatch) -> None:
    with migration_database(monkeypatch, database_url) as (engine, config):
        command.stamp(config, PREVIOUS_REVISION)

        command.upgrade(config, "head")

        assert TABLE in _tables(engine)


def test_마이그레이션으로_만든_테이블이_모델로_만든_테이블과_같다(database_url, monkeypatch) -> None:
    with migration_database(monkeypatch, database_url) as (engine, config):
        modeled = _columns(engine), _indexes(engine)
        command.stamp(config, "head")
        command.downgrade(config, PREVIOUS_REVISION)
        command.upgrade(config, "head")

        assert (_columns(engine), _indexes(engine)) == modeled
