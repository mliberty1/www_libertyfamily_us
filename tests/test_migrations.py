import sqlalchemy as sa
from flask_migrate import check, upgrade

from family import create_app
from family.models import db


def test_migrations_build_the_model_schema(tmp_path):
    """A fresh database upgraded by Alembic must match the models exactly."""
    app = create_app({'TESTING': True, 'DATABASE_PATH': str(tmp_path / 'family.db')})
    with app.app_context():
        upgrade()
        tables = set(sa.inspect(db.engine).get_table_names())
        assert set(db.metadata.tables) <= tables
        check()  # raises if the models and migrations have drifted apart
        fk = db.session.execute(sa.text('PRAGMA foreign_keys')).scalar()
        assert fk == 1
