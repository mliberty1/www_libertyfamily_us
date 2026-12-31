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
