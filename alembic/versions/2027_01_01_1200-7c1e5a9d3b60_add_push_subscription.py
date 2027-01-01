"""add push_subscription

브라우저가 만든 Web Push 구독 push_subscription(endpoint마다 한 행)을 만든다. 앱 시작의 create_all이
먼저 만들었으면 건너뛴다. downgrade는 테이블을 지운다.

회귀 테스트: tests/db/test_push_subscription_migration.py

Revision ID: 7c1e5a9d3b60
Revises: 322be7808d56
Create Date: 2027-01-01 12:00:00.000000+09:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel


# revision identifiers, used by Alembic.
revision: str = '7c1e5a9d3b60'
down_revision: Union[str, None] = '322be7808d56'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if 'push_subscription' in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        'push_subscription',
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('owner_id', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('endpoint', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('p256dh', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('auth', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('vapid_key_id', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('locale', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('timezone', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('user_agent', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('last_seen_at', sa.DateTime(), nullable=False),
        sa.Column('last_success_at', sa.DateTime(), nullable=True),
        sa.Column('failure_count', sa.Integer(), nullable=False),
        sa.Column('first_failure_at', sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_push_subscription_id'), 'push_subscription', ['id'], unique=False)
    op.create_index(op.f('ix_push_subscription_owner_id'), 'push_subscription', ['owner_id'], unique=False)
    op.create_index(op.f('ix_push_subscription_endpoint'), 'push_subscription', ['endpoint'], unique=True)


def downgrade() -> None:
    op.drop_index(op.f('ix_push_subscription_endpoint'), table_name='push_subscription')
    op.drop_index(op.f('ix_push_subscription_owner_id'), table_name='push_subscription')
    op.drop_index(op.f('ix_push_subscription_id'), table_name='push_subscription')
    op.drop_table('push_subscription')
