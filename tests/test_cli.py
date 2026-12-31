import sqlite3

import pytest

from family.models import Group, LoginToken, User, db


@pytest.fixture
def run(app):
    runner = app.test_cli_runner()

    def invoke(*args):
        return runner.invoke(args=['users', *args])
    return invoke


@pytest.fixture
def cookbook_db(tmp_path):
    path = tmp_path / 'cookbook.db'
    connection = sqlite3.connect(path)
    connection.execute('''CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT, email TEXT,
        auth_token TEXT, is_admin BOOLEAN, is_active BOOLEAN)''')
    connection.executemany('INSERT INTO users VALUES (?,?,?,?,?,?)', [
        (1, 'Pat Example', 'Pat@Example.com', 'cook-pat', 1, 1),
        (2, 'Sam Example', 'sam@example.com', 'cook-sam', 0, 1),
        (3, 'Left Family', 'left@example.com', 'cook-left', 0, 0),
    ])
    connection.commit()
    connection.close()
    return str(path)


@pytest.fixture
def bowl_db(tmp_path):
    path = tmp_path / 'bowl.db'
    connection = sqlite3.connect(path)
    connection.execute('''CREATE TABLE participants (id INTEGER PRIMARY KEY, name TEXT,
        nickname TEXT, email TEXT, invite_token TEXT, is_admin BOOLEAN, is_active BOOLEAN)''')
    connection.executemany('INSERT INTO participants VALUES (?,?,?,?,?,?,?)', [
        (1, 'Patrick Example', 'Patty', 'pat@example.com', 'bowl-pat', 1, 1),
        (2, 'Kid Example', None, None, 'bowl-kid', 0, 1),
        (3, 'Sitting Out', None, 'out@example.com', 'bowl-out', 0, 0),
        (4, '', None, 'blank@example.com', 'bowl-blank', 0, 1),
    ])
    connection.commit()
    connection.close()
    return str(path)


def test_add_prints_working_link(run, client):
    result = run('add', 'Matt Example', 'Matt@Example.com', '--admin')
    assert result.exit_code == 0, result.output
    user = User.query.one()
    assert (user.email, user.is_admin) == ('matt@example.com', True)
    link = result.output.strip().splitlines()[-1]
    assert link == f'https://www.libertyfamily.us/login?token={user.tokens[0].token}'
    assert client.get(link.replace('https://www.libertyfamily.us', '')).status_code == 302

    assert run('link', 'matt@example.com').output.strip() == link
    assert run('add', 'Again', 'matt@example.com').exit_code != 0
    assert run('add', 'Bad', 'not-an-email').exit_code != 0
    assert run('link', 'nobody@example.com').exit_code != 0
    assert User.query.count() == 1


def test_import_both_sites_merges_people(run, cookbook_db, bowl_db):
    result = run('import-cookbook', cookbook_db)
    assert result.exit_code == 0, result.output
    assert '2 created' in result.output
    result = run('import-bowl', bowl_db, '--year', '2026')
    assert result.exit_code == 0, result.output
    assert '2 created, 1 matched, 3 tokens, 2 members, 1 skipped' in result.output
    assert 'matched Patrick Example to existing Pat Example' in result.output

    assert sorted(u.name for u in User.query) == [
        'Kid Example', 'Pat Example', 'Sam Example', 'Sitting Out']
    pat = User.query.filter_by(email='pat@example.com').one()
    assert sorted((t.source, t.token) for t in pat.tokens) == [
        ('bowl', 'bowl-pat'), ('cookbook', 'cook-pat')]
    assert not pat.is_admin  # admin rights are never imported
    assert LoginToken.find_valid('cook-left') is None  # inactive in the cookbook

    cookbook = Group.query.filter_by(name='Cookbook').one()
    bowl = Group.query.filter_by(name='Bowl pool 2026').one()
    assert (bowl.app, bowl.year) == ('bowl', 2026)
    assert [u.name for u in cookbook.members()] == ['Pat Example', 'Sam Example']
    assert [u.name for u in bowl.members()] == ['Kid Example', 'Pat Example']


def test_import_is_repeatable_and_keeps_opt_outs(run, bowl_db):
    run('import-bowl', bowl_db, '--year', '2026')
    bowl = Group.query.one()
    kid = User.query.filter_by(name='Kid Example').one()
    bowl.set_status(kid, 'out')
    db.session.commit()
    result = run('import-bowl', bowl_db, '--year', '2026')
    assert '0 created, 3 matched, 0 tokens, 0 members' in result.output
    assert User.query.count() == 3
    assert LoginToken.query.count() == 3
    assert bowl.status_of(kid) == 'out'


def test_import_never_moves_a_token_between_people(run, bowl_db, make_user):
    other = make_user('Someone Else', 'else@example.com')
    other.issue_token(source='cookbook', token='bowl-pat')
    db.session.commit()
    result = run('import-bowl', bowl_db, '--year', '2026')
    assert 'already belongs to Someone Else' in result.output
    assert LoginToken.query.filter_by(token='bowl-pat').one().user is other


def test_import_reports_unreadable_database(run, tmp_path):
    path = tmp_path / 'empty.db'
    sqlite3.connect(path).close()
    result = run('import-cookbook', str(path))
    assert result.exit_code != 0
    assert 'could not read' in result.output


@pytest.fixture
def shared_db(tmp_path):
    """An old bowl pool where a couple uses one email address."""
    path = tmp_path / 'shared.db'
    connection = sqlite3.connect(path)
    connection.execute('''CREATE TABLE participants (id INTEGER PRIMARY KEY, name TEXT,
        nickname TEXT, email TEXT, invite_token TEXT, is_admin BOOLEAN, is_active BOOLEAN)''')
    connection.executemany('INSERT INTO participants VALUES (?,?,?,?,?,?,?)', [
        (1, 'Pat Example', None, 'home@example.com', 'bowl-pat', 0, 1),
        (2, 'Sam Example', None, 'home@example.com', 'bowl-sam', 0, 1),
    ])
    connection.commit()
    connection.close()
    return str(path)


def test_import_separates_people_who_share_an_email(run, shared_db):
    # The first import cannot tell them apart: one person, both links.
    run('import-bowl', shared_db, '--year', '2026')
    pat = User.query.one()
    assert {t.token for t in pat.tokens} == {'bowl-pat', 'bowl-sam'}

    # Once the admin adds the second person, the next import sorts it out.
    sam = User(name='Sam Example', email='home@example.com')
    db.session.add(sam)
    db.session.commit()
    result = run('import-bowl', shared_db, '--year', '2026')
    assert 'moved a link from Pat Example to Sam Example' in result.output
    assert LoginToken.query.filter_by(token='bowl-sam').one().user is sam
    assert LoginToken.query.filter_by(token='bowl-pat').one().user is pat
    assert Group.query.one().status_of(sam) == 'in'
    assert User.query.count() == 2

    result = run('link', 'home@example.com')
    assert result.output.count('/login?token=') == 2
    assert 'Pat Example: ' in result.output and 'Sam Example: ' in result.output
