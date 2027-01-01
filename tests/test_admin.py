import sqlite3

import pytest
import requests

from family import mail
from family.models import EmailLog, Group, Household, LoginToken, User, db


class FakeMailgun:
    """Stands in for requests.post; records messages, fails chosen addresses."""

    def __init__(self):
        self.sent = []
        self.fail = {}

    def __call__(self, url, auth, data, timeout):
        self.url, self.auth = url, auth
        for needle, outcome in self.fail.items():
            if needle in data['to']:
                if isinstance(outcome, Exception):
                    raise outcome
                return type('Response', (), {'status_code': outcome, 'text': 'nope'})()
        self.sent.append(data)
        return type('Response', (), {'status_code': 200, 'text': 'ok'})()


@pytest.fixture
def mailgun(monkeypatch):
    fake = FakeMailgun()
    monkeypatch.setattr(mail.requests, 'post', fake)
    return fake


ADMIN_PAGES = ['/admin/', '/admin/users', '/admin/users/new', '/admin/groups',
               '/admin/email', '/admin/backup']


@pytest.mark.parametrize('path', ADMIN_PAGES)
def test_admin_pages_need_admin(client, make_user, sign_in, path):
    assert client.get(path).status_code == 302
    sign_in(make_user('Pat Example'))
    assert client.get(path).status_code == 403


@pytest.mark.parametrize('path', ADMIN_PAGES)
def test_admin_pages_load(client, admin, path):
    assert client.get(path).status_code == 200


# --- People ---------------------------------------------------------------

def test_add_person_issues_link(client, admin):
    response = client.post('/admin/users/new', data={
        'name': '  Pat   Example ', 'email': 'Pat@Example.com', 'nickname': 'Patty',
        'is_active': '1', 'new_household': 'Pat and Sam'})
    user = User.query.filter_by(email='pat@example.com').one()
    assert response.headers['Location'] == f'/admin/users/{user.id}'
    assert (user.name, user.nickname, user.is_admin) == ('Pat Example', 'Patty', False)
    assert user.household.name == 'Pat and Sam'
    token = user.active_tokens[0].token
    assert token in client.get(f'/admin/users/{user.id}').get_data(as_text=True)


@pytest.mark.parametrize('data, reason', [
    ({'name': '', 'email': 'x@example.com'}, 'a name is required'),
    ({'name': 'X', 'email': 'bad'}, 'invalid email'),
    ({'name': 'X', 'email': 'admin@example.com'}, 'belongs to '),
    ({'name': 'X' * 101}, 'at most 100'),
])
def test_add_person_validation(client, admin, data, reason):
    response = client.post('/admin/users/new', data=data)
    assert reason in response.get_data(as_text=True)
    assert User.query.count() == 1
    assert Household.query.count() == 0


def test_admin_can_force_a_shared_email(client, admin, make_user):
    pat = make_user('Pat Example', 'home@example.com')
    form = {'name': 'Sam Example', 'email': 'Home@Example.com', 'is_active': '1'}
    response = client.post('/admin/users/new', data=form)
    assert b'belongs to Pat Example' in response.data
    assert b'Allow a shared email address' in response.data
    client.post('/admin/users/new', data=dict(form, allow_shared_email='1'))
    sam = User.query.filter_by(name='Sam Example').one()
    assert sam.email == pat.email == 'home@example.com'
    assert sam.active_tokens[0].token != pat.active_tokens[0].token

    # Editing either of them later needs no tick while the address is unchanged.
    client.post(f'/admin/users/{sam.id}', data=dict(form, nickname='Sammy'))
    assert sam.nickname == 'Sammy'
    # Moving someone else onto the address does.
    other = make_user('Kid Example', 'kid@example.com')
    client.post(f'/admin/users/{other.id}', data={'name': other.name,
                                                 'email': 'home@example.com'})
    assert other.email == 'kid@example.com'
    client.post(f'/admin/users/{other.id}', data={
        'name': other.name, 'email': 'home@example.com', 'allow_shared_email': '1'})
    assert other.email == 'home@example.com'


def test_email_goes_to_each_person_sharing_an_address(client, admin, make_user, monkeypatch):
    sent = []
    monkeypatch.setattr('family.mail._post', lambda to, subject, body: sent.append((to, body)))
    client.application.config.update(MAILGUN_API_KEY='k', MAILGUN_DOMAIN='d', EMAIL_FROM='f')
    pat, sam = (make_user(name, 'home@example.com') for name in ('Pat Example', 'Sam Example'))
    from family import mail
    with client.application.test_request_context():
        mail.send_to_users([pat, sam], 'Hi', '{{ name }} {{ login_url }}')
    assert [to for to, _ in sent] == ['Pat Example <home@example.com>',
                                      'Sam Example <home@example.com>']
    assert pat.active_tokens[0].token in sent[0][1] and sam.active_tokens[0].token in sent[1][1]


def test_edit_person_and_join_existing_household(client, admin, make_user):
    user = make_user('Pat Example', 'pat@example.com')
    home = Household(name='Pat and Sam')
    db.session.add(home)
    db.session.commit()
    client.post(f'/admin/users/{user.id}', data={
        'name': 'Pat Q. Example', 'email': '', 'household_id': home.id, 'is_admin': '1'})
    assert (user.name, user.email, user.household) == ('Pat Q. Example', None, home)
    assert user.is_admin and not user.is_active


def test_admin_cannot_lock_self_out(client, admin):
    for flags in ({'is_admin': '1'}, {'is_active': '1'}):
        response = client.post(f'/admin/users/{admin.id}', data={
            'name': admin.name, 'email': admin.email, **flags})
        assert b'cannot remove your own' in response.data
        db.session.refresh(admin)
        assert admin.is_admin and admin.is_active


def test_admin_reissues_link(client, admin, make_user):
    user = make_user('Pat Example')
    old = user.tokens[0].token
    client.post(f'/admin/users/{user.id}/new-link')
    assert LoginToken.find_valid(old) is None
    assert len(user.active_tokens) == 1


def test_admin_own_reissue_goes_to_profile(client, admin):
    old = admin.tokens[0].token
    response = client.post(f'/admin/users/{admin.id}/new-link')
    assert response.headers['Location'] == '/profile'
    assert LoginToken.find_valid(old) is not None


# --- Groups ---------------------------------------------------------------

def test_group_lifecycle(client, admin, make_user):
    pat, sam = make_user('Pat'), make_user('Sam')
    response = client.post('/admin/groups', data={
        'name': 'Bowl pool 2027', 'app': 'bowl', 'year': '2027', 'self_service': '1'})
    group = Group.query.one()
    assert response.headers['Location'] == f'/admin/groups/{group.id}'
    assert (group.app, group.year, group.self_service) == ('bowl', 2027, True)

    client.post(f'/admin/groups/{group.id}', data={
        'name': 'Bowl pool 2027', 'app': 'bowl', 'year': '',
        f'member-{pat.id}': 'in', f'member-{sam.id}': 'out', f'member-{admin.id}': ''})
    assert (group.year, group.self_service) == (None, False)
    assert (group.status_of(pat), group.status_of(sam), group.status_of(admin)) == ('in', 'out', None)

    client.post(f'/admin/groups/{group.id}', data={
        'name': 'Bowl pool 2027', 'app': 'bowl', f'member-{pat.id}': ''})
    assert group.status_of(pat) is None
    assert group.status_of(sam) == 'out'  # not posted, so left alone

    client.post(f'/admin/groups/{group.id}/delete')
    assert Group.query.count() == 0
    assert User.query.count() == 3


@pytest.mark.parametrize('data, reason', [
    ({'name': '', 'app': 'bowl'}, 'a name is required'),
    ({'name': 'X', 'app': 'nope'}, 'choose an application'),
    ({'name': 'X', 'app': 'bowl', 'year': '27'}, 'four-digit year'),
    ({'name': 'Taken', 'app': 'bowl'}, 'already has that name'),
])
def test_group_validation(client, admin, data, reason):
    db.session.add(Group(name='Taken', app='cookbook'))
    db.session.commit()
    assert reason in client.post('/admin/groups', data=data).get_data(as_text=True)
    assert Group.query.count() == 1


# --- Email ----------------------------------------------------------------

BODY = 'Hi {{ display_name }} ({{ name }}): {{ login_url }}'


def test_email_to_group_is_personalised_and_logged(client, admin, make_user, mailgun):
    pat = make_user('Pat Example', 'pat@example.com', nickname='Patty')
    sam = make_user('Sam Example', 'sam@example.com')
    group = Group(name='Cookbook', app='cookbook')
    db.session.add(group)
    group.set_status(pat, 'in')
    group.set_status(sam, 'out')
    db.session.commit()

    response = client.post('/admin/email', data={
        'audience': f'group-{group.id}', 'subject': 'For {{ display_name }}', 'body': BODY})
    assert response.status_code == 302
    assert len(mailgun.sent) == 1
    message = mailgun.sent[0]
    assert message['to'] == 'Pat Example <pat@example.com>'
    assert message['from'] == 'Family <family@example.com>'
    assert message['subject'] == 'For Patty'
    link = f'http://localhost/login?token={pat.tokens[0].token}'
    assert message['text'] == f'Hi Patty (Pat Example): {link}'
    assert mailgun.url == 'https://api.mailgun.net/v3/mg.example.com/messages'
    assert mailgun.auth == ('api', 'key-test')
    entry = EmailLog.query.one()
    assert (entry.user_id, entry.ok, entry.subject) == (pat.id, True, 'For Patty')


def test_email_everyone_skips_inactive_and_reports_missing_address(
        client, admin, make_user, mailgun):
    make_user('Gone', 'gone@example.com', is_active=False)
    make_user('No Address')
    response = client.post('/admin/email', data={'audience': 'all', 'subject': 's', 'body': 'b'})
    assert [m['to'] for m in mailgun.sent] == ['Admin Person <admin@example.com>']
    assert b'Not sent to No Address: no email address' in response.data


def test_email_chosen_people_and_reply_to(app, client, admin, make_user, mailgun):
    app.config['REPLY_TO'] = 'Matt <matt@example.com>'
    pat = make_user('Pat', 'pat@example.com')
    make_user('Sam', 'sam@example.com')
    client.post('/admin/email', data={
        'audience': 'chosen', 'user_ids': [pat.id], 'subject': 's', 'body': 'b'})
    assert [m['to'] for m in mailgun.sent] == ['Pat <pat@example.com>']
    assert mailgun.sent[0]['h:Reply-To'] == 'Matt <matt@example.com>'


def test_email_failures_are_logged_and_others_still_send(client, admin, make_user, mailgun):
    make_user('Pat', 'pat@example.com')
    make_user('Sam', 'sam@example.com')
    mailgun.fail = {'pat@': 500, 'sam@': requests.ConnectionError('down')}
    response = client.post('/admin/email', data={'audience': 'all', 'subject': 's', 'body': 'b'})
    page = response.get_data(as_text=True)
    assert 'Sent 1 email' in page
    assert 'Not sent to Pat: Mailgun returned 500' in page
    assert 'Not sent to Sam: could not reach Mailgun' in page
    assert sorted((e.to_address, e.ok) for e in EmailLog.query) == [
        ('admin@example.com', True), ('pat@example.com', False), ('sam@example.com', False)]


@pytest.mark.parametrize('data, reason', [
    ({'audience': 'all', 'subject': '', 'body': 'b'}, 'a subject and a message are required'),
    ({'audience': 'chosen', 'subject': 's', 'body': 'b'}, 'nobody matches'),
    ({'audience': 'group-999', 'subject': 's', 'body': 'b'}, 'choose who to send to'),
    ({'audience': 'all', 'subject': 's', 'body': '{{ oops'}, 'template error'),
    ({'audience': 'all', 'subject': 's', 'body': '{{ name.__class__.__mro__ }}'}, 'template error'),
])
def test_email_sends_nothing_on_bad_input(client, admin, mailgun, data, reason):
    response = client.post('/admin/email', data=data)
    assert reason in response.get_data(as_text=True)
    assert mailgun.sent == [] and EmailLog.query.count() == 0


def test_email_unconfigured(app, client, admin, mailgun):
    app.config['MAILGUN_API_KEY'] = None
    response = client.post('/admin/email', data={'audience': 'all', 'subject': 's', 'body': 'b'})
    assert b'email is not configured: missing MAILGUN_API_KEY' in response.data
    assert mailgun.sent == []


# --- Backup ---------------------------------------------------------------

def test_backup_is_a_readable_snapshot(client, admin, tmp_path):
    response = client.get('/admin/backup')
    assert response.headers['Content-Disposition'].startswith('attachment; filename=family-')
    copy = tmp_path / 'copy.db'
    copy.write_bytes(response.data)
    connection = sqlite3.connect(copy)
    assert connection.execute('SELECT email FROM users').fetchall() == [('admin@example.com',)]
    connection.close()


# --- Browse as ------------------------------------------------------------

def test_browse_as_shows_the_other_persons_view(client, admin, make_user):
    pat = make_user('Pat Example', exchange_only=True)
    assert b'>Browse<' in client.get('/admin/users').data
    response = client.post(f'/browse-as/{pat.id}')
    assert response.headers['Location'] == '/'
    page = client.get('/').get_data(as_text=True)
    assert 'Browsing as <strong>Pat Example</strong>' in page
    assert 'Family Cookbook' not in page and 'class="menu"' not in page
    assert client.get('/admin/users').status_code == 403
    profile = client.get('/profile').get_data(as_text=True)
    assert 'Pat Example' in profile and 'login link' not in profile


def test_browse_as_is_view_only_and_stops(client, admin, make_user):
    pat = make_user('Pat Example')
    client.post(f'/browse-as/{pat.id}')
    response = client.post('/profile', data={'nickname': 'Changed'})
    assert response.status_code == 302
    assert db.session.get(User, pat.id).nickname is None
    client.post('/profile/new-link')
    assert len(db.session.get(User, pat.id).active_tokens) == 1
    assert client.post('/browse-as/stop').headers['Location'] == '/admin/users'
    assert client.get('/admin/users').status_code == 200
    assert 'Browsing as' not in client.get('/').get_data(as_text=True)


def test_browse_as_needs_admin_and_an_active_person(client, make_user, sign_in):
    pat = make_user('Pat Example')
    gone = make_user('Gone Example', is_active=False)
    sign_in(make_user('Sam Example'))
    assert client.post(f'/browse-as/{pat.id}').status_code == 403
    assert 'Browsing as' not in client.get('/').get_data(as_text=True)
    sign_in(make_user('Admin Person', is_admin=True))
    client.post(f'/browse-as/{gone.id}')
    assert 'Browsing as' not in client.get('/').get_data(as_text=True)
    client.post(f'/browse-as/{pat.id}')
    pat.is_active = False
    db.session.commit()
    assert 'Admin Person' in client.get('/').get_data(as_text=True)


def test_email_preview_updates_without_sending(client, admin, make_user, mailgun):
    assert 'How it reads for Admin Person' in client.get('/admin/email').get_data(as_text=True)
    pat = make_user('Pat Example', 'pat@example.com', nickname='Patty')
    data = {'action': 'preview', 'audience': 'chosen', 'user_ids': [pat.id],
            'subject': 'Note for {{ display_name }}', 'body': 'Dear {{ display_name }}, edited text'}
    page = client.post('/admin/email', data=data).get_data(as_text=True)
    assert 'How it reads for Pat Example' in page
    assert 'Note for Patty' in page and 'Dear Patty, edited text' in page
    assert 'Dear {{ display_name }}, edited text' in page      # the draft is kept
    assert mailgun.sent == [] and EmailLog.query.count() == 0
    page = client.post('/admin/email', data={**data, 'body': '{{ oops'}).get_data(as_text=True)
    assert 'cannot be sent as written' in page and mailgun.sent == []
