"""Preserve epoch-second precision for freshness, ordering and reports."""
from alembic import op
import sqlalchemy as sa
revision='0002_epoch_double'
down_revision='0001_initial'
branch_labels=None
depends_on=None

def upgrade():
    if op.get_bind().dialect.name=='mysql':
        op.alter_column('record','at',existing_type=sa.Float(),type_=sa.Double(),existing_nullable=False)
        op.execute("UPDATE record SET `at`=CAST(JSON_UNQUOTE(JSON_EXTRACT(data,'$.captured_at')) AS DOUBLE) WHERE kind='telemetry' AND JSON_TYPE(JSON_EXTRACT(data,'$.captured_at')) IN ('INTEGER','DOUBLE')")
    else:
        with op.batch_alter_table('record') as batch:batch.alter_column('at',existing_type=sa.Float(),type_=sa.Float(53),existing_nullable=False)

def downgrade():
    raise RuntimeError('Refusing precision-losing timestamp downgrade.')
