"""Liberty family site: one Flask app, one blueprint per sub-application."""
import os
from datetime import timedelta

from flask import Flask
from flask_migrate import Migrate
from flask_wtf.csrf import CSRFProtect
from sqlalchemy import event
from sqlalchemy.engine import Engine
from werkzeug.middleware.proxy_fix import ProxyFix

from .models import db

DEV_SECRET_KEY = 'dev-only-not-for-production'

csrf = CSRFProtect()
migrate = Migrate()


@event.listens_for(Engine, 'connect')
def _sqlite_pragmas(dbapi_connection, _record):
    # SQLite ignores foreign keys unless asked on every connection.
    cursor = dbapi_connection.cursor()
    cursor.execute('PRAGMA foreign_keys=ON')
    cursor.close()


def _modelled_tables_only(name, type_, _parent_names):
    # Autogenerate must ignore tables that only hand-written migrations own:
    # the cookbook's tables and the shadow tables of its FTS5 indexes.
    return type_ != 'table' or name in db.metadata.tables


def create_app(config=None):
    app = Flask(__name__, instance_relative_config=True)
    is_dev = os.environ.get('FLASK_ENV') == 'development'
    database_path = os.environ.get('DATABASE_PATH') or os.path.join(
        app.instance_path, 'family.db')
    app.config.update(
        SECRET_KEY=os.environ.get('SECRET_KEY'),
        DEPLOY_TOKEN=os.environ.get('DEPLOY_TOKEN'),
        GIT_SHA=os.environ.get('GIT_SHA', 'unknown'),
        DATABASE_PATH=database_path,
        PUBLIC_URL=os.environ.get('PUBLIC_URL', 'https://www.libertyfamily.us'),
        MAILGUN_API_KEY=os.environ.get('MAILGUN_API_KEY'),
        MAILGUN_DOMAIN=os.environ.get('MAILGUN_DOMAIN'),
        EMAIL_FROM=os.environ.get('EMAIL_FROM'),
        REPLY_TO=os.environ.get('REPLY_TO'),
        PERMANENT_SESSION_LIFETIME=timedelta(days=365),
        SESSION_COOKIE_SECURE=not is_dev,
        SESSION_COOKIE_SAMESITE='Lax',
        WTF_CSRF_TIME_LIMIT=None,
        SQLALCHEMY_ENGINE_OPTIONS={'connect_args': {'timeout': 15}},
    )
    app.config.update(config or {})
    if 'SQLALCHEMY_DATABASE_URI' not in app.config:
        database_path = os.path.abspath(app.config['DATABASE_PATH'])
        os.makedirs(os.path.dirname(database_path), exist_ok=True)
        app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///' + database_path

    if not app.config['SECRET_KEY']:
        # FLASK_ENV=development is the same local-dev switch the bowl pool
        # and cookbook env files use.
        if not (app.testing or is_dev):
            raise RuntimeError('SECRET_KEY environment variable is required')
        app.config['SECRET_KEY'] = DEV_SECRET_KEY

    # Caddy terminates TLS on edge and forwards to gunicorn on localhost.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    db.init_app(app)
    migrate.init_app(app, db, render_as_batch=True, include_name=_modelled_tables_only)
    csrf.init_app(app)

    from . import admin, auth, bowl, cli, cookbook, core, exchange, games, news
    from .bowl.cli import bowl_cli
    from .cookbook.cli import cookbook_cli
    app.register_blueprint(core.bp)
    app.register_blueprint(auth.bp)
    app.register_blueprint(admin.bp)
    app.register_blueprint(cookbook.bp)
    app.register_blueprint(bowl.bp)
    app.register_blueprint(games.bp)
    app.register_blueprint(exchange.bp)
    app.register_blueprint(news.bp)
    app.cli.add_command(cli.users_cli)
    app.cli.add_command(cookbook_cli)
    app.cli.add_command(bowl_cli)
    app.cli.add_command(news.news_cli)
    csrf.exempt(core.webhook_update)  # called by GitHub Actions, not a browser
    return app
