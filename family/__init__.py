"""Liberty family site: one Flask app, one blueprint per sub-application."""
import os

from flask import Flask
from werkzeug.middleware.proxy_fix import ProxyFix

DEV_SECRET_KEY = 'dev-only-not-for-production'


def create_app(config=None):
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=os.environ.get('SECRET_KEY'),
        DEPLOY_TOKEN=os.environ.get('DEPLOY_TOKEN'),
        GIT_SHA=os.environ.get('GIT_SHA', 'unknown'),
    )
    app.config.update(config or {})

    if not app.config['SECRET_KEY']:
        # FLASK_ENV=development is the same local-dev switch the bowl pool
        # and cookbook env files use.
        if not (app.testing or os.environ.get('FLASK_ENV') == 'development'):
            raise RuntimeError('SECRET_KEY environment variable is required')
        app.config['SECRET_KEY'] = DEV_SECRET_KEY

    # Caddy terminates TLS on edge and forwards to gunicorn on localhost.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    from . import core
    app.register_blueprint(core.bp)
    return app
