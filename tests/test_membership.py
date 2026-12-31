import pytest

from family.models import Group, db


@pytest.fixture
def group(app):
    group = Group(name='Gift exchange 2027', app='exchange', year=2027, self_service=True)
    db.session.add(group)
    db.session.commit()
    return group


def test_opt_in_and_out(group, make_user, sign_in):
    user = make_user('Pat Example')
    client = sign_in(user)
    assert 'Not answered' in client.get('/').get_data(as_text=True)
    client.post(f'/groups/{group.id}/membership', data={'status': 'in'})
    assert group.status_of(user) == 'in'
    assert group.members() == [user]
    client.post(f'/groups/{group.id}/membership', data={'status': 'out'})
    assert group.status_of(user) == 'out'
    assert group.members() == []


def test_requires_login(client, group):
    assert client.post(f'/groups/{group.id}/membership', data={'status': 'in'}).status_code == 302


def test_rejects_closed_group_and_bad_status(group, make_user, sign_in):
    user = make_user('Pat Example')
    client = sign_in(user)
    assert client.post(f'/groups/{group.id}/membership', data={'status': 'maybe'}).status_code == 400
    group.self_service = False
    db.session.commit()
    assert client.post(f'/groups/{group.id}/membership', data={'status': 'in'}).status_code == 400
    assert group.status_of(user) is None
    assert client.post('/groups/999/membership', data={'status': 'in'}).status_code == 404


def test_closed_group_shown_only_to_its_members(group, make_user, sign_in):
    group.self_service = False
    user = make_user('Pat Example')
    db.session.commit()
    client = sign_in(user)
    assert group.name not in client.get('/').get_data(as_text=True)
    group.set_status(user, 'in')
    db.session.commit()
    page = client.get('/').get_data(as_text=True)
    assert group.name in page and 'Opt out' not in page


def test_inactive_people_are_not_members(group, make_user):
    user = make_user('Pat Example', is_active=False)
    group.set_status(user, 'in')
    db.session.commit()
    assert group.members() == []


def test_set_status_none_removes_and_rejects_unknown(group, make_user):
    user = make_user('Pat Example')
    group.set_status(user, 'in')
    db.session.commit()
    group.set_status(user, None)
    db.session.commit()
    assert group.status_of(user) is None
    with pytest.raises(ValueError):
        group.set_status(user, 'maybe')
