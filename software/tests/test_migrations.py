from pathlib import Path
from alembic.config import Config
from alembic import command
from sqlalchemy import create_engine,inspect,text

def test_empty_database_migrates_to_head(tmp_path):
    engine=create_engine('sqlite:///'+str(tmp_path/'migration.sqlite'))
    config=Config(str(Path(__file__).resolve().parents[1]/'alembic.ini'))
    with engine.connect() as connection:
        config.attributes['connection']=connection
        command.upgrade(config,'head');connection.commit()
        assert set(inspect(connection).get_table_names())=={'alembic_version','app_user','login_session','batch','record'}
        assert connection.scalar(text('SELECT version_num FROM alembic_version'))=='0003_org_room_device'
        # Fresh installs get the traceable default organization backfilled.
        assert connection.scalar(text("SELECT COUNT(*) FROM record WHERE `key`='org:default'"))==1
        command.upgrade(config,'head');connection.commit()
        assert connection.scalar(text('SELECT COUNT(*) FROM alembic_version'))==1
