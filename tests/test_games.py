from datetime import date

import pytest

from family.games import oh_hell
from family.games.models import GamePlayer, GameResult


def game(players, client_id='oh-hell-test-1', bids=None, takes=None, **extra):
    """A finished game as the scorecard sends it. By default everyone bids 0;
    the first player takes every trick and the rest make their bid."""
    count = len(players)
    rounds = []
    for index, cards in enumerate(oh_hell.card_counts(count)):
        rounds.append({'bids': (bids or {}).get(index, [0] * count),
                       'takes': (takes or {}).get(index, [cards] + [0] * (count - 1))})
    return dict({'client_id': client_id, 'played_on': '2026-12-25', 'event': 'Christmas 2026',
                 'players': players, 'rounds': rounds}, **extra)


def names(*people):
    return [{'name': name, 'user_id': None} for name in people]


@pytest.fixture
def player(make_user, sign_in):
    user = make_user('Pat Example', 'pat@example.com', nickname='Patty')
    sign_in(user)
    return user


# --- Rules ----------------------------------------------------------------------

def test_card_counts_fit_one_deck():
    assert oh_hell.card_counts(3) == [10, 9, 8, 7, 6, 5, 4, 3, 2, 1]
    assert oh_hell.card_counts(5) == [10, 9, 8, 7, 6, 5, 4, 3, 2, 1]
    assert oh_hell.card_counts(7) == [7, 7, 7, 7, 6, 5, 4, 3, 2, 1]
    assert oh_hell.card_counts(12) == [4, 4, 4, 4, 4, 4, 4, 3, 2, 1]


@pytest.mark.parametrize('bid, take, points', [(3, 3, 13), (0, 0, 10), (3, 2, 0), (2, 5, 5)])
def test_score(bid, take, points):
    assert oh_hell.score(bid, take) == points


def test_check_rounds_totals():
    detail, totals = oh_hell.check_rounds(game(names('A', 'B', 'C'))['rounds'], 3)
    assert totals == [55, 100, 100]      # A: 10+9+...+1 overtricks; B, C: ten made zero bids
    assert detail[0] == {'cards': 10, 'bids': [0, 0, 0], 'takes': [10, 0, 0]}
    rows = oh_hell.running_totals(detail)
    assert rows[1] == (9, [(0, 9, 19), (0, 0, 20), (0, 0, 20)])


# --- Pages ------------------------------------------------------------------------

def test_landing_page_lists_games(client, make_user, sign_in):
    page = client.get('/games/').get_data(as_text=True)
    assert 'Oh Hell' in page and '/games/oh-hell' in page
    assert '/games/history' not in page and 'Sign in' in page
    sign_in(make_user('Pat Example'))
    assert '/games/history' in client.get('/games/').get_data(as_text=True)
    assert '/games/' in client.get('/').get_data(as_text=True)


def test_scorecard_gives_names_only_when_signed_in(client, make_user, sign_in):
    pat = make_user('Pat Example', nickname='Patty')
    make_user('Gone Example', is_active=False)
    page = client.get('/games/oh-hell').get_data(as_text=True)
    assert 'Oh Hell' in page and '"signedIn": false' in page
    assert 'Patty' not in page and 'Example' not in page and '"saveUrl"' not in page

    sign_in(pat)
    page = client.get('/games/oh-hell').get_data(as_text=True)
    assert '"signedIn": true' in page and f'{{"id": {pat.id}, "name": "Patty"}}' in page
    assert 'Gone' not in page and '/games/oh-hell/save' in page


def test_short_names_that_clash_use_full_names(make_user, app):
    make_user('Sam Example', nickname='Sam')
    make_user('Sam Other', nickname='Sam')
    from family.games import family_names
    assert [p['name'] for p in family_names()] == ['Sam Example', 'Sam Other']


# --- Saving -----------------------------------------------------------------------

def test_save_needs_sign_in(client):
    response = client.post('/games/oh-hell/save', json=game(names('A', 'B', 'C')))
    assert response.status_code == 401 and GameResult.query.count() == 0


def test_save_and_correct_a_game(client, player, make_user):
    sam = make_user('Sam Example')
    people = [{'name': 'Patty', 'user_id': player.id}, {'name': 'Sam', 'user_id': sam.id},
              {'name': 'Guest', 'user_id': None}]
    data = client.post('/games/oh-hell/save', json=game(people)).get_json()
    result = GameResult.query.one()
    assert data == {'success': True, 'url': f'/games/history/{result.id}'}
    assert (result.game, result.played_on, result.event) == ('oh_hell', date(2026, 12, 25),
                                                             'Christmas 2026')
    assert result.recorded_by == player
    assert [(p.name, p.user, p.score) for p in result.players] == [
        ('Patty', player, 55), ('Sam', sam, 100), ('Guest', None, 100)]
    assert [(rank, p.name) for rank, p in result.standings()] == [
        (1, 'Sam'), (1, 'Guest'), (3, 'Patty')]

    # A correction to the last round replaces the stored game.
    fixed = game(people, bids={9: [1, 0, 0]}, takes={9: [1, 0, 0]}, event='')
    assert client.post('/games/oh-hell/save', json=fixed).get_json()['success']
    result = GameResult.query.one()
    assert result.event is None and GamePlayer.query.count() == 3
    assert [p.score for p in result.players] == [65, 100, 100]
    assert result.detail['rounds'][9] == {'cards': 1, 'bids': [1, 0, 0], 'takes': [1, 0, 0]}


def test_another_person_cannot_overwrite_a_game(client, player, make_user, sign_in, admin):
    client.post('/games/oh-hell/save', json=game(names('A', 'B', 'C')))
    sign_in(make_user('Sam Example'))
    response = client.post('/games/oh-hell/save', json=game(names('X', 'Y', 'Z')))
    assert response.status_code == 403
    assert [p.name for p in GameResult.query.one().players] == ['A', 'B', 'C']
    sign_in(admin)
    assert client.post('/games/oh-hell/save', json=game(names('X', 'Y', 'Z'))).status_code == 200


def bad(change):
    data = game(names('A', 'B', 'C'))
    change(data)
    return data


@pytest.mark.parametrize('data', [
    None, [], {'client_id': 'x'},
    bad(lambda d: d.update(client_id='has spaces in it')),
    bad(lambda d: d.update(played_on='Christmas')),
    bad(lambda d: d.update(event='x' * 61)),
    bad(lambda d: d.update(players=names('A', 'B'))),
    bad(lambda d: d.update(players=names('A', 'a', 'C'))),
    bad(lambda d: d.update(players=names('A', '', 'C'))),
    bad(lambda d: d.update(players=names('A', 'B', 'x' * 21))),
    bad(lambda d: d['players'][0].update(user_id=99999)),
    bad(lambda d: d['players'][0].update(user_id='1')),
    bad(lambda d: d.update(rounds=d['rounds'][:9])),
    bad(lambda d: d['rounds'][0].update(bids=[0, 0])),
    bad(lambda d: d['rounds'][0].update(takes=[11, 0, 0])),
    bad(lambda d: d['rounds'][0].update(takes=[None, 0, 0])),
    bad(lambda d: d['rounds'][0].update(bids=[True, 0, 0])),
    bad(lambda d: d['rounds'].__setitem__(3, 'x')),
])
def test_save_rejects_bad_games(client, player, data):
    response = client.post('/games/oh-hell/save', json=data)
    assert response.status_code == 400 and response.get_json()['error']
    assert GameResult.query.count() == 0


def test_same_person_cannot_play_twice(client, player):
    people = [{'name': 'A', 'user_id': player.id}, {'name': 'B', 'user_id': player.id},
              {'name': 'C', 'user_id': None}]
    assert client.post('/games/oh-hell/save', json=game(people)).status_code == 400


# --- History ----------------------------------------------------------------------

@pytest.mark.parametrize('path', ['/games/history', '/games/history/1', '/games/history?game=oh_hell'])
def test_history_is_private(client, player, sign_in, path):
    client.post('/games/oh-hell/save', json=game(names('Alpha', 'Bravo', 'Charlie')))
    client.post('/logout')
    response = client.get(path)
    assert response.status_code == 302 and response.headers['Location'].startswith('/login?next=')
    assert client.post('/games/history/1/delete').status_code == 302
    assert GameResult.query.count() == 1


def test_browse_history(client, player, make_user):
    sam = make_user('Sam Example')
    assert 'No games yet' in client.get('/games/history').get_data(as_text=True)
    client.post('/games/oh-hell/save', json=game(
        [{'name': 'Patty', 'user_id': player.id}, {'name': 'Bravo', 'user_id': None},
         {'name': 'Charlie', 'user_id': None}], client_id='oh-hell-game-1'))
    client.post('/games/oh-hell/save', json=game(
        [{'name': 'Sam', 'user_id': sam.id}, {'name': 'Delta', 'user_id': None},
         {'name': 'Echo', 'user_id': None}], client_id='oh-hell-game-2',
        played_on='2027-07-04', event='Lake week'))

    page = client.get('/games/history').get_data(as_text=True)
    assert page.index('Jul 4, 2027') < page.index('Dec 25, 2026')     # newest first
    assert 'Delta, Echo' in page and 'Bravo, Charlie' in page and 'Lake week' in page

    page = client.get('/games/history?event=Lake+week').get_data(as_text=True)
    assert 'Delta' in page and 'Bravo' not in page
    page = client.get(f'/games/history?player={player.id}').get_data(as_text=True)
    assert 'Bravo' in page and 'Delta' not in page and 'with Patty' in page
    assert 'Bravo' in client.get('/games/history?game=oh_hell').get_data(as_text=True)
    assert 'No games yet' in client.get('/games/history?page=2').get_data(as_text=True)

    first = GameResult.query.filter_by(client_id='oh-hell-game-1').one()
    page = client.get(f'/games/history/{first.id}').get_data(as_text=True)
    assert 'Friday, December 25, 2026' in page and 'Christmas 2026' in page
    assert 'scored by Patty' in page and 'Round by round' in page
    assert f'/games/history?player={player.id}' in page and 'guest' in page
    assert 'Remove this game' in page
    assert client.get('/games/history/999').status_code == 404


def test_only_the_scorer_or_an_admin_removes_a_game(client, player, make_user, sign_in, admin):
    client.post('/games/oh-hell/save', json=game(names('A', 'B', 'C')))
    result = GameResult.query.one()
    sign_in(make_user('Sam Example'))
    assert 'Remove this game' not in client.get(f'/games/history/{result.id}').get_data(as_text=True)
    assert client.post(f'/games/history/{result.id}/delete').status_code == 403
    sign_in(admin)
    response = client.post(f'/games/history/{result.id}/delete')
    assert response.headers['Location'] == '/games/history'
    assert GameResult.query.count() == 0 and GamePlayer.query.count() == 0
