"""Gift exchanges: circles of people, their exchanges, and who has whom."""
from ..models import STATUS_IN, STATUS_INVITED, STATUS_OUT, Group, db

APP_KEY = 'exchange'
SETUP, DRAFT, PUBLISHED = 'setup', 'draft', 'published'


class Circle(db.Model):
    """One side of the family. Its exchanges are drawn together, so that
    nobody gets the same person twice in a year."""
    __tablename__ = 'exchange_circles'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(60), nullable=False, unique=True)

    exchanges = db.relationship('Exchange', back_populates='circle', order_by='Exchange.id')

    def years(self):
        """Years with any entry, newest first."""
        rows = (db.session.query(ExchangeYear.year).join(Exchange)
                .filter(Exchange.circle_id == self.id).distinct())
        return sorted((row[0] for row in rows), reverse=True)


class Exchange(db.Model):
    """A yearly exchange such as gifts or stockings, with its usual limits."""
    __tablename__ = 'exchanges'
    __table_args__ = (db.UniqueConstraint('circle_id', 'name'),)

    id = db.Column(db.Integer, primary_key=True)
    circle_id = db.Column(db.Integer, db.ForeignKey('exchange_circles.id'), nullable=False)
    name = db.Column(db.String(60), nullable=False)
    dollar_limit = db.Column(db.Integer)
    item_limit = db.Column(db.Integer)
    note = db.Column(db.String(200))

    circle = db.relationship('Circle', back_populates='exchanges')
    years = db.relationship('ExchangeYear', back_populates='exchange',
                            order_by='ExchangeYear.year', cascade='all, delete-orphan')

    @property
    def title(self):
        return f'{self.circle.name} {self.name}'

    def year(self, year):
        return ExchangeYear.query.filter_by(exchange_id=self.id, year=year).first()


class ExchangeYear(db.Model):
    """One year of an exchange. The limits are copied here so that changing
    them later does not rewrite earlier years."""
    __tablename__ = 'exchange_years'
    __table_args__ = (db.UniqueConstraint('exchange_id', 'year'),)

    id = db.Column(db.Integer, primary_key=True)
    exchange_id = db.Column(db.Integer, db.ForeignKey('exchanges.id'), nullable=False)
    year = db.Column(db.Integer, nullable=False, index=True)
    dollar_limit = db.Column(db.Integer)
    item_limit = db.Column(db.Integer)
    note = db.Column(db.String(200))
    status = db.Column(db.String(10), nullable=False, default=SETUP)
    # The people taking part. None for years entered as history.
    group_id = db.Column(db.Integer, db.ForeignKey('groups.id'))

    exchange = db.relationship('Exchange', back_populates='years')
    group = db.relationship('Group')
    assignments = db.relationship('Assignment', back_populates='exchange_year',
                                  cascade='all, delete-orphan')

    @property
    def title(self):
        return f'{self.exchange.title} {self.year}'

    @property
    def is_published(self):
        return self.status == PUBLISHED

    def limits_text(self):
        """'Spend up to $60 on at most 4 items.' or '' when nothing is set."""
        parts = []
        if self.dollar_limit:
            parts.append(f'up to ${self.dollar_limit}')
        if self.item_limit:
            parts.append(f'on at most {self.item_limit} item{"" if self.item_limit == 1 else "s"}')
        return f'Spend {" ".join(parts)}.' if self.dollar_limit else (
            f'Give at most {self.item_limit} item{"" if self.item_limit == 1 else "s"}.'
            if self.item_limit else '')

    def participants(self):
        """The people to draw: the group's members, else whoever gave."""
        if self.group is not None:
            return self.group.members()
        return sorted((a.giver for a in self.assignments), key=lambda user: user.name)

    def answers(self):
        """{'in': [...], 'out': [...], 'invited': [...]} of active people, by name."""
        result = {STATUS_IN: [], STATUS_OUT: [], STATUS_INVITED: []}
        if self.group is not None:
            for entry in sorted(self.group.memberships, key=lambda m: m.user.name):
                if entry.user.is_active:
                    result[entry.status].append(entry.user)
        return result

    def limits_short(self):
        """'$60 limit, 4 items at most' for emails; '' when nothing is set."""
        parts = []
        if self.dollar_limit:
            parts.append(f'${self.dollar_limit} limit')
        if self.item_limit:
            parts.append(f'{self.item_limit} item{"" if self.item_limit == 1 else "s"} at most')
        return ', '.join(parts)

    def pairs(self):
        """{giver_id: receiver_id}"""
        return {a.giver_id: a.receiver_id for a in self.assignments}

    def set_pairs(self, pairs):
        self.assignments.clear()
        db.session.flush()
        for giver_id, receiver_id in pairs.items():
            self.assignments.append(Assignment(giver_id=giver_id, receiver_id=receiver_id))

    def ensure_group(self):
        if self.group is None:
            self.group = Group.ensure(self.title, APP_KEY, self.year)
            self.group.self_service = True
            self.group.invite_only = True
        return self.group


class Assignment(db.Model):
    __tablename__ = 'exchange_assignments'
    __table_args__ = (db.UniqueConstraint('exchange_year_id', 'giver_id'),)

    id = db.Column(db.Integer, primary_key=True)
    exchange_year_id = db.Column(db.Integer, db.ForeignKey('exchange_years.id', ondelete='CASCADE'),
                                 nullable=False, index=True)
    giver_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    receiver_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)

    exchange_year = db.relationship('ExchangeYear', back_populates='assignments')
    giver = db.relationship('User', foreign_keys=[giver_id])
    receiver = db.relationship('User', foreign_keys=[receiver_id])

