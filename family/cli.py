"""`flask users ...`: create people and import them from the old sites."""
import sqlite3

import click
from flask import current_app
from flask.cli import AppGroup

from .auth import login_url
from .models import STATUS_IN, Group, LoginToken, User, db
from .validate import clean_email, clean_text

users_cli = AppGroup('users', help='Manage people from the command line.')


def _link(user):
    # url_for needs a request; the CLI has none, so borrow the public URL.
    with current_app.test_request_context(base_url=current_app.config['PUBLIC_URL']):
        return login_url(user.login_token())


@users_cli.command('add')
@click.argument('name')
@click.argument('email')
@click.option('--admin', is_flag=True, help='Make this person an admin.')
def add_user(name, email, admin):
    """Create a person and print their login link."""
    try:
        name, email = clean_text(name, 100), clean_email(email)
    except ValueError as ex:
        raise click.ClickException(str(ex))
    if not name or not email:
        raise click.ClickException('a name and an email address are required')
    if User.query.filter_by(email=email).first():
        raise click.ClickException(f'{email} already exists; use "flask users link"')
    user = User(name=name, email=email, is_admin=admin)
    db.session.add(user)
    link = _link(user)
    db.session.commit()
    click.echo(f'Added {name}. Login link:\n{link}')


@users_cli.command('link')
@click.argument('email')
def show_link(email):
    """Print the login link for an existing person."""
    people = User.query.filter_by(email=(email or '').strip().lower()).order_by(User.id).all()
    if not people:
        raise click.ClickException(f'nobody has the email address {email}')
    links = [(user.name, _link(user)) for user in people]
    db.session.commit()
    for name, link in links:
        click.echo(link if len(links) == 1 else f'{name}: {link}')


def find_person(name, email):
    """The existing person for an old site's row, or None.

    Matches on email, or on an exact and unique name when the row has no
    email. Among people who share the address, the name decides.
    """
    if not email:
        same_name = User.query.filter_by(name=name).all()
        return same_name[0] if len(same_name) == 1 else None
    people = User.query.filter_by(email=email).order_by(User.id).all()
    if len(people) > 1:
        people = [user for user in people if user.name == name]
    return people[0] if people else None


def import_people(rows, source, group=None, log=click.echo):
    """Merge people from an old site.

    rows: dicts with name, email, token, is_member, and optional nickname.
    People match on email, or on exact name when the old row has no email.
    Old tokens are kept so existing links work. Admin rights are never
    imported. Returns a dict of counts.
    """
    counts = {'created': 0, 'matched': 0, 'tokens': 0, 'members': 0, 'skipped': 0}
    for row in rows:
        try:
            name = clean_text(row['name'], 100)
            email = clean_email(row.get('email'))
            if not name:
                raise ValueError('no name')
        except ValueError as ex:
            counts['skipped'] += 1
            log(f"  skipped {row.get('name')!r}: {ex}")
            continue

        user = find_person(name, email)
        if user is None:
            user = User(name=name, email=email,
                        nickname=clean_text(row.get('nickname'), 50) or None)
            db.session.add(user)
            counts['created'] += 1
            log(f'  created {name}' + ('' if email else ' (no email)'))
        else:
            counts['matched'] += 1
            if user.name != name:
                log(f'  matched {name} to existing {user.name}')

        token = row.get('token')
        if token:
            owner = LoginToken.query.filter_by(token=token).first()
            if owner is None:
                user.issue_token(source=source, token=token)
                counts['tokens'] += 1
            elif owner.user is not user and email and owner.user.email == email \
                    and user.name == name:
                # Two people sharing an address were first imported as one.
                log(f'  moved a link from {owner.user.name} to {name}')
                owner.user = user
            elif owner.user is not user:
                log(f'  token for {name} already belongs to {owner.user.name}; not imported')

        if group is not None and row.get('is_member'):
            db.session.flush()
            if group.status_of(user) is None:
                group.set_status(user, STATUS_IN)
                counts['members'] += 1
    db.session.commit()
    return counts


SQLITE_MAGIC = b'SQLite format 3\x00'


def _open_backup(path):
    """Open an old site's backup: a SQLite file, or the SQL dump that the
    bowl pool's backup page produces."""
    with open(path, 'rb') as f:
        if f.read(len(SQLITE_MAGIC)) == SQLITE_MAGIC:
            return sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    connection = sqlite3.connect(':memory:')
    with open(path, encoding='utf-8') as f:
        connection.executescript(f.read())
    return connection


def read_backup(path, query):
    """Rows of a read-only query against an old site's backup."""
    try:
        connection = _open_backup(path)
    except (sqlite3.Error, UnicodeDecodeError) as ex:
        raise click.ClickException(f'could not read {path}: {ex}')
    connection.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in connection.execute(query)]
    except sqlite3.Error as ex:
        raise click.ClickException(f'could not read {path}: {ex}')
    finally:
        connection.close()


def _report(counts):
    click.echo(', '.join(f'{value} {key}' for key, value in counts.items()))


@users_cli.command('import-cookbook')
@click.argument('database', type=click.Path(exists=True, dir_okay=False))
def import_cookbook(database):
    """Import people from a family_cookbook backup."""
    rows = read_backup(database, '''
        SELECT name, email, auth_token AS token, 1 AS is_member
        FROM users WHERE is_active = 1 ORDER BY id''')
    group = Group.ensure('Cookbook', 'cookbook')
    _report(import_people(rows, 'cookbook', group))


def import_bowl_people(database, year):
    rows = read_backup(database, '''
        SELECT name, nickname, email, invite_token AS token, is_active AS is_member
        FROM participants ORDER BY id''')
    group = Group.ensure(f'Bowl pool {year}', 'bowl', year)
    return import_people(rows, 'bowl', group)


@users_cli.command('import-bowl')
@click.argument('database', type=click.Path(exists=True, dir_okay=False))
@click.option('--year', type=int, required=True,
              help='Season the active participants are in, e.g. 2026.')
def import_bowl(database, year):
    """Import people from a bowl_pool backup."""
    _report(import_bowl_people(database, year))
