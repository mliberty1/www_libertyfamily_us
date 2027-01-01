from datetime import date

import pytest

from family import exchange as exchange_app
from family.exchange import parse_grid
from family.exchange.models import (DRAFT, PUBLISHED, SETUP, Assignment, Circle, Exchange,
                                    ExchangeYear)
from family.models import Group, Household, User, db

YEAR = date.today().year
COUPLES = [('Ann', 'Art'), ('Bea', 'Bob'), ('Cat', 'Cal'), ('Dee', 'Dan')]


@pytest.fixture
def family(app, make_user):
    """Four couples, each a household, in a circle with gifts and stockings."""
    people = {}
    for pair in COUPLES:
        home = Household(name=' and '.join(pair))
        db.session.add(home)
        for name in pair:
            people[name] = make_user(f'{name} Example', f'{name.lower()}@example.com',
                                     nickname=name, household=home)
    circle = Circle(name='Maple')
    gifts = Exchange(circle=circle, name='Gifts', dollar_limit=60, item_limit=4,
                     note='Cards are welcome.')
    stockings = Exchange(circle=circle, name='Stockings', dollar_limit=40, item_limit=6)
    db.session.add_all([circle, gifts, stockings])
    db.session.commit()
    people.update(circle=circle, gifts=gifts, stockings=stockings)
    return people


def add_year(exchange, year, names, family, status=PUBLISHED, shift=2):
    """A year where each person has the one `shift` places along."""
    entry = ExchangeYear(exchange=exchange, year=year, status=status,
                         dollar_limit=exchange.dollar_limit, item_limit=exchange.item_limit,
                         note=exchange.note)
    db.session.add(entry)
    for index, name in enumerate(names):
        entry.assignments.append(Assignment(
            giver=family[name], receiver=family[names[(index + shift) % len(names)]]))
    db.session.commit()
    return entry


NAMES = [name for pair in COUPLES for name in pair]


# --- What each person sees ------------------------------------------------------------

def test_home_page_shows_who_you_have_and_the_limits(client, family, sign_in):
    add_year(family['gifts'], YEAR, NAMES, family)
    add_year(family['stockings'], YEAR, NAMES, family, shift=4)
    sign_in(family['Ann'])
    for path in ('/', '/exchange/'):
        page = client.get(path).get_data(as_text=True)
        assert f'Maple Gifts {YEAR}' in page and 'Ann, you have <strong>Bea</strong>' in page
        assert '<strong>$60</strong> limit' in page and '<strong>4</strong> items at most' in page
        assert 'Cards are welcome.' in page
        assert f'Maple Stockings {YEAR}' in page and ', you have <strong>Cat</strong>' in page
        assert '<strong>$40</strong> limit' in page and '<strong>6</strong> items at most' in page
        # Only their own: nobody else's person appears.
        assert 'Dee' not in page and 'Bob' not in page


def test_no_item_limit_shows_only_dollars(client, family, sign_in):
    family['gifts'].item_limit = None
    add_year(family['gifts'], YEAR, NAMES, family)
    sign_in(family['Ann'])
    page = client.get('/').get_data(as_text=True)
    assert '<strong>$60</strong> limit' in page and 'at most' not in page


def test_drawn_names_stay_hidden_until_published(client, family, sign_in):
    entry = add_year(family['gifts'], YEAR, NAMES, family, status=DRAFT)
    sign_in(family['Ann'])
    assert ', you have <strong>' not in client.get('/').get_data(as_text=True)
    page = client.get('/exchange/').get_data(as_text=True)
    assert ', you have <strong>' not in page and 'have not been drawn yet' in page
    assert 'Bea' not in client.get(f'/exchange/{family["gifts"].id}').get_data(as_text=True)
    entry.status = PUBLISHED
    db.session.commit()
    assert ', you have <strong>Bea</strong>' in client.get('/').get_data(as_text=True)


def test_other_years_are_not_this_years_answer(client, family, sign_in):
    add_year(family['gifts'], YEAR - 1, NAMES, family)
    add_year(family['gifts'], YEAR + 1, NAMES, family, shift=4)
    sign_in(family['Ann'])
    assert ', you have <strong>' not in client.get('/').get_data(as_text=True)
    assert 'have not been drawn yet' in client.get('/exchange/').get_data(as_text=True)


def test_full_list_is_one_click_away(client, family, sign_in):
    add_year(family['gifts'], YEAR - 1, NAMES, family, shift=4)
    add_year(family['gifts'], YEAR, NAMES, family)
    sign_in(family['Ann'])
    assert f'/exchange/{family["gifts"].id}' in client.get('/exchange/').get_data(as_text=True)
    page = client.get(f'/exchange/{family["gifts"].id}').get_data(as_text=True)
    assert f'>{YEAR}<' in page and f'>{YEAR - 1}<' in page
    assert page.index(f'>{YEAR}<') < page.index(f'>{YEAR - 1}<')
    for name in NAMES:
        assert name in page
    assert '<strong>$60</strong> limit' in page


def test_lists_are_for_people_in_the_circle(client, family, make_user, sign_in, admin):
    add_year(family['gifts'], YEAR, NAMES, family)
    path = f'/exchange/{family["gifts"].id}'
    client.post('/logout')
    assert client.get(path).status_code == 302                       # signed out
    assert client.get('/exchange/').status_code == 302
    sign_in(make_user('Other Side'))
    assert client.get(path).status_code == 403
    page = client.get('/exchange/').get_data(as_text=True)
    assert 'You are not in a gift exchange' in page and 'Maple' not in page
    assert 'Maple' not in client.get('/').get_data(as_text=True)
    sign_in(admin)
    assert client.get(path).status_code == 200
    assert client.get('/exchange/99').status_code == 404


def test_signed_up_people_see_the_circle_before_the_draw(client, family, sign_in):
    entry = ExchangeYear(exchange=family['gifts'], year=YEAR)
    db.session.add(entry)
    entry.ensure_group().set_status(family['Ann'], 'in')
    db.session.commit()
    sign_in(family['Ann'])
    page = client.get('/exchange/').get_data(as_text=True)
    assert 'have not been drawn yet' in page and 'Maple Gifts' in page


# --- Admin: set up ------------------------------------------------------------------------

ADMIN_PAGES = ['/exchange/admin', '/exchange/admin/circles/1/%d' % YEAR,
               '/exchange/admin/exchanges/1/import']


@pytest.mark.parametrize('path', ADMIN_PAGES)
def test_admin_pages_need_admin(client, family, sign_in, path):
    add_year(family['gifts'], YEAR, NAMES, family)
    assert client.get(path).status_code == 302
    sign_in(family['Ann'])
    assert client.get(path).status_code == 403


@pytest.mark.parametrize('path', ADMIN_PAGES)
def test_admin_pages_load(client, family, admin, path):
    add_year(family['gifts'], YEAR, NAMES, family)
    assert client.get(path).status_code == 200


def test_admin_creates_circle_and_exchanges(client, admin):
    client.post('/exchange/admin', data={'name': ' Oak '})
    circle = Circle.query.one()
    client.post('/exchange/admin', data={'circle_id': circle.id, 'name': 'Gifts',
                                         'dollar_limit': '$80', 'item_limit': ''})
    gifts = Exchange.query.one()
    assert (circle.name, gifts.title, gifts.dollar_limit, gifts.item_limit) == (
        'Oak', 'Oak Gifts', 80, None)
    for bad in ({'name': 'oak'}, {'name': ''}, {'circle_id': circle.id, 'name': 'gifts'},
                {'circle_id': circle.id, 'name': 'Socks', 'dollar_limit': 'lots'}):
        assert b'Not saved' in client.post('/exchange/admin', data=bad, follow_redirects=True).data
    assert (Circle.query.count(), Exchange.query.count()) == (1, 1)

    client.post(f'/exchange/admin/exchanges/{gifts.id}',
                data={'dollar_limit': '90', 'item_limit': '3', 'note': 'Keep receipts'})
    assert (gifts.dollar_limit, gifts.item_limit, gifts.note) == (90, 3, 'Keep receipts')


def test_setup_copies_limits_and_last_years_givers(client, family, admin):
    add_year(family['gifts'], YEAR - 1, NAMES[:6], family)
    family['Cal'].is_active = False
    db.session.commit()
    response = client.post(f'/exchange/admin/circles/{family["circle"].id}/setup',
                           data={'year': YEAR})
    assert response.headers['Location'] == f'/exchange/admin/circles/{family["circle"].id}/{YEAR}'
    gifts, stockings = family['gifts'].year(YEAR), family['stockings'].year(YEAR)
    assert (gifts.status, gifts.dollar_limit, gifts.item_limit, gifts.note) == (
        SETUP, 60, 4, 'Cards are welcome.')
    assert gifts.group.name == f'Maple Gifts {YEAR}'
    assert gifts.group.self_service and gifts.group.invite_only
    assert (gifts.group.app, gifts.group.year) == ('exchange', YEAR)
    # Last time's active givers are invited, and nobody is in until they say so.
    assert gifts.participants() == []
    assert [u.nickname for u in gifts.answers()['invited']] == ['Ann', 'Art', 'Bea', 'Bob', 'Cat']
    assert stockings.participants() == []                  # no earlier year to copy
    # A year entered ahead of time (a fixed rotation) is left as it is.
    ahead = add_year(family['gifts'], YEAR + 1, NAMES[:4], family)
    client.post(f'/exchange/admin/circles/{family["circle"].id}/setup', data={'year': YEAR + 1})
    assert ahead.group is None and len(ahead.participants()) == 4 and ahead.is_published
    assert family['stockings'].year(YEAR + 1).group is not None
    # Running it again changes nothing.
    gifts.group.set_status(family['Ann'], 'out')
    db.session.commit()
    client.post(f'/exchange/admin/circles/{family["circle"].id}/setup', data={'year': YEAR})
    assert ExchangeYear.query.filter_by(year=YEAR).count() == 2
    assert gifts.group.status_of(family['Ann']) == 'out'
    assert b'enter a year' in client.post(
        f'/exchange/admin/circles/{family["circle"].id}/setup', data={'year': 'soon'},
        follow_redirects=True).data


# --- Admin: draw and publish -----------------------------------------------------------------

def set_up(client, family, gift_names=NAMES, stocking_names=NAMES[:6]):
    client.post(f'/exchange/admin/circles/{family["circle"].id}/setup', data={'year': YEAR})
    gifts, stockings = family['gifts'].year(YEAR), family['stockings'].year(YEAR)
    for entry, names in ((gifts, gift_names), (stockings, stocking_names)):
        for name in names:
            entry.group.set_status(family[name], 'in')
    db.session.commit()
    return gifts, stockings


def draw(client, family):
    return client.post(f'/exchange/admin/circles/{family["circle"].id}/{YEAR}/draw',
                       follow_redirects=True)


def test_draw_follows_the_rules(client, family, admin):
    last = add_year(family['gifts'], YEAR - 1, NAMES, family)
    last_socks = add_year(family['stockings'], YEAR - 1, NAMES[:6], family, shift=4)
    gifts, stockings = set_up(client, family)
    banned = {(a.giver_id, a.receiver_id) for a in last.assignments + last_socks.assignments}
    for _ in range(5):
        assert b'Names drawn' in draw(client, family).data
        assert gifts.status == stockings.status == DRAFT
        for entry, names in ((gifts, NAMES), (stockings, NAMES[:6])):
            pairs = entry.pairs()
            ids = sorted(family[name].id for name in names)
            assert sorted(pairs) == ids == sorted(pairs.values())
            for giver_id, receiver_id in pairs.items():
                giver, receiver = db.session.get(User, giver_id), db.session.get(User, receiver_id)
                assert giver.household_id != receiver.household_id
                assert (giver_id, receiver_id) not in banned
        both = gifts.pairs()
        assert all(both[giver] != receiver for giver, receiver in stockings.pairs().items())


def test_publish_reveals_and_locks_the_list(client, family, admin, sign_in):
    gifts, stockings = set_up(client, family)
    draw(client, family)
    page = client.get(f'/exchange/admin/circles/{family["circle"].id}/{YEAR}').get_data(as_text=True)
    assert 'Drawn, not published' in page and 'Publish Gifts' in page
    client.post(f'/exchange/admin/years/{gifts.id}', data={'action': 'publish'})
    assert gifts.is_published and not gifts.group.self_service
    assert stockings.status == DRAFT and stockings.group.self_service

    # Drawing again leaves the published gifts alone and still avoids repeats.
    before = gifts.pairs()
    draw(client, family)
    assert gifts.pairs() == before
    assert all(before[giver] != receiver for giver, receiver in stockings.pairs().items())

    sign_in(family['Ann'])
    page = client.get('/').get_data(as_text=True)
    assert f'give-what">Maple Gifts {YEAR}' in page and page.count(', you have <strong>') == 1

    sign_in(admin)
    client.post(f'/exchange/admin/years/{stockings.id}', data={'action': 'publish'})
    assert b'Nothing to draw' in draw(client, family).data
    client.post(f'/exchange/admin/years/{gifts.id}', data={'action': 'unpublish'})
    assert gifts.status == DRAFT
    assert b'take it back first' in client.post(
        f'/exchange/admin/years/{stockings.id}', data={'action': 'delete'},
        follow_redirects=True).data
    client.post(f'/exchange/admin/years/{gifts.id}', data={'action': 'delete'})
    assert family['gifts'].year(YEAR) is None and Assignment.query.count() == 6


def test_draw_reports_what_is_wrong(client, family, admin):
    gifts, _ = set_up(client, family, gift_names=['Ann'], stocking_names=['Ann', 'Art'])
    assert b'needs at least two people' in draw(client, family).data
    gifts.group.set_status(family['Art'], 'in')
    db.session.commit()
    assert b'no assignment satisfies the rules' in draw(client, family).data   # only a couple
    assert gifts.status == SETUP and Assignment.query.count() == 0
    assert b'there are no assignments yet' in client.post(
        f'/exchange/admin/years/{gifts.id}', data={'action': 'publish'}, follow_redirects=True).data


def test_year_page_warns_about_households_and_couples(client, family, admin, make_user):
    gifts, stockings = set_up(client, family, stocking_names=[])
    gifts.group.set_status(make_user('Solo Person'), 'in')
    # Ann and Art, between them, have both Bea and Bob.
    gifts.set_pairs({family['Ann'].id: family['Bea'].id, family['Art'].id: family['Bob'].id})
    db.session.commit()
    page = client.get(f'/exchange/admin/circles/{family["circle"].id}/{YEAR}').get_data(as_text=True)
    assert 'No household set for Solo Person' in page
    assert 'Ann and Art have Bea and Bob' in page


def test_admin_sets_names_and_limits_by_hand(client, family, admin):
    gifts, _ = set_up(client, family, gift_names=NAMES[:4])
    ann, art, bea, bob = (family[name].id for name in NAMES[:4])
    url = f'/exchange/admin/years/{gifts.id}'
    client.post(url, data={'action': 'assign', 'giver': [ann, art, bea, bob, ''],
                           'receiver': [bea, bob, ann, art, '0']})
    assert gifts.pairs() == {ann: bea, art: bob, bea: ann, bob: art} and gifts.status == DRAFT
    for givers, receivers, reason in (
            ([ann, art], [bea, bea], b'two people have the same person'),
            ([ann, ann], [bea, bob], b'listed as a giver twice'),
            ([ann], [ann], b'has themselves'),
            ([ann], [99999], b'unknown person')):
        response = client.post(url, data={'action': 'assign', 'giver': givers,
                                          'receiver': receivers}, follow_redirects=True)
        assert reason in response.data and len(gifts.pairs()) == 4

    client.post(url, data={'action': 'limits', 'dollar_limit': '75', 'item_limit': '',
                           'note': 'New this year'})
    assert (gifts.dollar_limit, gifts.item_limit, gifts.note) == (75, None, 'New this year')
    assert family['gifts'].dollar_limit == 60                 # the usual limit is unchanged
    assert client.post(url, data={'action': 'bogus'}).status_code == 400


@pytest.mark.parametrize('dollars, items, text', [
    (60, 4, 'Spend up to $60 on at most 4 items.'), (80, None, 'Spend up to $80.'),
    (None, 1, 'Give at most 1 item.'), (None, None, '')])
def test_limits_text(dollars, items, text):
    assert ExchangeYear(dollar_limit=dollars, item_limit=items).limits_text() == text


# --- Admin: earlier years from the spreadsheet ---------------------------------------------------

SHEET = '''Christmas Gift List\t\t
Giver\t2024\t2025
Ann\tBea\tCat
Bea\tAnn\tOld Friend
Cat\tAnn\tBea
\t\t
$60 Limit - 4 Item Maximum\t\t
'''


def test_parse_grid():
    assert parse_grid(SHEET) == {
        2024: {'Ann': 'Bea', 'Bea': 'Ann', 'Cat': 'Ann'},
        2025: {'Ann': 'Cat', 'Bea': 'Old Friend', 'Cat': 'Bea'}}
    assert parse_grid('Giver,2020\nAnn,Bea\n') == {2020: {'Ann': 'Bea'}}
    for bad in ('', 'Giver\tRecipient\nAnn\tBea', 'Giver\t2024\n', 'x\t2024\nAnn\tBea\nAnn\tCat'):
        with pytest.raises(ValueError):
            parse_grid(bad)


def test_enter_earlier_years(client, family, admin):
    url = f'/exchange/admin/exchanges/{family["gifts"].id}/import'
    page = client.post(url, data={'grid': SHEET}).get_data(as_text=True)
    assert 'Found 2 years' in page and 'Old Friend' in page
    assert ExchangeYear.query.count() == 0                    # nothing entered yet

    names = ['Ann', 'Bea', 'Cat', 'Old Friend']               # sorted, as on the page
    form = {'grid': SHEET, 'confirmed': '1'}
    form.update({f'person-{i}': family[name].id for i, name in enumerate(names[:3])})
    response = client.post(url, data=form, follow_redirects=True)
    assert b'Choose a person for each name' in response.data and ExchangeYear.query.count() == 0

    # 2024 breaks the one-each rule: Bea and Cat both have Ann.
    response = client.post(url, data=dict(form, **{'person-3': 'new'}), follow_redirects=True)
    assert b'in Maple Gifts 2024 two people have the same person' in response.data
    assert ExchangeYear.query.count() == 0 and User.query.filter_by(name='Old Friend').count() == 0

    fixed = SHEET.replace('Cat\tAnn\tBea', 'Cat\tCal\tBea')
    form.update(grid=fixed)
    names = ['Ann', 'Bea', 'Cal', 'Cat', 'Old Friend']
    form = {'grid': fixed, 'confirmed': '1', 'person-4': 'new'}
    form.update({f'person-{i}': family[name].id for i, name in enumerate(names[:4])})
    response = client.post(url, data=form, follow_redirects=True)
    assert b'Entered 2024, 2025.' in response.data
    friend = User.query.filter_by(name='Old Friend').one()
    assert not friend.is_active and friend.tokens == []
    entry = family['gifts'].year(2025)
    assert entry.is_published and entry.group is None and entry.dollar_limit == 60
    assert entry.pairs() == {family['Ann'].id: family['Cat'].id, family['Bea'].id: friend.id,
                             family['Cat'].id: family['Bea'].id}
    assert [u.nickname for u in entry.participants()] == ['Ann', 'Bea', 'Cat']

    # Again: existing years are left alone unless asked.
    form['person-4'] = friend.id
    assert b'Left alone, already entered: 2024, 2025.' in client.post(
        url, data=form, follow_redirects=True).data
    assert b'Entered 2024, 2025.' in client.post(
        url, data=dict(form, replace='1'), follow_redirects=True).data
    assert (ExchangeYear.query.count(), Assignment.query.count()) == (2, 6)
    assert Group.query.filter_by(app='exchange').count() == 0


def test_history_makes_last_year_off_limits(client, family, admin):
    add_year(family['gifts'], YEAR - 3, NAMES, family, shift=4)
    add_year(family['gifts'], YEAR - 1, NAMES, family)
    history = exchange_app._history(family['circle'], YEAR)
    ages = {age for _, _, _, age in history}
    assert ages == {0, 1}                                     # a skipped year does not age it
    assert (family['gifts'].id, family['Ann'].id, family['Bea'].id, 0) in history


# --- Admin: a prepared file ---------------------------------------------------------------------

def history_file(family, **changes):
    ann, art, bea, bob = (family[name] for name in NAMES[:4])
    data = {
        'people': {str(user.id): user.name for user in (ann, art, bea, bob)},
        'circles': [
            {'name': 'Maple', 'exchanges': [{
                'name': 'Gifts', 'dollar_limit': 70, 'item_limit': 5, 'note': 'From the file',
                'years': {'2020': {str(ann.id): bea.id, str(bea.id): ann.id},
                          '2021': {str(ann.id): bob.id, str(bob.id): ann.id}}}]},
            {'name': 'Birch', 'exchanges': [{
                'name': 'Gifts', 'dollar_limit': 80, 'item_limit': None, 'note': None,
                'years': {str(YEAR): {str(art.id): bob.id, str(bob.id): art.id}}}]}]}
    data.update(changes)
    return data


def upload(client, data, **form):
    import io
    import json
    body = data if isinstance(data, bytes) else json.dumps(data).encode()
    return client.post('/exchange/admin/import-file', follow_redirects=True,
                       data=dict(form, file=(io.BytesIO(body), 'history.json')),
                       content_type='multipart/form-data')


def test_load_a_prepared_file(client, family, admin, sign_in):
    add_year(family['gifts'], 2020, NAMES[:4], family)
    response = upload(client, history_file(family))
    assert b'Entered 2 years. Left 1 alone that already had names.' in response.data
    gifts = family['gifts']
    assert (gifts.dollar_limit, gifts.note) == (60, 'Cards are welcome.')   # existing: kept
    assert len(gifts.year(2020).pairs()) == 4
    assert gifts.year(2021).pairs() == {family['Ann'].id: family['Bob'].id,
                                        family['Bob'].id: family['Ann'].id}
    assert gifts.year(2021).is_published and gifts.year(2021).dollar_limit == 60
    birch = Circle.query.filter_by(name='Birch').one().exchanges[0]
    assert (birch.title, birch.dollar_limit, birch.item_limit) == ('Birch Gifts', 80, None)

    response = upload(client, history_file(family), replace='1')
    assert b'Entered 3 years.' in response.data
    assert (gifts.dollar_limit, gifts.item_limit, gifts.note) == (70, 5, 'From the file')
    assert len(gifts.year(2020).pairs()) == 2
    assert (Circle.query.count(), Exchange.query.count()) == (2, 3)

    sign_in(family['Art'])
    page = client.get('/').get_data(as_text=True)
    assert f'Birch Gifts {YEAR}' in page and 'Art, you have <strong>Bob</strong>' in page
    assert '<strong>$80</strong> limit' in page
    assert upload(client, history_file(family)).status_code == 403


def test_bad_files_change_nothing(client, family, admin):
    good = history_file(family)
    wrong_name = history_file(family)
    wrong_name['people'][str(family['Ann'].id)] = 'Somebody Else'
    unnamed = history_file(family)
    del unnamed['people'][str(family['Bob'].id)]
    doubled = history_file(family)
    doubled['circles'][0]['exchanges'][0]['years']['2020'][str(family['Art'].id)] = family['Bea'].id
    bad_limit = history_file(family)
    bad_limit['circles'][1]['exchanges'][0]['dollar_limit'] = 'eighty'
    for data, reason in ((b'not json', b'the file is not JSON'),
                         ({'circles': []}, b'not laid out as expected'),
                         ([1, 2], b'not laid out as expected'),
                         (wrong_name, b'should be Somebody Else but is Ann Example here'),
                         (unnamed, b'uses people the file does not name'),
                         (doubled, b'two people have the same person'),
                         (bad_limit, b'a limit must be a whole number'),
                         (dict(good, people={'99999': 'Nobody'}), b'but is nobody here')):
        response = upload(client, data)
        assert reason in response.data, reason
        assert ExchangeYear.query.count() == 0 and Circle.query.count() == 1
    assert b'choose a file' in client.post('/exchange/admin/import-file',
                                           follow_redirects=True).data


# --- Signing up, and the emails ---------------------------------------------------------------

@pytest.fixture
def open_year(client, family, admin):
    """A year set up with Ann, Art, and Bea invited to gifts; Ann and Art to stockings."""
    client.post(f'/exchange/admin/circles/{family["circle"].id}/setup', data={'year': YEAR})
    gifts, stockings = family['gifts'].year(YEAR), family['stockings'].year(YEAR)
    for entry, names in ((gifts, ['Ann', 'Art', 'Bea']), (stockings, ['Ann', 'Art'])):
        for name in names:
            entry.group.set_status(family[name], 'invited')
    db.session.commit()
    return gifts, stockings


def answer(client, entry, status, **extra):
    return client.post(f'/groups/{entry.group_id}/membership', data=dict(status=status, **extra))


def test_invited_people_answer_at_the_top_of_the_front_page(client, family, open_year, sign_in):
    gifts, stockings = open_year
    sign_in(family['Ann'])
    page = client.get('/').get_data(as_text=True)
    assert f'Are you in for {YEAR}?' in page and page.count('Please answer') == 2
    assert 'Maple Gifts' in page and '$60 limit, 4 items at most' in page
    assert 'Maple Stockings' in page and '$40 limit, 6 items at most' in page
    assert 'Your sign-ups' not in page                  # not repeated in the general table
    assert page.index('Are you in for') < page.rindex('Family Cookbook')

    assert answer(client, gifts, 'in').headers['Location'] == '/'
    response = answer(client, stockings, 'out', next='/exchange/')
    assert response.headers['Location'] == '/exchange/'
    assert answer(client, stockings, 'out', next='//evil.example').headers['Location'] == '/'
    page = client.get('/exchange/').get_data(as_text=True)
    assert 'You are in' in page and 'You are out' in page and 'Please answer' not in page
    assert gifts.participants() == [family['Ann']]
    assert [u.nickname for u in stockings.answers()['out']] == ['Ann']
    answer(client, stockings, 'in')                     # a change of mind
    assert stockings.participants() == [family['Ann']]
    assert answer(client, gifts, 'invited').status_code == 400


def test_only_invited_people_can_sign_up(client, family, open_year, sign_in):
    gifts, stockings = open_year
    sign_in(family['Bea'])                              # gifts only
    page = client.get('/').get_data(as_text=True)
    assert 'Maple Gifts' in page and 'Maple Stockings' not in page
    assert answer(client, stockings, 'in').status_code == 400
    sign_in(family['Dee'])                              # not invited at all
    page = client.get('/').get_data(as_text=True)
    assert 'Are you in' not in page and 'Maple' not in page
    assert answer(client, gifts, 'in').status_code == 400
    assert gifts.participants() == [] and gifts.group.status_of(family['Dee']) is None


def test_sign_up_closes_when_published(client, family, open_year, sign_in, admin):
    gifts, _ = open_year
    for name in ('Ann', 'Bea'):
        gifts.group.set_status(family[name], 'in')
    gifts.set_pairs({family['Ann'].id: family['Bea'].id, family['Bea'].id: family['Ann'].id})
    db.session.commit()
    client.post(f'/exchange/admin/years/{gifts.id}', data={'action': 'publish'})
    sign_in(family['Ann'])
    page = client.get('/').get_data(as_text=True)
    assert ', you have <strong>Bea</strong>' in page
    assert f'Are you in for {YEAR}?' in page and 'Maple Stockings' in page   # still open
    assert page.count('signup-row') == 1
    assert answer(client, gifts, 'out').status_code == 400
    assert gifts.group.status_of(family['Ann']) == 'in'


def test_year_page_shows_who_has_answered(client, family, open_year):
    gifts, _ = open_year
    gifts.group.set_status(family['Ann'], 'in')
    gifts.group.set_status(family['Art'], 'out')
    db.session.commit()
    page = client.get(f'/exchange/admin/circles/{family["circle"].id}/{YEAR}').get_data(as_text=True)
    assert '<strong>In (1)</strong>: Ann.' in page and '<strong>Out (1)</strong>: Art.' in page
    assert '<strong>No answer yet (1)</strong>: Bea.' in page
    assert 'Still to answer: Ann, Art, Bea.' in page    # Ann and Art for stockings


def test_admin_invites_on_the_group_page(client, family, open_year):
    gifts, _ = open_year
    page = client.get(f'/admin/groups/{gifts.group_id}').get_data(as_text=True)
    assert 'Invited, no answer' in page and 'Only people invited below can answer' in page
    form = {'name': gifts.group.name, 'app': 'exchange', 'year': YEAR, 'self_service': '1',
            'invite_only': '1', f'member-{family["Dee"].id}': 'invited',
            f'member-{family["Bea"].id}': '', f'member-{family["Ann"].id}': 'in'}
    client.post(f'/admin/groups/{gifts.group_id}', data=form)
    assert gifts.group.status_of(family['Dee']) == 'invited'
    assert gifts.group.status_of(family['Bea']) is None
    assert gifts.group.status_of(family['Ann']) == 'in' and gifts.group.invite_only


@pytest.fixture
def outbox(client, monkeypatch):
    sent = []
    monkeypatch.setattr('family.mail._post',
                        lambda to, subject, body: sent.append((to, subject, body)))
    client.application.config.update(MAILGUN_API_KEY='k', MAILGUN_DOMAIN='d', EMAIL_FROM='f')
    return sent


def email(client, family, kind, **form):
    url = f'/exchange/admin/circles/{family["circle"].id}/{YEAR}/email?kind={kind}'
    if not form:
        page = client.get(url).get_data(as_text=True)
        import html
        import re
        form = {'subject': html.unescape(re.search(r'name="subject"[^>]*value="([^"]*)"', page)[1]),
                'body': html.unescape(re.search(r'<textarea[^>]*>(.*?)</textarea>', page, re.S)[1])}
    return client.post(url, data=dict(form, kind=kind), follow_redirects=True)


def test_invitation_and_reminder_emails(client, family, open_year, outbox):
    gifts, stockings = open_year
    page = client.get(f'/exchange/admin/circles/{family["circle"].id}/{YEAR}/email?kind=invite')
    page = page.get_data(as_text=True)
    assert 'Goes to 3: Ann Example, Art Example, Bea Example.' in page
    assert 'How it reads for Ann Example' in page and '- Gifts ($60 limit, 4 items at most)' in page

    url = f'/exchange/admin/circles/{family["circle"].id}/{YEAR}/email'
    page = client.post(url, data={'kind': 'invite', 'action': 'preview', 'subject': 'New {{ year }}',
                                  'body': 'Edited for {{ display_name }}'}).get_data(as_text=True)
    assert f'New {YEAR}' in page and 'Edited for Ann' in page and outbox == []

    assert b'Sent 3 email(s).' in email(client, family, 'invite').data
    to, subject, body = outbox[0]
    assert to == 'Ann Example <ann@example.com>' and subject == f'Maple {YEAR} gift exchange: are you in?'
    assert '- Gifts ($60 limit, 4 items at most)\n- Stockings ($40 limit, 6 items at most)' in body
    assert f'/login?token={family["Ann"].tokens[0].token}' in body and 'Hello Ann,' in body
    assert 'Stockings' not in outbox[2][2]              # Bea is asked about gifts only

    # A reminder goes only to those who still owe an answer.
    del outbox[:]
    gifts.group.set_status(family['Ann'], 'in')
    stockings.group.set_status(family['Ann'], 'out')
    gifts.group.set_status(family['Bea'], 'out')
    db.session.commit()
    assert b'Sent 1 email(s).' in email(client, family, 'remind').data
    assert outbox[0][0].startswith('Art Example')
    # Someone who declined everything gets no further invitation.
    del outbox[:]
    email(client, family, 'invite')
    assert [to.split(' <')[0] for to, _, _ in outbox] == ['Ann Example', 'Art Example']


def test_results_email_says_who_each_person_has(client, family, open_year, outbox):
    gifts, stockings = open_year
    assert b'there is nobody to send to' in email(
        client, family, 'results', subject='s', body='b').data
    for entry, names in ((gifts, ['Ann', 'Bea', 'Cat']), (stockings, ['Ann', 'Cat'])):
        entry.set_pairs({family[a].id: family[b].id for a, b in zip(names, names[1:] + names[:1])})
    gifts.status = PUBLISHED
    db.session.commit()
    assert b'Sent 3 email(s).' in email(client, family, 'results').data
    bodies = {to.split(' ')[0]: body for to, _, body in outbox}
    assert set(bodies) == {'Ann', 'Bea', 'Cat'}
    assert 'Gifts: you have Bea ($60 limit, 4 items at most)' in bodies['Ann']
    assert 'Stockings' not in bodies['Ann']             # drawn but not published
    assert 'you have Cat' in bodies['Bea'] and 'Bea' not in bodies['Cat'].replace('Hello', '')
    assert f'/login?token={family["Cat"].tokens[0].token}' in bodies['Cat']

    stockings.status = PUBLISHED
    db.session.commit()
    del outbox[:]
    email(client, family, 'results')
    body = next(body for to, _, body in outbox if to.startswith('Ann'))
    assert 'Gifts: you have Bea ($60 limit, 4 items at most)\nStockings: you have Cat ($40' in body


def test_email_page_needs_admin_and_a_known_kind(client, family, open_year, sign_in):
    base = f'/exchange/admin/circles/{family["circle"].id}/{YEAR}/email'
    assert client.get(base + '?kind=bogus').status_code == 404
    assert client.get(f'/exchange/admin/circles/{family["circle"].id}/1999/email?kind=invite'
                      ).status_code == 404
    assert b'a subject and a message are required' in email(
        client, family, 'invite', subject=' ', body=' ').data
    assert b'Nothing sent: template error' in email(
        client, family, 'invite', subject='x', body='{{ oops').data
    sign_in(family['Ann'])
    assert client.get(base + '?kind=invite').status_code == 403
