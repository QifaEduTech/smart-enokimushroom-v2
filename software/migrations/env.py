from alembic import context
from app.db import Base
configuration=context.config
connection=configuration.attributes.get('connection')
if connection is None:
    raise RuntimeError('Run scripts/manage.py migrate; credentials are never stored in alembic.ini')
context.configure(connection=connection,target_metadata=Base.metadata,compare_type=True)
with context.begin_transaction():context.run_migrations()
