"""Site-wide routes: landing page, health check, and the deploy webhook."""
import hmac
import logging
import os
import signal
import threading

from flask import Blueprint, current_app, jsonify, render_template, request

bp = Blueprint('core', __name__)
logger = logging.getLogger(__name__)

SHUTDOWN_DELAY_S = 1.0


@bp.route('/')
def index():
    return render_template('index.html')


@bp.route('/healthz')
def healthz():
    """Liveness check that also reports the running commit."""
    return jsonify({'status': 'ok', 'git_sha': current_app.config['GIT_SHA']})


def _shutdown_server():
    # A gunicorn worker's parent is the gunicorn master. SIGTERM makes it
    # exit 0 after in-flight requests, hence Restart=always in the unit.
    os.kill(os.getppid(), signal.SIGTERM)


@bp.route('/webhook/update', methods=['POST'])
def webhook_update():
    """Redeploy by shutting down; see doc/deployment.md.

    Requires "Authorization: Bearer <DEPLOY_TOKEN>". The route does not
    exist (404) when DEPLOY_TOKEN is unset, as in local development.
    """
    token = current_app.config['DEPLOY_TOKEN']
    if not token:
        return jsonify({'error': 'not found'}), 404
    scheme, _, presented = request.headers.get('Authorization', '').partition(' ')
    if scheme.lower() != 'bearer' or not hmac.compare_digest(
            presented.strip().encode(), token.encode()):
        return jsonify({'error': 'unauthorized'}), 401

    git_sha = current_app.config['GIT_SHA']
    logger.warning('Deploy webhook accepted at %s; shutting down for restart', git_sha)
    threading.Timer(SHUTDOWN_DELAY_S, _shutdown_server).start()
    return jsonify({'status': 'restarting', 'git_sha': git_sha}), 202
