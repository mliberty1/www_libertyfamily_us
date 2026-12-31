"""The bowl pool: pick each bowl game against the spread.

Anyone may see the scoreboard. Any signed-in family member may pick, and
completing a round of picks puts them in the season's group. Pool settings
need site admin rights.
"""
import os
import random
from datetime import datetime, timedelta

from flask import (Blueprint, current_app, flash, g, jsonify, redirect,
                   render_template as flask_render_template, request, session, url_for)

from ..auth import admin_required, login_required
from ..models import STATUS_IN, db, utcnow
from ..validate import clean_text
from . import skins
from .games_file import import_bowls
from .models import (ROUND_ORDER, Bowl, Option, Pick, Round, current_season,
                     now, override_datetime, participants, season_group)
from .score_updater import ScoreUpdater

bp = Blueprint('bowl', __name__, url_prefix='/bowl',
               template_folder='templates', static_folder='static')

DATA_DIR = os.path.join(os.path.dirname(__file__), 'data')
TEAMS = ('favored', 'opponent')
GAME_STATUSES = ('not_started', 'in_progress', 'final', 'canceled')
FIRST_SEASON = 2025   # kept as a hand-written results page, not in the database


# --- Skins (see skins.py and doc/bowl_skins.md) -----------------------------

@bp.before_request
def remember_skin_preview():
    """?skin=<name> previews a skin for this visitor only; ?skin=default stops."""
    name = request.args.get('skin')
    if name is not None:
        if skins.is_skin(name):
            session['skin_preview'] = name
        else:
            session.pop('skin_preview', None)


def current_skin():
    """The skin for this request: the visitor's preview, else the skin of the day."""
    preview = session.get('skin_preview')
    if skins.is_skin(preview):
        return preview
    return skins.skin_for_day(Option.get('skin'), Option.get('skin_rotation'))


def render_template(name, **context):
    """Render a pool page, preferring the current skin's own version of it."""
    skin = current_skin()
    names = [f'bowl/skins/{skin}/{name}', f'bowl/{name}'] if skin else f'bowl/{name}'
    return flask_render_template(names, **context)


@bp.context_processor
def inject():
    skin = current_skin()
    override = override_datetime()
    return dict(skin=skin, skin_is_preview=bool(skin) and session.get('skin_preview') == skin,
                test_mode=override is not None, test_datetime=override,
                season=current_season())


# --- Picks and scoring -------------------------------------------------------

def unlocked_round_names(season):
    return [r.round_name for r in Round.query.filter_by(season=season, is_locked=False)]


def get_unlocked_bowls(season):
    """Games that can still be picked: in an unlocked round and not started."""
    names = unlocked_round_names(season)
    if not names:
        return []
    return (Bowl.query.filter(Bowl.season == season, Bowl.round.in_(names),
                              Bowl.datetime_utc > now())
            .order_by(Bowl.datetime_utc).all())


def picks_of(user, season):
    """{bowl_id: Pick} for one person in one season."""
    rows = (Pick.query.join(Bowl)
            .filter(Pick.user_id == user.id, Bowl.season == season).all())
    return {pick.bowl_id: pick for pick in rows}


def is_playing(user, season):
    """True once a person has picked every remaining game of some open round.
    With no round open, having any pick this season counts."""
    picked = set(picks_of(user, season))
    names = unlocked_round_names(season)
    if not names:
        return bool(picked)
    open_games = Bowl.query.filter(Bowl.season == season, Bowl.round.in_(names),
                                   Bowl.datetime_utc > now()).all()
    for name in names:
        if all(bowl.id in picked for bowl in open_games if bowl.round == name):
            return True
    return False


def update_participation(user, season):
    """Put a person in the season's group when their picks qualify, and take
    them out again when they no longer do. An explicit opt-out stays until
    they make qualifying picks. Returns whether they are playing."""
    group = season_group(season)
    db.session.flush()
    playing = is_playing(user, season)
    if playing:
        group.set_status(user, STATUS_IN)
    elif group.status_of(user) == STATUS_IN:
        group.set_status(user, None)
    return playing


def calculate_scores(people, bowls):
    """{user_id: {bowl_id: points, 'total': points}}.

    Each winner of a game gets +1 per loser and each loser -1 per winner.
    A push, an unfinished game, or no pick scores nothing.
    """
    ids = [person.id for person in people]
    scores = {user_id: {'total': 0} for user_id in ids}
    for bowl in bowls:
        winner = bowl.get_winner()
        picked = {pick.user_id: pick.picked_team for pick in bowl.picks}
        if winner in TEAMS:
            winners = [i for i in ids if picked.get(i) == winner]
            losers = [i for i in ids if picked.get(i) and picked.get(i) != winner]
        else:
            winners = losers = []
        for user_id in ids:
            if user_id in winners:
                points = len(losers)
            elif user_id in losers:
                points = -len(winners)
            else:
                points = 0
            scores[user_id][bowl.id] = points
            scores[user_id]['total'] += points
    return scores


def _scoreboard(season):
    people = participants(season)
    bowls = Bowl.query.filter_by(season=season).order_by(Bowl.datetime_utc).all()
    playing = {person.id for person in people}
    pick_dict = {}
    pick_counts = {bowl.id: dict.fromkeys(TEAMS, 0) for bowl in bowls}
    for bowl in bowls:
        for pick in bowl.picks:
            if pick.user_id in playing:
                pick_dict[(pick.user_id, bowl.id)] = pick
                pick_counts[bowl.id][pick.picked_team] += 1
    return render_template(
        'scoreboard.html', participants=people, bowls=bowls, pick_dict=pick_dict,
        scores=calculate_scores(people, bowls),
        round_locked={r.round_name: r.is_locked for r in Round.query.filter_by(season=season)},
        pick_counts=pick_counts, live={bowl.id: bowl.live for bowl in bowls if bowl.live},
        total_participants=len(people), shown_season=season)


@bp.route('/')
def index():
    return redirect(url_for('bowl.scoreboard'))


@bp.route('/start')
def start():
    """Where a login link lands: picks while any can be made, else scores."""
    if g.user and get_unlocked_bowls(current_season()):
        return redirect(url_for('bowl.picks'))
    return redirect(url_for('bowl.scoreboard'))


@bp.route('/scoreboard')
def scoreboard():
    return _scoreboard(current_season())


@bp.route('/history')
def history():
    current = current_season()
    seasons = {row[0] for row in db.session.query(Bowl.season).distinct()}
    seasons.add(FIRST_SEASON)
    return render_template('history.html',
                           seasons=sorted((s for s in seasons if s < current), reverse=True))


@bp.route('/history/<int:season>')
def history_season(season):
    if season == current_season():
        return redirect(url_for('bowl.scoreboard'))
    if Bowl.query.filter_by(season=season).first() is None:
        if season == FIRST_SEASON:
            return render_template('history_2025.html')
        flash(f'There are no results for {season}.', 'error')
        return redirect(url_for('bowl.history'))
    return _scoreboard(season)


@bp.route('/live/<int:bowl_id>.json')
def live_game(bowl_id):
    """What is happening right now in one game, for the scoreboard's field view."""
    bowl = db.get_or_404(Bowl, bowl_id)
    details = bowl.live if bowl.status == 'in_progress' else None
    response = jsonify({
        'name': bowl.name,
        'status': bowl.status,
        'favored': {'name': bowl.favored_team, 'score': bowl.favored_team_score},
        'opponent': {'name': bowl.opponent, 'score': bowl.opponent_score},
        'clock': details['clock'] if details else '',
        'down': details['down'] if details else '',
        'red_zone': bool(details and details['red_zone']),
        'field': details.get('field') if details else None,
    })
    response.headers['Cache-Control'] = 'no-store'
    return response


@bp.route('/picks')
@login_required
def picks():
    season = current_season()
    bowls = get_unlocked_bowls(season)
    current_picks = {bowl_id: pick.picked_team for bowl_id, pick in picks_of(g.user, season).items()}
    return render_template('picks.html', participant=g.user, bowls=bowls,
                           current_picks=current_picks,
                           all_picks_made=all(bowl.id in current_picks for bowl in bowls),
                           has_unlocked_games=bool(bowls))


@bp.route('/api/save-pick', methods=['POST'])
@login_required
def save_pick():
    """Auto-save a single pick."""
    data = request.get_json(silent=True) or {}
    bowl_id, picked_team = data.get('bowl_id'), data.get('picked_team')
    if not isinstance(bowl_id, int) or picked_team not in TEAMS:
        return jsonify({'success': False, 'error': 'Invalid data'}), 400
    season = current_season()
    bowl = Bowl.query.filter_by(id=bowl_id, season=season).first()
    if not bowl:
        return jsonify({'success': False, 'error': 'Bowl game not found'}), 404
    # Compare with the open list, not just the kickoff time, so a locked
    # round cannot be picked by posting directly.
    if bowl not in get_unlocked_bowls(season):
        return jsonify({'success': False, 'error': 'This game is no longer open for picks'}), 400

    pick = Pick.query.filter_by(user_id=g.user.id, bowl_id=bowl.id).first()
    if pick:
        pick.picked_team = picked_team
    else:
        db.session.add(Pick(user_id=g.user.id, bowl_id=bowl.id, picked_team=picked_team))
    playing = update_participation(g.user, season)
    db.session.commit()

    unlocked = get_unlocked_bowls(season)
    mine = picks_of(g.user, season)
    return jsonify({'success': True, 'is_active': playing,
                    'total_picks': sum(1 for b in unlocked if b.id in mine),
                    'total_bowls': len(unlocked)})


@bp.route('/api/clear-picks', methods=['POST'])
@login_required
def clear_picks():
    """Clear this person's picks for games that have not started."""
    season = current_season()
    unlocked_ids = [bowl.id for bowl in get_unlocked_bowls(season)]
    if not unlocked_ids:
        return jsonify({'success': False, 'error': 'No unlocked games to clear'}), 400
    Pick.query.filter(Pick.user_id == g.user.id, Pick.bowl_id.in_(unlocked_ids)).delete(
        synchronize_session=False)
    update_participation(g.user, season)
    db.session.commit()
    return jsonify({'success': True})


@bp.route('/api/randomize-picks', methods=['POST'])
@login_required
def randomize_picks():
    """Pick at random for every open game this person has not picked."""
    season = current_season()
    unlocked = get_unlocked_bowls(season)
    if not unlocked:
        return jsonify({'success': False, 'error': 'No unlocked games available'}), 400
    mine = picks_of(g.user, season)
    for bowl in unlocked:
        if bowl.id not in mine:
            db.session.add(Pick(user_id=g.user.id, bowl_id=bowl.id,
                                picked_team=random.choice(TEAMS)))
    update_participation(g.user, season)
    db.session.commit()
    # Only games on the picks page: earlier games have no row there to update.
    mine = picks_of(g.user, season)
    return jsonify({'success': True,
                    'picks': {b.id: mine[b.id].picked_team for b in unlocked}})


# --- Pool admin ---------------------------------------------------------------

def data_file(season):
    return os.path.join(DATA_DIR, f'bowls_{season}.json')


@bp.route('/admin')
@admin_required
def admin_index():
    return render_template('admin_index.html')


@bp.route('/admin/season', methods=['POST'])
@admin_required
def admin_season():
    """Switch the pool to another season; earlier seasons move to History."""
    season = request.form.get('season', type=int)
    if season is None or not 2000 <= season <= 2100:
        flash('Enter the year the season starts in, such as 2027', 'error')
    else:
        Option.set('season', str(season))
        season_group(season)
        db.session.commit()
        flash(f'The pool is now on the {season} season', 'success')
    return redirect(url_for('bowl.admin_index'))


@bp.route('/admin/scores', methods=['GET', 'POST'])
@admin_required
def admin_scores():
    season = current_season()
    if request.method == 'POST':
        bowl = Bowl.query.filter_by(id=request.form.get('bowl_id', type=int),
                                    season=season).first()
        status = request.form.get('status', 'not_started')
        if bowl and status in GAME_STATUSES:
            bowl.favored_team_score = request.form.get('favored_team_score', type=int)
            bowl.opponent_score = request.form.get('opponent_score', type=int)
            bowl.status = status
            bowl.is_ignored = request.form.get('is_ignored') == 'on'
            if status != 'in_progress':
                bowl.live = None
            db.session.commit()
            flash(f'Updated {bowl.name}', 'success')
        return redirect(url_for('bowl.admin_scores'))
    bowls = Bowl.query.filter_by(season=season).order_by(Bowl.datetime_utc).all()
    return render_template('admin_scores.html', bowls=bowls)


@bp.route('/admin/update-scores', methods=['POST'])
@admin_required
def admin_update_scores():
    """Fetch scores from ESPN now instead of waiting for the next poll."""
    error = ScoreUpdater(current_app._get_current_object()).update_scores()
    if error:
        flash(f'Error updating scores: {error}', 'error')
    else:
        flash('Score update triggered successfully', 'success')
    return redirect(url_for('bowl.admin_scores'))


def _bowl_fields():
    """Validated game fields from the posted form. Raises ValueError."""
    name = clean_text(request.form.get('name'), 100)
    favored_team = clean_text(request.form.get('favored_team'), 100)
    opponent = clean_text(request.form.get('opponent'), 100)
    if not name or not favored_team or not opponent:
        raise ValueError('Bowl name, favored team, and opponent are required')
    try:
        datetime_utc = datetime.fromisoformat(request.form.get('datetime_utc') or '')
        spread = float(request.form.get('spread') or '')
    except ValueError:
        raise ValueError('Invalid date/time or spread') from None
    return dict(name=name, favored_team=favored_team, opponent=opponent,
                datetime_utc=datetime_utc, spread=spread,
                round=clean_text(request.form.get('round'), 50) or 'first_round',
                tv_channel=clean_text(request.form.get('tv_channel'), 50) or None)


@bp.route('/admin/bowls', methods=['GET', 'POST'])
@admin_required
def admin_bowls():
    season = current_season()
    if request.method == 'POST':
        action = request.form.get('action')
        bowl = Bowl.query.filter_by(id=request.form.get('bowl_id', type=int),
                                    season=season).first()
        try:
            if action == 'add':
                bowl = Bowl(season=season, **_bowl_fields())
                db.session.add(bowl)
                flash(f'Added {bowl.name}', 'success')
            elif action == 'edit' and bowl:
                for key, value in _bowl_fields().items():
                    setattr(bowl, key, value)
                flash(f'Updated {bowl.name}', 'success')
            elif action == 'delete' and bowl:
                db.session.delete(bowl)
                flash(f'Deleted {bowl.name}', 'success')
            db.session.commit()
        except ValueError as ex:
            db.session.rollback()
            flash(str(ex), 'error')
        return redirect(url_for('bowl.admin_bowls'))

    bowls = Bowl.query.filter_by(season=season).order_by(Bowl.datetime_utc).all()
    editing = Bowl.query.filter_by(id=request.args.get('edit', type=int), season=season).first()
    return render_template('admin_bowls.html', bowls=bowls, editing_bowl=editing,
                           bowl_data_file=os.path.basename(data_file(season)))


@bp.route('/admin/bowls/import', methods=['POST'])
@admin_required
def admin_import_bowls():
    """Add or update every game of the season from its data file."""
    season = current_season()
    path = data_file(season)
    try:
        summary = import_bowls(path, season)
    except Exception as ex:
        db.session.rollback()
        current_app.logger.exception('Importing bowls from %s failed', path)
        flash(f'Error updating bowl games: {ex}', 'error')
        return redirect(url_for('bowl.admin_bowls'))
    flash(f"Bowl games updated from {os.path.basename(path)}: "
          f"{len(summary['added'])} added, {len(summary['updated'])} updated, "
          f"{len(summary['unchanged'])} unchanged, {len(summary['skipped'])} skipped", 'success')
    if summary['reordered']:
        flash('Team order changed (teams swapped, existing picks kept on the same team): '
              + ', '.join(summary['reordered']), 'success')
    if summary['skipped']:
        flash('Skipped because the game has started or its round is locked: '
              + ', '.join(summary['skipped']), 'error')
    return redirect(url_for('bowl.admin_bowls'))


def _round_names_in_games(season):
    return {row[0] for row in db.session.query(Bowl.round).filter_by(season=season).distinct()}


@bp.route('/admin/rounds', methods=['GET', 'POST'])
@admin_required
def admin_rounds():
    season = current_season()
    if request.method == 'POST':
        action = request.form.get('action')
        if action == 'toggle':
            entry = Round.query.filter_by(season=season,
                                          round_name=request.form.get('round_name')).first()
            if entry:
                entry.is_locked = not entry.is_locked
                db.session.commit()
                flash(f'Round "{entry.round_name}" is now '
                      f'{"locked" if entry.is_locked else "unlocked"}', 'success')
        elif action == 'sync':
            existing = {r.round_name for r in Round.query.filter_by(season=season)}
            missing = _round_names_in_games(season) - existing
            for name in missing:
                db.session.add(Round(season=season, round_name=name,
                                     display_order=ROUND_ORDER.get(name, 999)))
            db.session.commit()
            flash(f'Synced round status: added {len(missing)} new round(s)', 'success')
        return redirect(url_for('bowl.admin_rounds'))

    rounds = Round.query.filter_by(season=season).order_by(Round.display_order).all()
    game_counts = {r.round_name: Bowl.query.filter_by(season=season, round=r.round_name).count()
                   for r in rounds}
    return render_template('admin_rounds.html', rounds=rounds, game_counts=game_counts,
                           missing_rounds=_round_names_in_games(season) - set(game_counts))


@bp.route('/admin/test-mode', methods=['GET', 'POST'])
@admin_required
def admin_test_mode():
    """Override the pool's clock to try out pick locking and the scoreboard."""
    if request.method == 'POST':
        action = request.form.get('action')
        if action == 'set':
            try:
                override = datetime.fromisoformat(request.form.get('override_datetime') or '')
            except ValueError:
                flash('Invalid datetime format', 'error')
            else:
                Option.set('override_datetime', override.isoformat())
                db.session.commit()
                flash(f'Test mode enabled: Time set to {override:%Y-%m-%d %H:%M} UTC', 'success')
        elif action == 'clear':
            Option.set('override_datetime', None)
            db.session.commit()
            flash('Test mode disabled: Using real time', 'success')
        return redirect(url_for('bowl.admin_test_mode'))

    first = (Bowl.query.filter_by(season=current_season())
             .order_by(Bowl.datetime_utc).first())
    return render_template(
        'admin_test_mode.html', settings={'override_datetime': override_datetime()},
        current_datetime=now(), real_datetime=utcnow(), first_bowl=first,
        t_before=first.datetime_utc - timedelta(hours=1) if first else None,
        t_after=first.datetime_utc + timedelta(hours=1) if first else None)


@bp.route('/admin/skin', methods=['GET', 'POST'])
@admin_required
def admin_skin():
    """Choose the skin everyone sees, or rotate skins daily."""
    available = skins.available_skins()
    if request.method == 'POST':
        fixed = request.form.get('skin', skins.DEFAULT)
        if fixed != skins.DEFAULT and not skins.is_skin(fixed):
            flash('Unknown skin', 'error')
            return redirect(url_for('bowl.admin_skin'))
        rotation = []
        if request.form.get('mode') == 'rotate':
            rotation = skins.parse_rotation(','.join(request.form.getlist('rotation')))
            if len(rotation) < 2:
                flash('Pick at least two looks to rotate through', 'error')
                return redirect(url_for('bowl.admin_skin'))
        Option.set('skin', '' if fixed == skins.DEFAULT else fixed)
        Option.set('skin_rotation', ','.join(rotation))
        db.session.commit()
        flash('Skin settings saved', 'success')
        return redirect(url_for('bowl.admin_skin'))

    fixed = Option.get('skin') or skins.DEFAULT
    rotation_text = Option.get('skin_rotation')
    titles = {s['name']: s['title'] for s in available}
    today = skins.pool_today()
    schedule = []
    for offset in range(7):
        day = today + timedelta(days=offset)
        schedule.append((day, titles.get(skins.skin_for_day(fixed, rotation_text, day),
                                         'Standard')))
    return render_template('admin_skin.html', available=available, fixed=fixed,
                           rotation=skins.parse_rotation(rotation_text), schedule=schedule,
                           default_name=skins.DEFAULT)


# --- Addresses from the old bowl.libertyfamily.us site ------------------------
# Caddy will redirect that host to /bowl/<path>; these keep emailed login
# links and bookmarks working.

@bp.route('/login')
def legacy_login():
    return redirect(url_for('auth.login', token=request.args.get('token'),
                            next=url_for('bowl.start')))


@bp.route('/profile')
def legacy_profile():
    return redirect(url_for('auth.profile'))


@bp.route('/history/2025')
def history_2025():
    return history_season(FIRST_SEASON)


@bp.route('/admin/participants')
def legacy_participants():
    return redirect(url_for('admin.users'))


@bp.route('/admin/email-participants')
def legacy_email():
    return redirect(url_for('admin.email'))


@bp.route('/admin/backup')
@bp.route('/admin/backup/download')
def legacy_backup():
    return redirect(url_for('admin.index'))
