import threading

import pytest

from family import DEV_SECRET_KEY, core, create_app

from conftest import DEPLOY_TOKEN as TOKEN


@pytest.fixture
def shutdowns(monkeypatch):
    """Replace the real SIGTERM with a recorder and fire it immediately."""
    calls = []
    monkeypatch.setattr(core, '_shutdown_server', lambda: calls.append(True))
    monkeypatch.setattr(core, 'SHUTDOWN_DELAY_S', 0)
    return calls


def test_index(client):
    response = client.get('/')
    assert response.status_code == 200
    assert b'<h1>Family</h1>' in response.data


def test_healthz_reports_commit(client):
    assert client.get('/healthz').get_json() == {'status': 'ok', 'git_sha': 'abc123'}


def test_webhook_absent_without_token(app, client, shutdowns):
    app.config['DEPLOY_TOKEN'] = None
    assert client.post('/webhook/update').status_code == 404
    assert not shutdowns


@pytest.mark.parametrize('header', [
    None,
    'Bearer wrong',
    'Basic ' + TOKEN,
    'Bearer',
    'Bearer caf\u00e9',
])
def test_webhook_rejects_bad_credentials(client, shutdowns, header):
    headers = {'Authorization': header.encode()} if header else {}
    assert client.post('/webhook/update', headers=headers).status_code == 401
    assert not shutdowns


def test_webhook_get_not_allowed(client):
    assert client.get('/webhook/update').status_code == 405


def test_webhook_accepts_token_and_shuts_down(client, shutdowns):
    response = client.post('/webhook/update', headers={'Authorization': f'Bearer {TOKEN}'})
    assert response.status_code == 202
    assert response.get_json() == {'status': 'restarting', 'git_sha': 'abc123'}
    for thread in threading.enumerate():
        if isinstance(thread, threading.Timer):
            thread.join(5)
    assert shutdowns == [True]


def test_secret_key_required_in_production(monkeypatch, tmp_path):
    monkeypatch.setenv('DATABASE_PATH', str(tmp_path / 'family.db'))
    monkeypatch.delenv('SECRET_KEY', raising=False)
    monkeypatch.delenv('FLASK_ENV', raising=False)
    with pytest.raises(RuntimeError):
        create_app()


def test_secret_key_dev_fallback(monkeypatch, tmp_path):
    monkeypatch.setenv('DATABASE_PATH', str(tmp_path / 'family.db'))
    monkeypatch.delenv('SECRET_KEY', raising=False)
    monkeypatch.setenv('FLASK_ENV', 'development')
    assert create_app().config['SECRET_KEY'] == DEV_SECRET_KEY


def test_webhook_is_exempt_from_csrf_but_forms_are_not(app, client, shutdowns):
    app.config['WTF_CSRF_ENABLED'] = True
    assert client.post('/login', data={'token': 'x'}).status_code == 400
    response = client.post('/webhook/update', headers={'Authorization': f'Bearer {TOKEN}'})
    assert response.status_code == 202


def test_index_signed_out_lists_apps(client):
    page = client.get('/').get_data(as_text=True)
    assert 'Family Cookbook' in page and 'Sign in' in page


def test_menu_lists_the_apps(client, make_user, sign_in):
    page = client.get('/').get_data(as_text=True)                  # signed out
    assert 'class="menu"' in page and 'Sign in' in page
    sign_in(make_user('Pat Example'))
    page = client.get('/profile').get_data(as_text=True)
    menu = page[page.index('class="menu"'):page.index('</details>')]
    for link in ('/cookbook/', '/bowl/', '/games/', '/exchange/', '/profile', 'Sign out'):
        assert link in menu
    assert 'Scorecards and history' in client.get('/').get_data(as_text=True)


def test_exchange_only_people_see_just_the_gift_exchange(client, make_user, sign_in, admin):
    user = make_user('Ron Example')
    client.post(f'/admin/users/{user.id}', data={'name': user.name, 'is_active': '1',
                                                'exchange_only': '1'})
    assert user.exchange_only
    assert 'Gift exchanges only' in client.get(f'/admin/users/{user.id}').get_data(as_text=True)
    sign_in(user)
    for path in ('/', '/exchange/', '/profile'):
        page = client.get(path).get_data(as_text=True)
        assert 'class="menu"' not in page and 'Sign out' in page
        for hidden in ('/cookbook/', '/bowl/', '/games/', 'Bowl Pool', 'Cookbook'):
            assert hidden not in page
    assert 'Gift Exchanges' in client.get('/').get_data(as_text=True)
    # Unticking brings everything back.
    sign_in(admin)
    client.post(f'/admin/users/{user.id}', data={'name': user.name, 'is_active': '1'})
    assert not user.exchange_only


def test_site_icon_and_home_screen_install(client):
    page = client.get('/').get_data(as_text=True)
    assert '<link rel="manifest" href="/manifest.json" crossorigin="use-credentials">' in page
    paths = ['/static/favicon.svg', '/static/app-icon-180.png']
    assert all(f'href="{path}"' in page for path in paths)
    manifest = client.get('/manifest.json').get_json()
    assert (manifest['display'], manifest['start_url']) == ('standalone', '/')
    for path in paths + [icon['src'] for icon in manifest['icons']]:
        assert client.get(path).status_code == 200
    assert 'rel="manifest"' in client.get('/games/oh-hell').get_data(as_text=True)


def test_home_screen_icon_opens_a_signed_in_persons_link(app, client, make_user, sign_in):
    pat = make_user('Pat Example')
    sign_in(pat)
    response = client.get('/manifest.json')
    assert 'no-store' in response.headers['Cache-Control']
    manifest = response.get_json()
    assert manifest['start_url'] == f'/login?token={pat.active_tokens[-1].token}'
    assert manifest['id'] == '/'

    fresh = app.test_client()                     # the installed app: no session yet
    assert fresh.get(manifest['start_url']).headers['Location'] == '/'
    assert 'Welcome, Pat Example' in fresh.get('/').get_data(as_text=True)
    # Later launches open the same link, and are quiet.
    assert fresh.get(manifest['start_url']).headers['Location'] == '/'
    page = fresh.get('/').get_data(as_text=True)
    assert 'Pat Example' in page and 'Welcome' not in page


def test_browsing_as_someone_gives_a_plain_manifest(client, admin, make_user):
    pat = make_user('Pat Example')
    client.post(f'/browse-as/{pat.id}')
    assert client.get('/manifest.json').get_json()['start_url'] == '/'


def test_help_page_and_menu_link(client, make_user, sign_in):
    assert 'href="/help">Help</a>' in client.get('/').get_data(as_text=True)
    page = client.get('/help').get_data(as_text=True)
    assert 'Add to Home Screen' in page and 'Android' in page
    assert 'You are not signed in' in page
    sign_in(make_user('Pat Example', exchange_only=True))
    assert 'href="/help">Help</a>' in client.get('/').get_data(as_text=True)
    page = client.get('/help').get_data(as_text=True)
    assert 'signed in as Pat Example' in page and 'You are not signed in' not in page
