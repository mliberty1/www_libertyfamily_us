import json
import sqlite3
from datetime import timedelta

import pytest

from family import bowl as bowl_app
from family.bowl import games_file, service, skins
from family.bowl.models import (Bowl, Option, Pick, Round, current_season, default_season,
                                participants, season_group)
from family.bowl.score_updater import ScoreUpdater
from family.models import Group, User, db, utcnow

SEASON = 2026


@pytest.fixture
def pool(app):
    """A season with an open first round (two future games, one started)
    and a locked quarterfinal."""
    Option.set('season', str(SEASON))
    now = utcnow()
    games = [
        Bowl(season=SEASON, name='Early Bowl', round='first_round', favored_team='Ohio State',
             opponent='Michigan', spread=-3.5, datetime_utc=now - timedelta(hours=2)),
        Bowl(season=SEASON, name='Soon Bowl', round='first_round', favored_team='Texas',
             opponent='Oklahoma', spread=2.0, datetime_utc=now + timedelta(days=1)),
        Bowl(season=SEASON, name='Later Bowl', round='first_round', favored_team='Utah',
             opponent='BYU', spread=-7.0, datetime_utc=now + timedelta(days=2)),
        Bowl(season=SEASON, name='Quarter Bowl', round='quarterfinals', favored_team='Oregon',
             opponent='Georgia', spread=1.0, datetime_utc=now + timedelta(days=9)),
        Bowl(season=2024, name='Old Bowl', round='first_round', favored_team='Army',
             opponent='Navy', spread=-1.0, datetime_utc=now - timedelta(days=700),
             status='final', favored_team_score=20, opponent_score=10),
    ]
    db.session.add_all(games)
    db.session.add_all([
        Round(season=SEASON, round_name='first_round', display_order=1),
        Round(season=SEASON, round_name='quarterfinals', display_order=2, is_locked=True)])
    db.session.commit()
    return {game.name.split()[0].lower(): game for game in games}


@pytest.fixture
def player(make_user, sign_in):
    user = make_user('Pat Example', 'pat@example.com', nickname='Patty')
    sign_in(user)
    return user


def save(client, game, team):
    return client.post('/bowl/api/save-pick', json={'bowl_id': game.id, 'picked_team': team})


# --- Scoring -----------------------------------------------------------------

@pytest.mark.parametrize('status, favored, opponent, spread, ignored, winner', [
    ('final', 24, 21, -3.5, False, 'opponent'),
    ('final', 24, 20, -3.5, False, 'favored'),
    ('final', 24, 21, -3.0, False, 'push'),
    ('final', 10, 13, 3.5, False, 'favored'),
    ('in_progress', 24, 0, -3.5, False, None),
    ('not_started', None, None, -3.5, False, None),
    ('canceled', None, None, -3.5, False, 'push'),
    ('final', 24, 0, -3.5, True, 'push'),
])
def test_winner_against_the_spread(status, favored, opponent, spread, ignored, winner):
    game = Bowl(status=status, favored_team_score=favored, opponent_score=opponent,
                spread=spread, is_ignored=ignored)
    assert game.get_winner() == winner


def test_calculate_scores(pool, make_user):
    a, b, c, d = (make_user(name) for name in 'ABCD')
    early, soon = pool['early'], pool['soon']
    early.status, early.favored_team_score, early.opponent_score = 'final', 30, 10
    soon.status, soon.favored_team_score, soon.opponent_score = 'final', 10, 12  # push at +2
    db.session.add_all([
        Pick(user_id=a.id, bowl_id=early.id, picked_team='favored'),
        Pick(user_id=b.id, bowl_id=early.id, picked_team='opponent'),
        Pick(user_id=c.id, bowl_id=early.id, picked_team='opponent'),
        Pick(user_id=a.id, bowl_id=soon.id, picked_team='favored'),
        Pick(user_id=b.id, bowl_id=soon.id, picked_team='opponent'),
    ])
    db.session.commit()
    scores = bowl_app.calculate_scores([a, b, c, d], [early, soon, pool['later']])
    assert scores[a.id] == {'total': 2, early.id: 2, soon.id: 0, pool['later'].id: 0}
    assert scores[b.id]['total'] == -1 and scores[c.id]['total'] == -1
    assert scores[d.id]['total'] == 0            # no pick, no points
    # Someone outside the list does not count toward anyone's points.
    assert bowl_app.calculate_scores([a, b], [early])[a.id]['total'] == 1


def test_seasons():
    assert default_season(utcnow().replace(year=2026, month=12, day=31)) == 2026
    assert default_season(utcnow().replace(year=2027, month=1, day=2)) == 2026
    assert default_season(utcnow().replace(year=2027, month=7, day=1)) == 2027


# --- Picks -------------------------------------------------------------------

def test_picks_page_lists_only_open_games(client, pool, player):
    page = client.get('/bowl/picks').get_data(as_text=True)
    assert 'My Picks - Patty' in page
    assert 'Soon Bowl' in page and 'Later Bowl' in page
    for hidden in ('Early Bowl', 'Quarter Bowl', 'Old Bowl'):
        assert hidden not in page


def test_picks_need_login(client, pool):
    assert client.get('/bowl/picks').headers['Location'] == '/login?next=/bowl/picks'
    assert save(client, pool['soon'], 'favored').status_code == 302
    assert Pick.query.count() == 0


def test_completing_a_round_joins_the_pool(client, pool, player):
    data = save(client, pool['soon'], 'favored').get_json()
    assert data == {'success': True, 'is_active': False, 'total_picks': 1, 'total_bowls': 2}
    assert participants(SEASON) == []
    data = save(client, pool['later'], 'opponent').get_json()
    assert data == {'success': True, 'is_active': True, 'total_picks': 2, 'total_bowls': 2}
    assert participants(SEASON) == [player]
    assert Group.query.filter_by(app='bowl', year=SEASON).one().name == 'Bowl pool 2026'

    save(client, pool['soon'], 'opponent')       # changing a pick updates it
    assert Pick.query.filter_by(bowl_id=pool['soon'].id).one().picked_team == 'opponent'
    assert Pick.query.count() == 2

    assert client.post('/bowl/api/clear-picks').get_json() == {'success': True}
    assert Pick.query.count() == 0 and participants(SEASON) == []


def test_opt_out_stands_until_picks_qualify(client, pool, player):
    group = season_group(SEASON)
    group.set_status(player, 'out')
    db.session.commit()
    save(client, pool['soon'], 'favored')
    assert group.status_of(player) == 'out'
    save(client, pool['later'], 'favored')
    assert group.status_of(player) == 'in'


@pytest.mark.parametrize('game, team, status', [
    ('early', 'favored', 400),      # already kicked off
    ('quarter', 'favored', 400),    # round locked
    ('old', 'favored', 404),        # another season
    ('soon', 'both', 400),
])
def test_rejected_picks(client, pool, player, game, team, status):
    response = save(client, pool[game], team)
    assert response.status_code == status and not response.get_json()['success']
    assert Pick.query.count() == 0


def test_bad_pick_requests(client, pool, player):
    for body in ({}, {'bowl_id': 'x', 'picked_team': 'favored'}, {'bowl_id': 99999,
                                                                 'picked_team': 'favored'}):
        assert client.post('/bowl/api/save-pick', json=body).status_code in (400, 404)
    assert client.post('/bowl/api/save-pick', data='not json').status_code == 400


def test_randomize_fills_only_missing_open_games(client, pool, player):
    save(client, pool['soon'], 'opponent')
    data = client.post('/bowl/api/randomize-picks').get_json()
    assert data['success'] and set(data['picks']) == {str(pool['soon'].id), str(pool['later'].id)}
    assert data['picks'][str(pool['soon'].id)] == 'opponent'
    assert Pick.query.count() == 2 and participants(SEASON) == [player]


def test_test_mode_clock_locks_games(client, pool, player, admin):
    client.post('/bowl/admin/test-mode', data={
        'action': 'set',
        'override_datetime': (utcnow() + timedelta(days=30)).isoformat(timespec='minutes')})
    assert 'TEST MODE ACTIVE' in client.get('/bowl/scoreboard').get_data(as_text=True)
    assert save(client, pool['soon'], 'favored').status_code == 400
    assert client.post('/bowl/api/randomize-picks').status_code == 400
    assert client.post('/bowl/api/clear-picks').status_code == 400
    client.post('/bowl/admin/test-mode', data={'action': 'clear'})
    assert save(client, pool['soon'], 'favored').status_code == 200


# --- Scoreboard and history ---------------------------------------------------

def test_scoreboard_is_public_and_shows_participants_only(client, pool, make_user):
    playing, watching = make_user('Playing Person'), make_user('Watching Person')
    season_group(SEASON).set_status(playing, 'in')
    db.session.add_all([Pick(user_id=u.id, bowl_id=pool['early'].id, picked_team='favored')
                        for u in (playing, watching)])
    db.session.commit()
    assert client.get('/bowl/').headers['Location'] == '/bowl/scoreboard'
    page = client.get('/bowl/scoreboard').get_data(as_text=True)
    assert 'Playing Person' in page and 'Watching Person' not in page
    assert 'Early Bowl' in page and 'Old Bowl' not in page
    assert 'Login' in page and 'My Picks' not in page
    assert client.get('/bowl/static/theme.css').status_code == 200


def test_live_details_reach_the_scoreboard(client, pool):
    game = pool['early']
    game.status, game.favored_team_score, game.opponent_score = 'in_progress', 7, 3
    game.live = {'clock': 'Q2 8:42', 'down': '2nd & 7', 'possession': 'favored',
                 'red_zone': True, 'field': {'ball': 34}}
    db.session.commit()
    data = client.get(f'/bowl/live/{game.id}.json').get_json()
    assert data['clock'] == 'Q2 8:42' and data['red_zone'] and data['field'] == {'ball': 34}
    assert data['favored'] == {'name': 'Ohio State', 'score': 7}
    assert 'Q2 8:42' in client.get('/bowl/scoreboard').get_data(as_text=True)
    game.status = 'final'
    db.session.commit()
    assert client.get(f'/bowl/live/{game.id}.json').get_json()['clock'] == ''
    assert client.get('/bowl/live/99999.json').status_code == 404


def test_history(client, pool, make_user):
    veteran = make_user('Veteran Person')
    Group.ensure('Bowl pool 2024', 'bowl', 2024).set_status(veteran, 'in')
    db.session.add(Pick(user_id=veteran.id, bowl_id=pool['old'].id, picked_team='favored'))
    db.session.commit()
    page = client.get('/bowl/history').get_data(as_text=True)
    assert '/bowl/history/2025' in page and '/bowl/history/2024' in page
    assert f'/bowl/history/{SEASON}' not in page
    old = client.get('/bowl/history/2024').get_data(as_text=True)
    assert '2024 Results' in old and 'Old Bowl' in old and 'Veteran Person' in old
    assert 'Early Bowl' not in old
    assert client.get('/bowl/history/2025').status_code == 200       # the hand-written page
    assert client.get(f'/bowl/history/{SEASON}').headers['Location'] == '/bowl/scoreboard'
    assert client.get('/bowl/history/2019').headers['Location'] == '/bowl/history'


def test_start_sends_people_where_they_are_needed(client, pool, make_user, sign_in):
    assert client.get('/bowl/start').headers['Location'] == '/bowl/scoreboard'
    sign_in(make_user('Pat Example'))
    assert client.get('/bowl/start').headers['Location'] == '/bowl/picks'
    Round.query.filter_by(round_name='first_round').one().is_locked = True
    db.session.commit()
    assert client.get('/bowl/start').headers['Location'] == '/bowl/scoreboard'


def test_old_site_addresses(client, make_user):
    token = make_user('Pat Example').tokens[0].token
    response = client.get(f'/bowl/login?token={token}')
    assert response.headers['Location'] == f'/login?token={token}&next=/bowl/start'
    for old, new in (('/bowl/profile', '/profile'), ('/bowl/admin/participants', '/admin/users'),
                     ('/bowl/admin/email-participants', '/admin/email'),
                     ('/bowl/admin/backup', '/admin/')):
        assert client.get(old).headers['Location'] == new


# --- Pool admin ---------------------------------------------------------------

ADMIN_PAGES = ['/bowl/admin', '/bowl/admin/scores', '/bowl/admin/bowls', '/bowl/admin/rounds',
               '/bowl/admin/test-mode', '/bowl/admin/skin']


@pytest.mark.parametrize('path', ADMIN_PAGES)
def test_admin_pages_need_site_admin(client, pool, make_user, sign_in, path):
    assert client.get(path).status_code == 302
    sign_in(make_user('Pat Example'))
    assert client.get(path).status_code == 403


@pytest.mark.parametrize('path', ADMIN_PAGES)
def test_admin_pages_load(client, pool, admin, path):
    assert client.get(path).status_code == 200


def test_admin_enters_scores(client, pool, admin):
    game = pool['early']
    game.live = {'clock': 'Q4'}
    db.session.commit()
    client.post('/bowl/admin/scores', data={
        'bowl_id': game.id, 'favored_team_score': '31', 'opponent_score': '28',
        'status': 'final', 'is_ignored': 'on'})
    assert (game.favored_team_score, game.opponent_score, game.status) == (31, 28, 'final')
    assert game.is_ignored and game.live is None
    client.post('/bowl/admin/scores', data={'bowl_id': game.id, 'status': 'bogus'})
    client.post('/bowl/admin/scores', data={'bowl_id': pool['old'].id, 'status': 'canceled'})
    assert game.status == 'final' and pool['old'].status == 'final'


def test_admin_manages_games(client, pool, admin):
    form = {'action': 'add', 'name': 'New Bowl', 'favored_team': 'Iowa', 'opponent': 'Purdue',
            'spread': '-1.5', 'datetime_utc': '2026-12-30T20:00', 'round': 'first_round',
            'tv_channel': 'ESPN'}
    client.post('/bowl/admin/bowls', data=form)
    game = Bowl.query.filter_by(name='New Bowl').one()
    assert (game.season, game.spread, game.tv_channel) == (SEASON, -1.5, 'ESPN')
    client.post('/bowl/admin/bowls', data=dict(form, action='edit', bowl_id=game.id,
                                              name='Renamed Bowl', spread='4'))
    assert (game.name, game.spread) == ('Renamed Bowl', 4.0)
    for bad in (dict(form, name=''), dict(form, spread='x'), dict(form, datetime_utc='soon')):
        client.post('/bowl/admin/bowls', data=bad)
    assert Bowl.query.filter_by(season=SEASON).count() == 5
    assert f'value="{game.name}"' in client.get(
        f'/bowl/admin/bowls?edit={game.id}').get_data(as_text=True)
    client.post('/bowl/admin/bowls', data={'action': 'delete', 'bowl_id': game.id})
    client.post('/bowl/admin/bowls', data={'action': 'delete', 'bowl_id': pool['old'].id})
    assert Bowl.query.filter_by(season=SEASON).count() == 4
    assert db.session.get(Bowl, pool['old'].id) is not None   # other seasons are out of reach


def test_admin_rounds(client, pool, admin):
    pool['later'].round = 'semifinals'
    db.session.commit()
    assert 'semifinals' in client.get('/bowl/admin/rounds').get_data(as_text=True).lower()
    client.post('/bowl/admin/rounds', data={'action': 'sync'})
    added = Round.query.filter_by(season=SEASON, round_name='semifinals').one()
    assert (added.display_order, added.is_locked) == (3, False)
    client.post('/bowl/admin/rounds', data={'action': 'toggle', 'round_name': 'quarterfinals'})
    assert not Round.query.filter_by(round_name='quarterfinals').one().is_locked
    client.post('/bowl/admin/rounds', data={'action': 'toggle', 'round_name': 'nope'})


def test_admin_changes_season(client, pool, admin):
    client.post('/bowl/admin/season', data={'season': '2027'})
    assert current_season() == 2027
    assert Group.query.filter_by(app='bowl', year=2027).one().name == 'Bowl pool 2027'
    page = client.get('/bowl/scoreboard').get_data(as_text=True)
    assert 'Early Bowl' not in page
    assert '/bowl/history/2026' in client.get('/bowl/history').get_data(as_text=True)
    assert 'Early Bowl' in client.get('/bowl/history/2026').get_data(as_text=True)
    client.post('/bowl/admin/season', data={'season': 'next'})
    assert current_season() == 2027


def test_admin_skin_and_preview(client, pool, admin):
    assert [s['name'] for s in skins.available_skins()] == ['daylight', 'holiday']
    client.post('/bowl/admin/skin', data={'skin': 'holiday'})
    assert 'skins/holiday.css' in client.get('/bowl/scoreboard').get_data(as_text=True)
    assert 'skins/daylight.css' in client.get('/bowl/scoreboard?skin=daylight').get_data(as_text=True)
    assert 'skins/daylight.css' in client.get('/bowl/history').get_data(as_text=True)
    assert 'skins/holiday.css' in client.get('/bowl/history?skin=default').get_data(as_text=True)
    client.post('/bowl/admin/skin', data={'skin': 'nope'})
    client.post('/bowl/admin/skin', data={'skin': 'default', 'mode': 'rotate',
                                         'rotation': ['holiday']})
    assert Option.get('skin') == 'holiday'
    client.post('/bowl/admin/skin', data={'skin': 'default', 'mode': 'rotate',
                                         'rotation': ['holiday', 'default', 'daylight']})
    assert Option.get('skin') is None
    assert Option.get('skin_rotation') == 'holiday,default,daylight'


# --- Games file ---------------------------------------------------------------

def test_games_file_import(app, pool, make_user, tmp_path):
    user = make_user('Pat Example')
    db.session.add(Pick(user_id=user.id, bowl_id=pool['soon'].id, picked_team='favored'))
    db.session.commit()
    path = tmp_path / 'bowls.json'
    path.write_text(json.dumps({'bowls': [
        # Teams reversed: the game is flipped and the pick stays on Texas.
        {'name': 'Soon Bowl', 'datetime_utc': '2026-12-29T20:00', 'round': 'first_round',
         'favored_team': 'Oklahoma', 'opponent': 'Texas', 'spread': -2.5},
        {'name': 'Quarter Bowl', 'datetime_utc': '2027-01-01T20:00', 'round': 'quarterfinals',
         'favored_team': 'Oregon', 'opponent': 'Georgia', 'spread': 9.0},
        {'name': 'Brand New Bowl', 'datetime_utc': '2026-12-31T20:00',
         'favored_team': 'Army', 'opponent': 'Navy', 'spread': -1.0, 'tv_channel': 'CBS'},
    ]}))
    summary = games_file.import_bowls(str(path), SEASON)
    assert summary['added'] == ['Brand New Bowl'] and summary['skipped'] == ['Quarter Bowl']
    assert summary['reordered'] == ['Soon Bowl'] and summary['updated'] == ['Soon Bowl']
    soon = pool['soon']
    assert (soon.favored_team, soon.opponent, soon.spread) == ('Oklahoma', 'Texas', -2.5)
    assert Pick.query.one().picked_team == 'opponent'
    assert pool['quarter'].spread == 1.0
    new = Bowl.query.filter_by(name='Brand New Bowl').one()
    assert (new.season, new.round) == (SEASON, 'first_round')
    assert pool['old'].name == 'Old Bowl'   # Army-Navy of another season is not matched


def test_admin_import_button_uses_the_season_file(client, app, admin):
    Option.set('season', '2026')
    db.session.commit()
    response = client.post('/bowl/admin/bowls/import', follow_redirects=True)
    assert b'Bowl games updated from bowls_2026.json' in response.data
    assert Bowl.query.filter_by(season=2026).count() > 30
    client.post('/bowl/admin/season', data={'season': '2031'})
    response = client.post('/bowl/admin/bowls/import', follow_redirects=True)
    assert b'Error updating bowl games' in response.data


# --- Score updates ------------------------------------------------------------

def espn_game(home, away, home_score, away_score, name, state, period=2, down='2nd & 7'):
    return {'competitions': [{
        'status': {'type': {'name': name, 'state': state, 'completed': state == 'post'},
                   'period': period, 'displayClock': '8:42'},
        'situation': {'downDistanceText': down, 'possession': '1', 'isRedZone': True},
        'competitors': [
            {'id': '1', 'homeAway': 'home', 'score': str(home_score),
             'team': {'id': '1', 'displayName': home, 'abbreviation': 'HOM'}},
            {'id': '2', 'homeAway': 'away', 'score': str(away_score),
             'team': {'id': '2', 'displayName': away, 'abbreviation': 'AWY'}}]}]}


def test_score_updater_applies_live_and_final_games(app, pool):
    updater = ScoreUpdater(app)
    early, soon = pool['early'], pool['soon']
    updater.apply_games([
        espn_game('Ohio State Buckeyes', 'Michigan Wolverines', 14, 10,
                  'STATUS_IN_PROGRESS', 'in'),
        espn_game('Texas Longhorns', 'Oklahoma Sooners', 3, 0, 'STATUS_IN_PROGRESS', 'in')])
    db.session.expire_all()
    assert (early.status, early.favored_team_score, early.opponent_score) == ('in_progress', 14, 10)
    assert soon.status == 'not_started' and soon.favored_team_score is None  # not kicked off

    updater.apply_games([espn_game('Ohio State Buckeyes', 'Michigan Wolverines', 21, 10,
                                   'STATUS_IN_PROGRESS', 'in')])
    db.session.expire_all()
    assert early.live['clock'] == 'Q2 8:42' and early.live['possession'] == 'favored'
    assert early.live['red_zone'] is True and early.favored_team_score == 21

    updater.apply_games([espn_game('Ohio State Buckeyes', 'Michigan Wolverines', 28, 17,
                                   'STATUS_FINAL', 'post')])
    db.session.expire_all()
    assert (early.status, early.favored_team_score, early.live) == ('final', 28, None)
    # A final game is never reopened.
    updater.apply_games([espn_game('Ohio State Buckeyes', 'Michigan Wolverines', 0, 0,
                                   'STATUS_IN_PROGRESS', 'in')])
    db.session.expire_all()
    assert (early.status, early.favored_team_score) == ('final', 28)


def test_admin_update_scores_polls_espn(client, pool, admin, monkeypatch):
    calls = []

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {'events': [espn_game('Ohio State', 'Michigan', 35, 31, 'STATUS_FINAL', 'post')]}

    def fake_get(url, timeout):
        calls.append(url)
        return Response()

    monkeypatch.setattr('family.bowl.score_updater.requests.get', fake_get)
    response = client.post('/bowl/admin/update-scores', follow_redirects=True)
    assert b'Score update triggered successfully' in response.data
    assert 'dates=2026&seasontype=3' in calls[0]
    db.session.expire_all()
    assert (pool['early'].status, pool['early'].favored_team_score) == ('final', 35)


def test_only_one_process_runs_the_score_service(app, monkeypatch):
    started = []
    monkeypatch.setattr(service, 'FastcastListener',
                        lambda callback: type('L', (), {'start': lambda self: started.append(1)})())
    monkeypatch.setattr(service, '_poll_forever', lambda updater, stop: started.append(2))
    monkeypatch.setattr(service, '_lock_file', None)
    assert service.start(app) is True
    assert service.start(app) is True          # same process: already running
    held = service._lock_file
    monkeypatch.setattr(service, '_lock_file', None)   # pretend to be another worker
    assert service.start(app) is False
    held.close()                                # the first worker dies
    assert service.start(app) is True
    service._lock_file.close()
    assert started.count(1) == 2


# --- Import from the old site ---------------------------------------------------

OLD_SCHEMA = '''
    CREATE TABLE participants (id INTEGER PRIMARY KEY, name TEXT, nickname TEXT, email TEXT,
        invite_token TEXT, is_admin BOOLEAN, is_active BOOLEAN);
    CREATE TABLE bowls (id INTEGER PRIMARY KEY, name TEXT, datetime_utc DATETIME, round TEXT,
        favored_team TEXT, opponent TEXT, spread FLOAT, favored_team_score INTEGER,
        opponent_score INTEGER, status TEXT, is_ignored BOOLEAN, tv_channel TEXT);
    CREATE TABLE picks (id INTEGER PRIMARY KEY, participant_id INTEGER, bowl_id INTEGER,
        picked_team TEXT);
    CREATE TABLE round_status (id INTEGER PRIMARY KEY, round_name TEXT, is_locked BOOLEAN,
        display_order INTEGER);
    CREATE TABLE settings (id INTEGER PRIMARY KEY, override_datetime DATETIME);
    CREATE TABLE site_option (key TEXT PRIMARY KEY, value TEXT);
    INSERT INTO participants VALUES (3, 'Pat Example', 'Patty', 'Pat@Example.com', 'tok-pat', 1, 1);
    INSERT INTO participants VALUES (4, 'Kid Example', NULL, NULL, 'tok-kid', 0, 1);
    INSERT INTO participants VALUES (5, 'Sitting Out', NULL, 'out@example.com', 'tok-out', 0, 0);
    INSERT INTO bowls VALUES (10, 'Boca Bowl', '2026-12-18 16:00:00.000000', 'first_round',
        'UConn', 'Florida', -3.5, 20, 24, 'final', 0, 'ESPN');
    INSERT INTO bowls VALUES (11, 'Title Game', '2027-01-20 00:30:00.000000', 'championship',
        'Oregon', 'Georgia', 1.0, NULL, NULL, 'not_started', 0, NULL);
    INSERT INTO picks VALUES (1, 3, 10, 'opponent');
    INSERT INTO picks VALUES (2, 4, 10, 'favored');
    INSERT INTO picks VALUES (3, 5, 10, 'favored');
    INSERT INTO picks VALUES (4, 3, 11, 'favored');
    INSERT INTO round_status VALUES (1, 'first_round', 1, 1);
    INSERT INTO round_status VALUES (2, 'championship', 0, 4);
    INSERT INTO settings VALUES (1, NULL);
    INSERT INTO site_option VALUES ('skin', 'holiday');
    INSERT INTO site_option VALUES ('skin_rotation', '');
'''


@pytest.fixture(params=['db', 'sql'])
def old_bowl(request, tmp_path):
    """The old site's backup, as a database file and as its SQL dump."""
    path = tmp_path / 'bowl.db'
    connection = sqlite3.connect(path)
    connection.executescript(OLD_SCHEMA)
    if request.param == 'sql':
        dump = tmp_path / 'bowl.sql'
        dump.write_text('\n'.join(connection.iterdump()))
        path = dump
    connection.close()
    return str(path)


@pytest.fixture
def run(app):
    runner = app.test_cli_runner()
    return lambda *args: runner.invoke(args=list(args))


def test_import_season(client, run, old_bowl, make_user):
    existing = make_user('Pat Example', 'pat@example.com')   # already known to the site
    result = run('bowl', 'import', old_bowl, '--season', '2026')
    assert result.exit_code == 0, result.output
    assert '2 games, 4 picks, 2 rounds, 2 participants' in result.output

    assert current_season() == 2026 and Option.get('skin') == 'holiday'
    assert [u.name for u in participants(2026)] == ['Pat Example', 'Kid Example']
    boca = Bowl.query.filter_by(name='Boca Bowl').one()
    assert (boca.season, boca.status, boca.get_winner()) == (2026, 'final', 'opponent')
    assert boca.datetime_utc.hour == 16
    assert Pick.query.filter_by(user_id=existing.id).count() == 2
    locked = {r.round_name: r.is_locked for r in Round.query.filter_by(season=2026)}
    assert locked == {'first_round': True, 'championship': False}

    page = client.get('/bowl/scoreboard').get_data(as_text=True)
    assert 'Boca Bowl' in page and 'Kid Example' in page and 'Sitting Out' not in page
    # The old login link works and lands on the picks page while picks are open.
    response = client.get('/bowl/login?token=tok-kid')
    assert client.get(response.headers['Location']).headers['Location'] == '/bowl/start'


def test_import_season_again_needs_replace(run, old_bowl):
    assert run('bowl', 'import', old_bowl, '--season', '2026').exit_code == 0
    kid = User.query.filter_by(name='Kid Example').one()
    season_group(2026).set_status(User.query.filter_by(name='Sitting Out').one(), 'in')
    db.session.add(Pick(user_id=kid.id, bowl_id=Bowl.query.filter_by(name='Title Game').one().id,
                        picked_team='opponent'))
    db.session.commit()

    result = run('bowl', 'import', old_bowl, '--season', '2026')
    assert result.exit_code != 0 and 'already has 2 games' in result.output
    assert Pick.query.count() == 5

    result = run('bowl', 'import', old_bowl, '--season', '2026', '--replace')
    assert result.exit_code == 0, result.output
    assert (Bowl.query.count(), Pick.query.count(), Round.query.count()) == (2, 4, 2)
    assert [u.name for u in participants(2026)] == ['Pat Example', 'Kid Example']
    assert User.query.count() == 3


def test_import_season_with_a_shared_email(run, tmp_path, make_user):
    path = tmp_path / 'bowl.db'
    connection = sqlite3.connect(path)
    connection.executescript(OLD_SCHEMA + '''
        UPDATE participants SET email = 'pat@example.com' WHERE id = 4;''')
    connection.close()

    # Imported as one person at first: the second set of picks is dropped.
    result = run('bowl', 'import', str(path), '--season', '2026')
    assert result.exit_code == 0, result.output
    assert User.query.filter_by(email='pat@example.com').count() == 1
    assert Pick.query.count() == 3

    make_user('Kid Example', 'pat@example.com')
    result = run('bowl', 'import', str(path), '--season', '2026', '--replace')
    assert result.exit_code == 0, result.output
    kid = User.query.filter_by(name='Kid Example').one()
    assert [p.picked_team for p in Pick.query.filter_by(user_id=kid.id)] == ['favored']
    assert Pick.query.count() == 4
    assert [u.name for u in participants(2026)] == ['Pat Example', 'Kid Example']
