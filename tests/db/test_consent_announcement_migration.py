"""다음 약관 예고 기록 consent_announcement를 만드는 마이그레이션

alembic/versions/2026_11_27_1200-39038739a1ae_add_consent_announcement.py
"""

from __future__ import annotations

from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory

from tests.db.conftest import database_url_for, migration_database

PREVIOUS_REVISION = "9d3b480a27c9"
ANNOUNCEMENT_REVISION = "39038739a1ae"
TABLE = "consent_announcement"

ANNOUNCEMENT = sa.text(
    "INSERT INTO consent_announcement"
    " (version, digest, effective_at, url, requires_reconsent, message, first_announced_at)"
    " VALUES (:version, :digest, '2026-12-31 15:00:00', NULL, :reconsent, NULL, '2026-11-27 03:00:00')"
)


@pytest.fixture(params=["sqlite", "postgresql"])
def database_url(request, tmp_path: Path) -> str:
    return database_url_for(request.param, tmp_path / "announcement.db")


def _tables(engine: sa.Engine) -> set[str]:
    return set(sa.inspect(engine).get_table_names())


def _columns(engine: sa.Engine) -> dict[str, tuple[str, bool]]:
    return {c["name"]: (str(c["type"]), c["nullable"]) for c in sa.inspect(engine).get_columns(TABLE)}


def test_upgrade_creates_table_and_downgrade_drops_it(database_url, monkeypatch) -> None:
    with migration_database(monkeypatch, database_url) as (engine, config):
        command.stamp(config, "head")
        command.downgrade(config, PREVIOUS_REVISION)
        assert TABLE not in _tables(engine)

        command.upgrade(config, ANNOUNCEMENT_REVISION)

        assert sa.inspect(engine).get_pk_constraint(TABLE)["constrained_columns"] == ["version", "digest"]
        with engine.begin() as connection:
            connection.execute(ANNOUNCEMENT, {"version": "2027-01-01", "digest": "a", "reconsent": True})
            connection.execute(ANNOUNCEMENT, {"version": "2027-01-01", "digest": "b", "reconsent": False})
            with pytest.raises(sa.exc.IntegrityError):
                with connection.begin_nested():
                    connection.execute(ANNOUNCEMENT, {"version": "2027-01-01", "digest": "a", "reconsent": True})

        command.downgrade(config, PREVIOUS_REVISION)
        assert TABLE not in _tables(engine)

        command.upgrade(config, "head")
        with engine.connect() as connection:
            current = MigrationContext.configure(connection).get_current_revision()
        assert ScriptDirectory.from_config(config).get_heads() == [current]


def test_upgrade_skips_table_create_all_already_made(database_url, monkeypatch) -> None:
    """모델로 만든 DB(테이블 있음)를 이전 리비전으로 표시하고 올려도 실패하지 않는다"""
    with migration_database(monkeypatch, database_url) as (engine, config):
        command.stamp(config, PREVIOUS_REVISION)

        command.upgrade(config, "head")

        assert TABLE in _tables(engine)


def test_migrated_table_matches_model(database_url, monkeypatch) -> None:
    """마이그레이션으로 만든 컬럼과 모델이 만든 컬럼의 타입·NULL 허용이 같다 (시각은 시간대 없는 UTC)"""
    with migration_database(monkeypatch, database_url) as (engine, config):
        modeled = _columns(engine)
        command.stamp(config, "head")
        command.downgrade(config, PREVIOUS_REVISION)
        command.upgrade(config, "head")

        assert _columns(engine) == modeled
        assert not any("WITH TIME ZONE" in type_ for type_, _ in modeled.values())
