"""add consent_announcement

다음 약관 예고 기록 consent_announcement((version, digest)마다 한 행)를 만든다. 앱 시작의 create_all이 먼저 만들었으면
건너뛴다. downgrade는 테이블을 지운다.

회귀 테스트: tests/db/test_consent_announcement_migration.py

Revision ID: 39038739a1ae
Revises: 9d3b480a27c9
Create Date: 2026-11-27 12:00:00.000000+09:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel


# revision identifiers, used by Alembic.
revision: str = '39038739a1ae'
down_revision: Union[str, None] = '9d3b480a27c9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if 'consent_announcement' in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        'consent_announcement',
        sa.Column('version', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('digest', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('effective_at', sa.DateTime(), nullable=False),
        sa.Column('url', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('requires_reconsent', sa.Boolean(), nullable=False),
        sa.Column('message', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('first_announced_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('version', 'digest'),
    )


def downgrade() -> None:
    op.drop_table('consent_announcement')
