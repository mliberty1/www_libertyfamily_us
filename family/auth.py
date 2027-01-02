"""Login by personal link, the session check, and the profile page."""
from functools import wraps

from flask import (Blueprint, abort, flash, g, redirect, render_template,
                   request, session, url_for)

from .apps import visible_apps
from .models import LoginToken, User, db
from .validate import clean_email, clean_text

bp = Blueprint('auth', __name__)

SESSION_TOKEN_ID = 'token_id'
SESSION_BROWSE_AS = 'browse_as'
# What an admin may still post while browsing as someone else.
BROWSE_AS_POSTS = ('auth.browse_stop', 'auth.logout')


def login_url(token):
    return url_for('auth.login', token=token.token, _external=True)


def safe_next(target):
    """A same-site path to return to after login, or None."""
    if target and target.startswith('/') and not target.startswith(('//', '/\\')):
        return target
    return None


@bp.before_app_request
def load_user():
    """Re-check the session on every request, so deactivating a person or
    revoking a link takes effect at once."""
    g.user = None
    g.token = None
    token_id = session.get(SESSION_TOKEN_ID)
    if token_id is None:
        return
    entry = db.session.get(LoginToken, token_id)
    if entry is None or entry.revoked_at is not None or not entry.user.is_active:
        session.clear()
        return
    g.user = entry.user
    g.token = entry
    return _browse_as()


def _browse_as():
    """Show an admin the site as another person sees it, view-only."""
    g.real_user = None
    target_id = session.get(SESSION_BROWSE_AS)
    if target_id is None:
        return
    target = db.session.get(User, target_id)
    if not g.user.is_admin or target is None or not target.is_active:
        session.pop(SESSION_BROWSE_AS)
        return
    g.real_user, g.user, g.token = g.user, target, None
    if request.method == 'POST' and request.endpoint not in BROWSE_AS_POSTS:
        flash(f'Not saved: browsing as {target.display_name} is view-only.', 'error')
        return redirect(safe_next(request.form.get('next')) or url_for('core.index'))


@bp.app_context_processor
def inject_user():
    user = g.get('user')
    return {'current_user': user, 'menu_apps': visible_apps(user),
            'browsing_as': g.get('real_user') is not None}


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            flash('Please sign in with your personal link.', 'error')
            return redirect(url_for('auth.login', next=request.full_path.rstrip('?')))
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if not g.user.is_admin:
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def sign_in(entry):
    session.clear()
    session[SESSION_TOKEN_ID] = entry.id
    session.permanent = True


@bp.route('/login', methods=['GET', 'POST'])
def login():
    presented = (request.values.get('token') or '').strip()
    target = safe_next(request.values.get('next'))
    if presented:
        entry = LoginToken.find_valid(presented)
        if entry and g.token is not None and entry.id == g.token.id:
            # An installed home-screen icon opens the link on every launch.
            return redirect(target or url_for('core.index'))
        if entry:
            sign_in(entry)
            flash(f'Welcome, {entry.user.display_name}!', 'success')
            # Redirect so the token leaves the address bar and history.
            return redirect(target or url_for('core.index'))
        flash('That link is not valid. Ask Matt for a new one.', 'error')
    elif request.method == 'POST':
        flash('Paste the code from your personal link.', 'error')
    return render_template('login.html', next=target)


@bp.route('/logout', methods=['POST'])
def logout():
    session.clear()
    flash('You are signed out.', 'success')
    return redirect(url_for('core.index'))


@bp.route('/browse-as/<int:user_id>', methods=['POST'])
@admin_required
def browse_as(user_id):
    target = db.get_or_404(User, user_id)
    if not target.is_active:
        flash(f'{target.name} is inactive and cannot sign in.', 'error')
        return redirect(url_for('admin.users'))
    session[SESSION_BROWSE_AS] = target.id
    return redirect(url_for('core.index'))


@bp.route('/browse-as/stop', methods=['POST'])
@login_required
def browse_stop():
    session.pop(SESSION_BROWSE_AS, None)
    return redirect(url_for('admin.users'))


@bp.route('/profile', methods=['GET', 'POST'])
@login_required
def profile():
    user = g.user
    if request.method == 'POST':
        try:
            nickname = clean_text(request.form.get('nickname'), 50) or None
            email = clean_email(request.form.get('email'))
            # Only an admin can make two people share an address.
            if email and email != user.email and User.query.filter(
                    User.email == email, User.id != user.id).first():
                raise ValueError('that email address belongs to someone else')
        except ValueError as ex:
            flash(f'Not saved: {ex}.', 'error')
        else:
            user.nickname = nickname
            user.email = email
            db.session.commit()
            flash('Profile saved.', 'success')
            return redirect(url_for('auth.profile'))
    return render_template('profile.html', user=user, link=login_url(g.token) if g.token else None)


@bp.route('/profile/new-link', methods=['POST'])
@login_required
def new_link():
    entry = g.user.reissue_token()
    db.session.commit()
    sign_in(entry)
    flash('Your old links no longer work. Save the new one below.', 'success')
    return redirect(url_for('auth.profile'))
