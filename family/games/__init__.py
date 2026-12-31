"""Games: scorecards anyone can use, and a results history for the family.

A scorecard works signed out. Signed in, it offers the family's names and
saves each finished game. The history is for signed-in people only. See
doc/games.md.
"""
import re
from dataclasses import dataclass
from datetime import date

from flask import (Blueprint, abort, flash, g, jsonify, redirect, render_template, request,
                   url_for)

from ..auth import login_required
from ..models import User, db
from ..validate import clean_text
from . import oh_hell
from .models import GamePlayer, GameResult

bp = Blueprint('games', __name__, url_prefix='/games', template_folder='templates')


@dataclass(frozen=True)
class Game:
    key: str
    name: str
    endpoint: str     # its scorecard page
    blurb: str


GAMES = (
    Game('oh_hell', 'Oh Hell', 'games.oh_hell_card',
         'Bid the tricks you will take, ten rounds from ten cards down to one.'),
)
GAME_BY_KEY = {game.key: game for game in GAMES}

_CLIENT_ID = re.compile(r'^[A-Za-z0-9-]{8,64}$')
PAGE_SIZE = 50


@bp.app_context_processor
def game_names():
    return {'game_by_key': GAME_BY_KEY}


@bp.route('/')
def index():
    return render_template('games/index.html', games=GAMES)


# --- Oh Hell ------------------------------------------------------------------

def family_names():
    """People offered in a scorecard's player box, as [{'id', 'name'}].
    The short name where it is unique, else the full name."""
    people = User.query.filter_by(is_active=True).order_by(User.name).all()
    short = [person.display_name for person in people]
    return [{'id': person.id, 'name': (name if short.count(name) == 1 else person.name)[:20]}
            for person, name in zip(people, short)]


def recent_events():
    rows = (db.session.query(GameResult.event).filter(GameResult.event.isnot(None))
            .group_by(GameResult.event).order_by(db.func.max(GameResult.played_on).desc())
            .limit(10))
    return [row[0] for row in rows]


@bp.route('/oh-hell')
def oh_hell_card():
    # The family's names go only to signed-in people.
    setup = {'signedIn': g.user is not None, 'people': [], 'events': []}
    if g.user:
        setup.update(people=family_names(), events=recent_events(),
                     saveUrl=url_for('games.oh_hell_save'),
                     historyUrl=url_for('games.history'))
    return render_template('games/oh_hell.html', setup=setup)


def _read_players(entries):
    """[(name, user or None)] from the scorecard's player list."""
    if not isinstance(entries, list):
        raise ValueError('the players are missing')
    players, names, user_ids = [], set(), set()
    for entry in entries:
        entry = entry if isinstance(entry, dict) else {}
        name = clean_text(entry.get('name') if isinstance(entry.get('name'), str) else '', 20)
        if not name or name.lower() in names:
            raise ValueError('every player needs a different name')
        names.add(name.lower())
        user, user_id = None, entry.get('user_id')
        if user_id is not None:
            if isinstance(user_id, bool) or not isinstance(user_id, int) or user_id in user_ids:
                raise ValueError('a person can only play once in a game')
            user_ids.add(user_id)
            user = db.session.get(User, user_id)
            if user is None:
                raise ValueError('one of the players is not known here')
        players.append((name, user))
    return players


@bp.route('/oh-hell/save', methods=['POST'])
def oh_hell_save():
    """Store a finished game. The scorecard sends it again after a correction."""
    if g.user is None:
        return jsonify(success=False, error='Sign in to save games'), 401
    data = request.get_json(silent=True)
    data = data if isinstance(data, dict) else {}
    try:
        client_id = data.get('client_id')
        if not isinstance(client_id, str) or not _CLIENT_ID.match(client_id):
            raise ValueError('the game has no identifier')
        try:
            played_on = date.fromisoformat(data.get('played_on') or '')
        except (TypeError, ValueError):
            raise ValueError('the date is not valid') from None
        event = data.get('event')
        event = clean_text(event if isinstance(event, str) else '', 60) or None
        players = _read_players(data.get('players'))
        detail, totals = oh_hell.check_rounds(data.get('rounds'), len(players))
    except ValueError as ex:
        return jsonify(success=False, error=str(ex)), 400

    result = GameResult.query.filter_by(client_id=client_id).first()
    if result is None:
        result = GameResult(game='oh_hell', client_id=client_id, recorded_by=g.user)
        db.session.add(result)
    elif result.game != 'oh_hell' or not _may_change(result):
        return jsonify(success=False, error='That game was saved by someone else'), 403
    result.played_on, result.event, result.detail = played_on, event, {'rounds': detail}
    result.players.clear()
    db.session.flush()
    for position, ((name, user), total) in enumerate(zip(players, totals)):
        result.players.append(GamePlayer(position=position, name=name, user=user, score=total))
    db.session.commit()
    return jsonify(success=True, url=url_for('games.result', result_id=result.id))


# --- History (signed-in people only) --------------------------------------------

def _may_change(result):
    return g.user.is_admin or result.recorded_by_id == g.user.id


@bp.route('/history')
@login_required
def history():
    query = GameResult.query
    game = request.args.get('game')
    if game in GAME_BY_KEY:
        query = query.filter_by(game=game)
    event = request.args.get('event')
    if event:
        query = query.filter_by(event=event)
    player = request.args.get('player', type=int)
    person = db.session.get(User, player) if player else None
    if person:
        query = query.filter(GameResult.players.any(GamePlayer.user_id == person.id))
    page = max(request.args.get('page', 1, type=int), 1)
    results = (query.order_by(GameResult.played_on.desc(), GameResult.id.desc())
               .offset((page - 1) * PAGE_SIZE).limit(PAGE_SIZE + 1).all())
    return render_template('games/history.html', results=results[:PAGE_SIZE], page=page,
                           more=len(results) > PAGE_SIZE, game=game if game in GAME_BY_KEY else None,
                           event=event, person=person, games=GAMES)


@bp.route('/history/<int:result_id>')
@login_required
def result(result_id):
    entry = db.get_or_404(GameResult, result_id)
    rounds = []
    if entry.game == 'oh_hell' and entry.detail:
        rounds = oh_hell.running_totals(entry.detail.get('rounds', []))
    return render_template('games/result.html', result=entry, rounds=rounds,
                           may_change=_may_change(entry))


@bp.route('/history/<int:result_id>/delete', methods=['POST'])
@login_required
def result_delete(result_id):
    entry = db.get_or_404(GameResult, result_id)
    if not _may_change(entry):
        abort(403)
    db.session.delete(entry)
    db.session.commit()
    flash('Game removed from the history.', 'success')
    return redirect(url_for('games.history'))
