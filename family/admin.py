"""Admin pages: people, groups, email, and the database backup."""
import os
import sqlite3
import tempfile
from datetime import datetime

from flask import (Blueprint, abort, after_this_request, current_app, flash, g,
                   redirect, render_template, request, send_file, url_for)

from . import mail
from .apps import APP_BY_KEY, APPS
from .auth import admin_required, login_url
from .models import STATUS_INVITED, STATUSES, EmailLog, Group, Household, User, db
from .validate import clean_email, clean_text

bp = Blueprint('admin', __name__, url_prefix='/admin')

DEFAULT_SUBJECT = 'Your family site login link'
DEFAULT_BODY = """Hello {{ display_name }},

Here is your personal link to the family site:

{{ login_url }}

Keep it to yourself; it signs you in without a password.

Matt"""


@bp.route('/')
@admin_required
def index():
    return render_template(
        'admin/index.html',
        user_count=User.query.filter_by(is_active=True).count(),
        group_count=Group.query.count(),
        recent_email=EmailLog.query.order_by(EmailLog.id.desc()).limit(10).all())


# --- People ---------------------------------------------------------------

def _apply_user_form(user):
    """Copy the posted fields onto user. Raises ValueError with a reason."""
    name = clean_text(request.form.get('name'), 100)
    if not name:
        raise ValueError('a name is required')
    email = clean_email(request.form.get('email'))
    if email and email != user.email and not request.form.get('allow_shared_email'):
        other = User.query.filter(User.email == email, User.id != user.id).first()
        if other:
            raise ValueError(f'that email address belongs to {other.name}; tick '
                             '"Allow a shared email address" to use it for both')
    is_admin = bool(request.form.get('is_admin'))
    is_active = bool(request.form.get('is_active'))
    if user.id == g.user.id and not (is_admin and is_active):
        raise ValueError('you cannot remove your own admin or active status')

    new_household = clean_text(request.form.get('new_household'), 100)
    household_id = request.form.get('household_id', type=int)
    if new_household:
        household = Household.query.filter_by(name=new_household).first()
        if household is None:
            household = Household(name=new_household)
            db.session.add(household)
    else:
        household = db.session.get(Household, household_id) if household_id else None

    user.name = name
    user.nickname = clean_text(request.form.get('nickname'), 50) or None
    user.email = email
    user.is_admin = is_admin
    user.is_active = is_active
    user.exchange_only = bool(request.form.get('exchange_only'))
    user.household = household


@bp.route('/users')
@admin_required
def users():
    return render_template('admin/users.html',
                           users=User.query.order_by(User.name).all())


@bp.route('/users/new', methods=['GET', 'POST'])
@admin_required
def user_new():
    user = User(is_active=True)
    if request.method == 'POST':
        try:
            with db.session.no_autoflush:
                _apply_user_form(user)
        except ValueError as ex:
            db.session.rollback()
            flash(f'Not saved: {ex}.', 'error')
        else:
            db.session.add(user)
            user.issue_token()
            db.session.commit()
            flash(f'Added {user.name}.', 'success')
            return redirect(url_for('admin.user_detail', user_id=user.id))
    return render_template('admin/user_form.html', user=user, form=request.form,
                           households=Household.query.order_by(Household.name).all())


@bp.route('/users/<int:user_id>', methods=['GET', 'POST'])
@admin_required
def user_detail(user_id):
    user = db.get_or_404(User, user_id)
    if request.method == 'POST':
        try:
            with db.session.no_autoflush:
                _apply_user_form(user)
        except ValueError as ex:
            db.session.rollback()
            flash(f'Not saved: {ex}.', 'error')
        else:
            db.session.commit()
            flash('Saved.', 'success')
            return redirect(url_for('admin.user_detail', user_id=user.id))
    links = [(t, login_url(t)) for t in user.active_tokens]
    return render_template('admin/user_form.html', user=user, form=None, links=links,
                           households=Household.query.order_by(Household.name).all())


@bp.route('/users/<int:user_id>/new-link', methods=['POST'])
@admin_required
def user_new_link(user_id):
    user = db.get_or_404(User, user_id)
    if user.id == g.user.id:
        # Reissuing here would sign the admin out; the profile page handles it.
        return redirect(url_for('auth.profile'))
    user.reissue_token()
    db.session.commit()
    flash(f'Old links for {user.name} no longer work. Send them the new one.', 'success')
    return redirect(url_for('admin.user_detail', user_id=user.id))


# --- Groups ---------------------------------------------------------------

def _apply_group_form(group):
    name = clean_text(request.form.get('name'), 100)
    if not name:
        raise ValueError('a name is required')
    if Group.query.filter(Group.name == name, Group.id != group.id).first():
        raise ValueError('another group already has that name')
    app_key = request.form.get('app')
    if app_key not in APP_BY_KEY:
        raise ValueError('choose an application')
    year_text = (request.form.get('year') or '').strip()
    if year_text and not (year_text.isdigit() and 2000 <= int(year_text) <= 2100):
        raise ValueError('the year must be a four-digit year')
    group.name = name
    group.app = app_key
    group.year = int(year_text) if year_text else None
    group.self_service = bool(request.form.get('self_service'))
    group.invite_only = bool(request.form.get('invite_only'))


@bp.route('/groups', methods=['GET', 'POST'])
@admin_required
def groups():
    if request.method == 'POST':
        group = Group()
        try:
            with db.session.no_autoflush:
                _apply_group_form(group)
        except ValueError as ex:
            db.session.rollback()
            flash(f'Not saved: {ex}.', 'error')
        else:
            db.session.add(group)
            db.session.commit()
            flash(f'Created {group.name}.', 'success')
            return redirect(url_for('admin.group_detail', group_id=group.id))
    rows = [(group, len(group.members()))
            for group in Group.query.order_by(Group.year.desc(), Group.name)]
    return render_template('admin/groups.html', groups=rows, apps=APPS,
                           app_by_key=APP_BY_KEY, form=request.form)


@bp.route('/groups/<int:group_id>', methods=['GET', 'POST'])
@admin_required
def group_detail(group_id):
    group = db.get_or_404(Group, group_id)
    people = User.query.filter_by(is_active=True).order_by(User.name).all()
    if request.method == 'POST':
        try:
            with db.session.no_autoflush:
                _apply_group_form(group)
        except ValueError as ex:
            db.session.rollback()
            flash(f'Not saved: {ex}.', 'error')
        else:
            for person in people:
                status = request.form.get(f'member-{person.id}')
                if status is not None:
                    group.set_status(person, status if status in STATUSES + (STATUS_INVITED,)
                                     else None)
            db.session.commit()
            flash('Saved.', 'success')
            return redirect(url_for('admin.group_detail', group_id=group.id))
    status = {m.user_id: m.status for m in group.memberships}
    return render_template('admin/group_detail.html', group=group, apps=APPS,
                           people=[(p, status.get(p.id)) for p in people])


@bp.route('/groups/<int:group_id>/delete', methods=['POST'])
@admin_required
def group_delete(group_id):
    group = db.get_or_404(Group, group_id)
    db.session.delete(group)
    db.session.commit()
    flash(f'Deleted {group.name}.', 'success')
    return redirect(url_for('admin.groups'))


# --- Email ----------------------------------------------------------------

def _recipients():
    """Resolve the posted audience to active people. Raises ValueError."""
    audience = request.form.get('audience', '')
    active = User.query.filter_by(is_active=True)
    if audience == 'all':
        return active.order_by(User.name).all()
    if audience == 'chosen':
        ids = request.form.getlist('user_ids', type=int)
        return active.filter(User.id.in_(ids)).order_by(User.name).all()
    if audience.startswith('group-') and audience[6:].isdigit():
        group = db.session.get(Group, int(audience[6:]))
        if group:
            return group.members()
    raise ValueError('choose who to send to')


@bp.route('/email', methods=['GET', 'POST'])
@admin_required
def email():
    subject = (request.form.get('subject') or '').strip()
    body = (request.form.get('body') or '').strip()
    if request.method == 'POST' and request.form.get('action') != 'preview':
        try:
            if not subject or not body:
                raise ValueError('a subject and a message are required')
            recipients = _recipients()
            if not recipients:
                raise ValueError('nobody matches that choice')
            sent, failures = mail.send_to_users(recipients, subject, body)
        except (ValueError, mail.MailError) as ex:
            db.session.rollback()
            flash(f'Nothing sent: {ex}.', 'error')
        else:
            if sent:
                flash(f'Sent {sent} email(s).', 'success')
            for person, reason in failures:
                flash(f'Not sent to {person.name}: {reason}', 'error')
            if not failures:
                return redirect(url_for('admin.email'))
    # Preview for the first recipient, or for the admin until some are chosen.
    try:
        reader = (_recipients() or [g.user])[0]
    except ValueError:
        reader = g.user
    return render_template(
        'admin/email.html', form=request.form,
        preview=mail.preview(reader, subject or DEFAULT_SUBJECT, body or DEFAULT_BODY),
        default_subject=DEFAULT_SUBJECT, default_body=DEFAULT_BODY,
        groups=Group.query.order_by(Group.year.desc(), Group.name).all(),
        people=User.query.filter_by(is_active=True).order_by(User.name).all(),
        chosen=set(request.form.getlist('user_ids', type=int)))


# --- Backup ---------------------------------------------------------------

@bp.route('/backup')
@admin_required
def backup():
    """Download a consistent snapshot taken with SQLite's backup API."""
    uri = current_app.config['SQLALCHEMY_DATABASE_URI']
    if not uri.startswith('sqlite:///') or ':memory:' in uri:
        abort(404)
    handle, path = tempfile.mkstemp(suffix='.db')
    os.close(handle)

    @after_this_request
    def cleanup(response):
        os.unlink(path)  # Linux keeps the open file readable until sent
        return response

    source = sqlite3.connect(uri[len('sqlite:///'):])
    target = sqlite3.connect(path)
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    return send_file(path, as_attachment=True, download_name=f'family-{stamp}.db')
