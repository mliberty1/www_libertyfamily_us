"""`flask bowl import`: copy a season from the old bowl_pool site."""
from datetime import datetime

import click
from flask.cli import AppGroup

from ..cli import import_bowl_people, read_backup
from ..models import STATUS_IN, LoginToken, User, db
from ..validate import clean_email
from .models import Bowl, Option, Pick, Round, season_group

bowl_cli = AppGroup('bowl', help='Bowl pool maintenance.')

GAME_COLUMNS = ['name', 'datetime_utc', 'round', 'favored_team', 'opponent', 'spread',
                'favored_team_score', 'opponent_score', 'status', 'is_ignored', 'tv_channel']
COPIED_OPTIONS = ('skin', 'skin_rotation')


def _find_user(row):
    """The person an old participant row became: by login token, then email,
    then an exact and unique name."""
    entry = LoginToken.query.filter_by(token=row['invite_token']).first()
    if entry:
        return entry.user
    try:
        email = clean_email(row['email'])
    except ValueError:
        email = None
    if email:
        return User.query.filter_by(email=email).first()
    same_name = User.query.filter_by(name=' '.join((row['name'] or '').split())).all()
    return same_name[0] if len(same_name) == 1 else None


def import_season(database, season, replace=False):
    """Copy games, picks, rounds, and the skin choice. Returns counts."""
    existing = Bowl.query.filter_by(season=season).count()
    if existing and not replace:
        raise click.ClickException(
            f'season {season} already has {existing} games here; use --replace to '
            'discard them and their picks and import again')

    import_bowl_people(database, season)
    group = season_group(season)
    db.session.flush()
    users = {}
    for row in read_backup(database, 'SELECT * FROM participants ORDER BY id'):
        user = _find_user(row)
        if user is None:
            click.echo(f"  no person found for {row['name']!r}; their picks are skipped")
            continue
        users[row['id']] = user
        # Mirror who is on the old scoreboard, in both directions.
        if row['is_active']:
            group.set_status(user, STATUS_IN)
        elif group.status_of(user) == STATUS_IN:
            group.set_status(user, None)

    if existing:
        for bowl in Bowl.query.filter_by(season=season):
            db.session.delete(bowl)   # picks go with their game
        Round.query.filter_by(season=season).delete()
        db.session.flush()

    games = {}
    for row in read_backup(database, 'SELECT * FROM bowls ORDER BY id'):
        fields = {column: row[column] for column in GAME_COLUMNS}
        fields['datetime_utc'] = datetime.fromisoformat(fields['datetime_utc'])
        fields['is_ignored'] = bool(fields['is_ignored'])
        games[row['id']] = bowl = Bowl(season=season, **fields)
        db.session.add(bowl)
    db.session.flush()

    picks = 0
    for row in read_backup(database, 'SELECT * FROM picks ORDER BY id'):
        user, bowl = users.get(row['participant_id']), games.get(row['bowl_id'])
        if user and bowl:
            db.session.add(Pick(user_id=user.id, bowl_id=bowl.id,
                                picked_team=row['picked_team']))
            picks += 1

    rounds = read_backup(database, 'SELECT * FROM round_status ORDER BY id')
    for row in rounds:
        db.session.add(Round(season=season, round_name=row['round_name'],
                             is_locked=bool(row['is_locked']),
                             display_order=row['display_order']))

    for row in read_backup(database, 'SELECT key, value FROM site_option'):
        if row['key'] in COPIED_OPTIONS:
            Option.set(row['key'], row['value'])
    if Option.get('season') is None:
        Option.set('season', str(season))
    db.session.commit()
    return {'games': len(games), 'picks': picks, 'rounds': len(rounds),
            'participants': len(group.members())}


@bowl_cli.command('import')
@click.argument('database', type=click.Path(exists=True, dir_okay=False))
@click.option('--season', type=int, required=True,
              help='The year the season starts in, e.g. 2026.')
@click.option('--replace', is_flag=True,
              help="Discard this season's games and picks here and import again.")
def import_command(database, season, replace):
    """Import one season from a bowl_pool backup (a .db file or .sql dump).

    People are imported or matched first, as `flask users import-bowl` does.
    """
    counts = import_season(database, season, replace)
    click.echo(', '.join(f'{n} {what}' for what, n in counts.items()))
