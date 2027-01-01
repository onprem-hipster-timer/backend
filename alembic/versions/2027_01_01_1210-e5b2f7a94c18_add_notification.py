"""add notification

알림 장부 notification((owner_id, dedupe_key)마다 한 행)을 만든다. 앱 시작의 create_all이 먼저 만들었으면
건너뛴다. downgrade는 테이블을 지운다.

회귀 테스트: tests/db/test_notification_migration.py

Revision ID: e5b2f7a94c18
Revises: 7c1e5a9d3b60
Create Date: 2027-01-01 12:10:00.000000+09:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel


# revision identifiers, used by Alembic.
revision: str = 'e5b2f7a94c18'
down_revision: Union[str, None] = '7c1e5a9d3b60'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if 'notification' in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        'notification',
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('owner_id', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('kind', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('dedupe_key', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('resource_id', sa.Uuid(), nullable=True),
        sa.Column('due_at', sa.DateTime(), nullable=False),
        sa.Column('retry_at', sa.DateTime(), nullable=True),
        sa.Column('expires_at', sa.DateTime(), nullable=False),
        sa.Column('status', sa.Enum('pending', 'sending', 'sent', 'skipped', 'failed',
                                    name='notificationstatus', native_enum=False), nullable=False),
        sa.Column('payload', sa.JSON(), nullable=True),
        sa.Column('attempts', sa.Integer(), nullable=False),
        sa.Column('claimed_at', sa.DateTime(), nullable=True),
        sa.Column('sent_at', sa.DateTime(), nullable=True),
        sa.Column('last_error', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('owner_id', 'dedupe_key', name='uq_notification_owner_dedupe_key'),
    )
    op.create_index(op.f('ix_notification_id'), 'notification', ['id'], unique=False)
    op.create_index('ix_notification_status_due_at', 'notification', ['status', 'due_at'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_notification_status_due_at', table_name='notification')
    op.drop_index(op.f('ix_notification_id'), table_name='notification')
    op.drop_table('notification')
