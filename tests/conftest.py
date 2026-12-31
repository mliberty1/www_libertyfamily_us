import pytest
from flask_migrate import upgrade

from family import create_app
from family.models import User, db

DEPLOY_TOKEN = 'test-deploy-token'


@pytest.fixture
def app(tmp_path):
    app = create_app({
        'TESTING': True,
        'WTF_CSRF_ENABLED': False,
        'DATABASE_PATH': str(tmp_path / 'family.db'),
        'DEPLOY_TOKEN': DEPLOY_TOKEN,
        'GIT_SHA': 'abc123',
        'MAILGUN_API_KEY': 'key-test',
        'MAILGUN_DOMAIN': 'mg.example.com',
        'EMAIL_FROM': 'Family <family@example.com>',
    })
    with app.app_context():
        upgrade()  # the real schema, including the hand-written cookbook SQL
        yield app
        db.session.remove()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def make_user(app):
    def make(name, email=None, **fields):
        user = User(name=name, email=email, **fields)
        db.session.add(user)
        user.issue_token()
        db.session.commit()
        return user
    return make


@pytest.fixture
def sign_in(client):
    def do(user):
        response = client.get(f'/login?token={user.active_tokens[-1].token}')
        assert response.status_code == 302
        return client
    return do


@pytest.fixture
def admin(make_user, sign_in):
    user = make_user('Admin Person', 'admin@example.com', is_admin=True)
    sign_in(user)
    return user
