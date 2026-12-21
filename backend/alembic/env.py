from alembic import context
from app.db.connection import database_url
from app.db.models import Base
from sqlalchemy import create_engine

engine = create_engine(database_url(sync=True), hide_parameters=True)
with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
engine.dispose()
