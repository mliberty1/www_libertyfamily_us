"""Game results: one row per finished game, one per player in it."""
from ..models import db, utcnow


class GameResult(db.Model):
    __tablename__ = 'game_results'

    id = db.Column(db.Integer, primary_key=True)
    game = db.Column(db.String(30), nullable=False, index=True)     # key in games.GAMES
    played_on = db.Column(db.Date, nullable=False, index=True)
    event = db.Column(db.String(60))                                # e.g. "Christmas 2026"
    # Chosen by the scorecard, so saving the same game again updates it.
    client_id = db.Column(db.String(64), nullable=False, unique=True)
    recorded_by_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)
    detail = db.Column(db.JSON)                                     # per-round data, by game

    recorded_by = db.relationship('User')
    players = db.relationship('GamePlayer', back_populates='result', order_by='GamePlayer.position',
                              cascade='all, delete-orphan')

    def standings(self):
        """[(rank, player)] best first; ties share a rank and the next is skipped."""
        ranked, rank, previous = [], 0, None
        for index, player in enumerate(sorted(self.players, key=lambda p: (-p.score, p.position))):
            if player.score != previous:
                rank, previous = index + 1, player.score
            ranked.append((rank, player))
        return ranked

    def winners(self):
        return [player for rank, player in self.standings() if rank == 1]


class GamePlayer(db.Model):
    __tablename__ = 'game_players'
    __table_args__ = (db.UniqueConstraint('result_id', 'position'),)

    id = db.Column(db.Integer, primary_key=True)
    result_id = db.Column(db.Integer, db.ForeignKey('game_results.id', ondelete='CASCADE'),
                          nullable=False, index=True)
    position = db.Column(db.Integer, nullable=False)                # seat order
    name = db.Column(db.String(20), nullable=False)                 # as typed on the scorecard
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), index=True)  # None for a guest
    score = db.Column(db.Integer, nullable=False)

    result = db.relationship('GameResult', back_populates='players')
    user = db.relationship('User')
