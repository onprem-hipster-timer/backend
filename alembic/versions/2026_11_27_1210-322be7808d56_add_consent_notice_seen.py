"""add consent_notice_seen

회원이 다음 약관 예고를 확인한 기록 consent_notice_seen((sub, version, digest)마다 한 행)을 만든다. digest는
consent_announcement.digest(확인한 예고 내용)다. 앱 시작의 create_all이
먼저 만들었으면 건너뛴다. downgrade는 테이블을 지운다.

회귀 테스트: tests/db/test_consent_notice_seen_migration.py

Revision ID: 322be7808d56
Revises: 39038739a1ae
Create Date: 2026-11-27 12:10:00.000000+09:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel


# revision identifiers, used by Alembic.
revision: str = '322be7808d56'
down_revision: Union[str, None] = '39038739a1ae'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if 'consent_notice_seen' in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        'consent_notice_seen',
        sa.Column('sub', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('version', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('digest', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('first_seen_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('sub', 'version', 'digest'),
    )


def downgrade() -> None:
    op.drop_table('consent_notice_seen')
