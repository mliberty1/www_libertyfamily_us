"""Bowl pool data. Every game, pick, and round belongs to a season, named
for the year it starts in: season 2026 runs from December 2026 into
January 2027. People are the site's users; a season's participants are the
members of that season's bowl group.
"""
from datetime import datetime

from ..models import STATUS_IN, Group, Membership, User, db, utcnow

APP_KEY = 'bowl'
ROUND_ORDER = {'first_round': 1, 'quarterfinals': 2, 'semifinals': 3, 'championship': 4}


class Option(db.Model):
    """Small named pool-wide values: the current season, the skin, and the
    test-mode clock."""
    __tablename__ = 'bowl_options'

    key = db.Column(db.String(50), primary_key=True)
    value = db.Column(db.Text)

    @staticmethod
    def get(key, default=None):
        option = db.session.get(Option, key)
        return option.value if option and option.value not in (None, '') else default

    @staticmethod
    def set(key, value):
        option = db.session.get(Option, key)
        if option is None:
            option = Option(key=key)
            db.session.add(option)
        option.value = value


def default_season(today=None):
    today = today or utcnow()
    return today.year if today.month >= 7 else today.year - 1


def current_season():
    value = Option.get('season')
    return int(value) if value else default_season()


def override_datetime():
    """The test-mode clock, or None when the pool runs on real time."""
    value = Option.get('override_datetime')
    return datetime.fromisoformat(value) if value else None


def now():
    """Current UTC time as the pool sees it (test mode can override it)."""
    return override_datetime() or utcnow()


def season_group(season):
    """The group whose members play in this season; created on first use."""
    group = Group.query.filter_by(app=APP_KEY, year=season).first()
    return group or Group.ensure(f'Bowl pool {season}', APP_KEY, season)


def participants(season):
    """People playing this season, in a stable order."""
    group = Group.query.filter_by(app=APP_KEY, year=season).first()
    if group is None:
        return []
    return (User.query.join(Membership)
            .filter(Membership.group_id == group.id, Membership.status == STATUS_IN)
            .order_by(User.id).all())


class Round(db.Model):
    __tablename__ = 'bowl_rounds'
    __table_args__ = (db.UniqueConstraint('season', 'round_name'),)

    id = db.Column(db.Integer, primary_key=True)
    season = db.Column(db.Integer, nullable=False)
    round_name = db.Column(db.String(50), nullable=False)
    is_locked = db.Column(db.Boolean, default=False, nullable=False)
    display_order = db.Column(db.Integer, nullable=False, default=0)


class Bowl(db.Model):
    __tablename__ = 'bowl_games'

    id = db.Column(db.Integer, primary_key=True)
    season = db.Column(db.Integer, nullable=False, index=True)
    name = db.Column(db.String(100), nullable=False)
    datetime_utc = db.Column(db.DateTime, nullable=False)
    round = db.Column(db.String(50), nullable=False, default='first_round')
    favored_team = db.Column(db.String(100), nullable=False)
    opponent = db.Column(db.String(100), nullable=False)
    spread = db.Column(db.Float, nullable=False)  # added to the favored team's score
    favored_team_score = db.Column(db.Integer)
    opponent_score = db.Column(db.Integer)
    # not_started, in_progress, final, canceled
    status = db.Column(db.String(20), nullable=False, default='not_started')
    is_ignored = db.Column(db.Boolean, default=False, nullable=False)
    tv_channel = db.Column(db.String(50))
    # What is happening right now while in progress, as JSON; see
    # score_updater. Stored so every web worker can show it.
    live = db.Column(db.JSON)

    picks = db.relationship('Pick', back_populates='bowl', cascade='all, delete-orphan')

    def get_winner(self):
        """Winner against the spread: 'favored', 'opponent', 'push', or None
        while the game is not final."""
        if self.status == 'canceled' or self.is_ignored:
            return 'push'
        if self.favored_team_score is None or self.opponent_score is None:
            return None
        if self.status != 'final':
            return None
        adjusted = self.favored_team_score + self.spread
        if adjusted > self.opponent_score:
            return 'favored'
        if adjusted < self.opponent_score:
            return 'opponent'
        return 'push'


class Pick(db.Model):
    __tablename__ = 'bowl_picks'
    __table_args__ = (db.UniqueConstraint('user_id', 'bowl_id'),)

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    bowl_id = db.Column(db.Integer, db.ForeignKey('bowl_games.id'), nullable=False, index=True)
    picked_team = db.Column(db.String(20), nullable=False)  # 'favored' or 'opponent'

    user = db.relationship('User')
    bowl = db.relationship('Bowl', back_populates='picks')

    def is_winner(self):
        """True or False once the game is decided; None for a push or no result."""
        winner = self.bowl.get_winner()
        if winner in (None, 'push'):
            return None
        return self.picked_team == winner
