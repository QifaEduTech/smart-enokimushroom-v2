"""Initial schema matching the first Python competition implementation."""
from alembic import op
import sqlalchemy as sa
revision='0001_initial'
down_revision=None
branch_labels=None
depends_on=None

def upgrade():
    op.create_table('app_user',sa.Column('id',sa.Integer(),primary_key=True),sa.Column('username',sa.String(80),nullable=False),sa.Column('password',sa.String(256),nullable=False),sa.Column('role',sa.String(30),nullable=False),sa.UniqueConstraint('username'))
    op.create_table('login_session',sa.Column('id',sa.Integer(),primary_key=True),sa.Column('token_hash',sa.String(64),nullable=False),sa.Column('user_id',sa.Integer(),nullable=False),sa.Column('expires',sa.Double(),nullable=False),sa.UniqueConstraint('token_hash'))
    op.create_table('batch',sa.Column('id',sa.Integer(),primary_key=True),sa.Column('code',sa.String(80),nullable=False),sa.Column('name',sa.String(120),nullable=False),sa.Column('room',sa.String(120),nullable=False),sa.Column('stage',sa.String(40),nullable=False),sa.Column('source',sa.String(20),nullable=False),sa.Column('scenario',sa.String(30),nullable=False),sa.Column('mode',sa.String(20),nullable=False),sa.Column('archived',sa.Boolean(),nullable=False),sa.Column('state',sa.JSON(),nullable=False),sa.UniqueConstraint('code'))
    op.create_table('record',sa.Column('id',sa.Integer(),primary_key=True),sa.Column('kind',sa.String(32),nullable=False),sa.Column('batch_id',sa.Integer(),nullable=True),sa.Column('key',sa.String(190),nullable=True),sa.Column('at',sa.Float(),nullable=False),sa.Column('data',sa.JSON(),nullable=False),sa.UniqueConstraint('key'))
    op.create_index('ix_record_kind','record',['kind']);op.create_index('ix_record_batch_id','record',['batch_id']);op.create_index('ix_record_at','record',['at']);op.create_index('ix_record_batch_kind_at','record',['batch_id','kind','at'])

def downgrade():
    raise RuntimeError('Destructive schema downgrade is not automated. Restore a verified backup to a new database.')
