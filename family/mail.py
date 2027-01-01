"""Outgoing email through Mailgun, with per-person templates."""
import requests
from flask import current_app
from jinja2 import TemplateError
from jinja2.sandbox import SandboxedEnvironment

from .auth import login_url
from .models import EmailLog, db

MAILGUN_TIMEOUT_S = 20

# Message text is typed by an admin, but still render it sandboxed.
_templates = SandboxedEnvironment(autoescape=False)


class MailError(Exception):
    pass


def render(text, user, extra=None):
    """Fill in {{ display_name }}, {{ name }}, {{ login_url }}, and any extra
    values the caller supplies for this person."""
    try:
        return _templates.from_string(text).render(
            display_name=user.display_name,
            name=user.name,
            login_url=login_url(user.login_token()),
            **(extra or {}),
        )
    except TemplateError as ex:
        raise MailError(f'template error: {ex}') from ex


def preview(user, subject, body, extra=None):
    """(user, subject, body, error) as the email would read for one person."""
    try:
        return user, render(subject, user, extra), render(body, user, extra), None
    except MailError as ex:
        return user, subject, None, str(ex)


def _post(to_address, subject, body):
    config = current_app.config
    missing = [k for k in ('MAILGUN_API_KEY', 'MAILGUN_DOMAIN', 'EMAIL_FROM')
               if not config.get(k)]
    if missing:
        raise MailError('email is not configured: missing ' + ', '.join(missing))
    data = {'from': config['EMAIL_FROM'], 'to': to_address,
            'subject': subject, 'text': body}
    if config.get('REPLY_TO'):
        data['h:Reply-To'] = config['REPLY_TO']
    try:
        response = requests.post(
            f"https://api.mailgun.net/v3/{config['MAILGUN_DOMAIN']}/messages",
            auth=('api', config['MAILGUN_API_KEY']), data=data,
            timeout=MAILGUN_TIMEOUT_S)
    except requests.RequestException as ex:
        raise MailError(f'could not reach Mailgun: {ex}') from ex
    if response.status_code != 200:
        raise MailError(f'Mailgun returned {response.status_code}: {response.text[:200]}')


def send_to_users(users, subject_template, body_template, extra=None):
    """Send one personalised message per person and log each result.

    extra: optional function giving a person's own template values.
    Returns (sent, failures) where failures is a list of (user, reason).
    Raises MailError before sending anything if the templates are bad.
    """
    users = list(users)
    values = {user.id: extra(user) if extra else None for user in users}
    for user in users[:1]:
        render(subject_template, user, values[user.id])
        render(body_template, user, values[user.id])

    sent, failures = 0, []
    for user in users:
        if not user.email:
            failures.append((user, 'no email address'))
            continue
        subject = render(subject_template, user, values[user.id])
        try:
            _post(f'{user.name} <{user.email}>', subject,
                  render(body_template, user, values[user.id]))
        except MailError as ex:
            failures.append((user, str(ex)))
            ok, detail = False, str(ex)
        else:
            sent += 1
            ok, detail = True, None
        db.session.add(EmailLog(user_id=user.id, to_address=user.email,
                                subject=subject[:200], ok=ok, detail=detail))
    db.session.commit()
    return sent, failures
