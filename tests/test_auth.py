from family.models import LoginToken, User, db, utcnow


def test_link_login_redirects_to_clean_url(client, make_user):
    user = make_user('Pat Example', 'pat@example.com', nickname='Patty')
    response = client.get(f'/login?token={user.tokens[0].token}')
    assert response.status_code == 302
    assert response.headers['Location'] == '/'
    page = client.get('/').get_data(as_text=True)
    assert 'Patty' in page and 'Sign out' in page


def test_pasted_token_login(client, make_user):
    user = make_user('Pat Example')
    response = client.post('/login', data={'token': f' {user.tokens[0].token} '})
    assert response.status_code == 302
    assert client.get('/profile').status_code == 200


def test_bad_token_rejected(client, make_user):
    make_user('Pat Example')
    response = client.get('/login?token=nope')
    assert response.status_code == 200
    assert b'not valid' in response.data
    assert client.get('/profile').status_code == 302


def test_revoked_token_and_inactive_user_cannot_login(client, make_user):
    revoked = make_user('Revoked')
    revoked.tokens[0].revoked_at = utcnow()
    inactive = make_user('Inactive', is_active=False)
    db.session.commit()
    for user in (revoked, inactive):
        assert b'not valid' in client.get(f'/login?token={user.tokens[0].token}').data


def test_session_ends_when_user_deactivated(make_user, sign_in):
    user = make_user('Pat Example')
    client = sign_in(user)
    assert client.get('/profile').status_code == 200
    user.is_active = False
    db.session.commit()
    assert client.get('/profile').status_code == 302


def test_login_required_returns_to_page(client, make_user):
    user = make_user('Pat Example')
    response = client.get('/profile')
    assert response.headers['Location'] == '/login?next=/profile'
    response = client.get(f'/login?token={user.tokens[0].token}&next=/profile')
    assert response.headers['Location'] == '/profile'


def test_next_must_be_local(client, make_user):
    user = make_user('Pat Example')
    for target in ('https://evil.example/', '//evil.example/', '/\\evil.example'):
        response = client.get('/login', query_string={
            'token': user.tokens[0].token, 'next': target})
        assert response.headers['Location'] == '/'


def test_logout_is_post_only(make_user, sign_in):
    client = sign_in(make_user('Pat Example'))
    assert client.get('/logout').status_code == 405
    assert client.post('/logout').status_code == 302
    assert client.get('/profile').status_code == 302


def test_profile_update(make_user, sign_in):
    user = make_user('Pat Example', 'pat@example.com')
    client = sign_in(user)
    client.post('/profile', data={'nickname': ' Patty ', 'email': 'New@Example.com'})
    assert (user.nickname, user.email) == ('Patty', 'new@example.com')
    client.post('/profile', data={'nickname': '', 'email': ''})
    assert (user.nickname, user.email) == (None, None)


def test_profile_rejects_bad_or_taken_email(make_user, sign_in):
    make_user('Other', 'taken@example.com')
    user = make_user('Pat Example', 'pat@example.com')
    client = sign_in(user)
    for email in ('taken@example.com', 'not-an-email'):
        response = client.post('/profile', data={'email': email})
        assert b'Not saved' in response.data
        db.session.refresh(user)
        assert user.email == 'pat@example.com'


def test_new_link_revokes_old_and_keeps_session(client, make_user, sign_in):
    user = make_user('Pat Example')
    user.issue_token(source='cookbook', token='legacy-cookbook-token')
    db.session.commit()
    old = [t.token for t in user.tokens]
    sign_in(user)
    assert client.post('/profile/new-link').status_code == 302
    assert client.get('/profile').status_code == 200
    assert len(user.active_tokens) == 1
    assert user.active_tokens[0].token not in old
    for token in old:
        assert LoginToken.find_valid(token) is None


def test_login_token_prefers_hub_then_creates(app):
    user = User(name='Pat Example')
    db.session.add(user)
    user.issue_token(source='bowl', token='bowl-token')
    assert user.login_token().token == 'bowl-token'
    hub = user.issue_token()
    user.issue_token(source='cookbook', token='cookbook-token')
    assert user.login_token() is hub
    lonely = User(name='No Tokens')
    db.session.add(lonely)
    assert lonely.login_token().source == 'hub'


def test_profile_keeps_a_shared_email(make_user, sign_in):
    make_user('Sam Example', 'home@example.com')
    user = make_user('Pat Example', 'home@example.com')
    client = sign_in(user)
    client.post('/profile', data={'nickname': 'Patty', 'email': 'home@example.com'})
    db.session.refresh(user)
    assert (user.nickname, user.email) == ('Patty', 'home@example.com')
