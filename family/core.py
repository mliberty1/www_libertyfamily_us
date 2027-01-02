"""Site-wide routes: landing page, health check, and the deploy webhook."""
import hmac
import logging
import os
import signal
import threading

from flask import (Blueprint, abort, current_app, flash, g, jsonify, redirect,
                   render_template, request, url_for)

from .apps import visible_apps
from .auth import login_required, safe_next
from .exchange import home_summary
from .models import STATUSES, Group, db

bp = Blueprint('core', __name__)
logger = logging.getLogger(__name__)

SHUTDOWN_DELAY_S = 1.0


@bp.route('/')
def index():
    groups, exchange = [], None
    if g.user:
        exchange = home_summary(g.user)
        mine = {m.group_id: m.status for m in g.user.memberships}
        for group in Group.query.order_by(Group.year.desc(), Group.name):
            # Gift exchange sign-ups have their own card at the top of the page.
            if group.id not in exchange['group_ids'] and (
                    group.may_answer(g.user) or group.id in mine):
                groups.append((group, mine.get(group.id)))
    return render_template('index.html', apps=visible_apps(g.user), groups=groups,
                           exchange=exchange)


@bp.route('/groups/<int:group_id>/membership', methods=['POST'])
@login_required
def set_membership(group_id):
    """Opt yourself in or out of a self-service group."""
    group = db.get_or_404(Group, group_id)
    status = request.form.get('status')
    if not group.may_answer(g.user) or status not in STATUSES:
        abort(400)
    group.set_status(g.user, status)
    db.session.commit()
    flash(f'You are {status} for {group.name}.', 'success')
    return redirect(safe_next(request.form.get('next')) or url_for('core.index'))


@bp.route('/help')
def help_page():
    return render_template('help.html')


@bp.route('/manifest.json')
def manifest():
    """What a phone reads when the site is added to its home screen. For a
    signed-in person the icon opens their own login link, so the installed
    app is signed in without pasting a code."""
    start = url_for('auth.login', token=g.token.token) if g.token else url_for('core.index')
    icon = lambda name: url_for('static', filename=name)    # noqa: E731
    response = jsonify({
        'id': '/', 'name': 'Family', 'short_name': 'Family',
        'start_url': start, 'scope': '/', 'display': 'standalone',
        'theme_color': '#1f6f5c', 'background_color': '#fbfaf7',
        'icons': [
            {'src': icon('favicon.svg'), 'sizes': 'any', 'type': 'image/svg+xml',
             'purpose': 'any'},
            {'src': icon('app-icon-192.png'), 'sizes': '192x192', 'type': 'image/png',
             'purpose': 'any maskable'},
            {'src': icon('app-icon-512.png'), 'sizes': '512x512', 'type': 'image/png',
             'purpose': 'any maskable'},
        ]})
    response.headers['Cache-Control'] = 'private, no-store'
    return response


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
