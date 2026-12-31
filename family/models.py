"""Shared data model: people, login links, groups, and the email log.

The models are the source of truth for the schema; see doc/users.md.
"""
import secrets
from datetime import datetime, timezone

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import MetaData

# Named constraints let Alembic alter SQLite tables in batch mode.
NAMING_CONVENTION = {
    'ix': 'ix_%(column_0_label)s',
    'uq': 'uq_%(table_name)s_%(column_0_name)s',
    'ck': 'ck_%(table_name)s_%(constraint_name)s',
    'fk': 'fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s',
    'pk': 'pk_%(table_name)s',
}

db = SQLAlchemy(metadata=MetaData(naming_convention=NAMING_CONVENTION))

STATUS_IN = 'in'
STATUS_OUT = 'out'
STATUSES = (STATUS_IN, STATUS_OUT)            # the answers a person can give
STATUS_INVITED = 'invited'                     # asked, no answer yet

SOURCE_HUB = 'hub'


def utcnow():
    """Current UTC time, naive, which is how SQLite stores it."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Household(db.Model):
    """People who live together; the exchange draw keeps them apart."""
    __tablename__ = 'households'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False, unique=True)

    members = db.relationship('User', back_populates='household')


class User(db.Model):
    __tablename__ = 'users'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    nickname = db.Column(db.String(50))
    email = db.Column(db.String(254), index=True)   # may be shared, e.g. by a couple
    is_admin = db.Column(db.Boolean, nullable=False, default=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    # Shown only the gift exchanges: no other sub-apps on the front page, no menu.
    exchange_only = db.Column(db.Boolean, nullable=False, default=False, server_default='0')
    household_id = db.Column(db.Integer, db.ForeignKey('households.id'))
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    household = db.relationship('Household', back_populates='members')
    tokens = db.relationship('LoginToken', back_populates='user',
                             cascade='all, delete-orphan',
                             order_by='LoginToken.id')
    memberships = db.relationship('Membership', back_populates='user',
                                  cascade='all, delete-orphan')

    @property
    def display_name(self):
        return self.nickname or self.name

    def in_app(self, app_key):
        """True for admins and for anyone who is in one of the app's groups."""
        return self.is_admin or any(
            m.status == STATUS_IN and m.group.app == app_key for m in self.memberships)

    @property
    def active_tokens(self):
        return [t for t in self.tokens if t.revoked_at is None]

    def login_token(self):
        """The token to hand out: the newest hub one, else any live one,
        else a new one (added to the session, not committed)."""
        live = self.active_tokens
        hub = [t for t in live if t.source == SOURCE_HUB]
        if hub or live:
            return (hub or live)[-1]
        return self.issue_token()

    def issue_token(self, source=SOURCE_HUB, token=None):
        entry = LoginToken(user=self, source=source,
                           token=token or secrets.token_urlsafe(32))
        db.session.add(entry)
        return entry

    def reissue_token(self):
        """Revoke every existing link and issue one new one."""
        now = utcnow()
        for entry in self.active_tokens:
            entry.revoked_at = now
        return self.issue_token()


def short_names(users):
    """{user_id: name}: the nickname or name, but the full name for anyone
    whose short name is shared with someone else in the list."""
    users = list(users)
    short = [user.display_name for user in users]
    return {user.id: name if short.count(name) == 1 else user.name
            for user, name in zip(users, short)}


class LoginToken(db.Model):
    """A personal login link. Stored as-is so it can be shown and emailed."""
    __tablename__ = 'login_tokens'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    token = db.Column(db.String(128), nullable=False, unique=True)
    source = db.Column(db.String(20), nullable=False, default=SOURCE_HUB)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    revoked_at = db.Column(db.DateTime)

    user = db.relationship('User', back_populates='tokens')

    @staticmethod
    def find_valid(token):
        """The live token row for an active person, or None."""
        if not token:
            return None
        entry = LoginToken.query.filter_by(token=token, revoked_at=None).first()
        return entry if entry and entry.user.is_active else None


class Group(db.Model):
    """A set of people for one sub-application, optionally for one year."""
    __tablename__ = 'groups'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False, unique=True)
    app = db.Column(db.String(30), nullable=False)
    year = db.Column(db.Integer)
    self_service = db.Column(db.Boolean, nullable=False, default=False)
    # With self_service: only people an admin has invited may answer.
    invite_only = db.Column(db.Boolean, nullable=False, default=False, server_default='0')

    memberships = db.relationship('Membership', back_populates='group',
                                  cascade='all, delete-orphan')

    def members(self):
        """Active people who are in, by name."""
        return (User.query.join(Membership)
                .filter(Membership.group_id == self.id,
                        Membership.status == STATUS_IN,
                        User.is_active)
                .order_by(User.name).all())

    def may_answer(self, user):
        """Whether the user can opt themselves in or out."""
        return self.self_service and (not self.invite_only or self.status_of(user) is not None)

    def status_of(self, user):
        entry = Membership.query.filter_by(group_id=self.id, user_id=user.id).first()
        return entry.status if entry else None

    def set_status(self, user, status):
        """Set 'in', 'out', or 'invited'; None removes the row (never asked)."""
        entry = Membership.query.filter_by(group_id=self.id, user_id=user.id).first()
        if status is None:
            if entry:
                db.session.delete(entry)
        elif status not in STATUSES and status != STATUS_INVITED:
            raise ValueError(f'invalid membership status: {status!r}')
        elif entry:
            entry.status = status
        else:
            db.session.add(Membership(group=self, user=user, status=status))

    @staticmethod
    def ensure(name, app, year=None):
        group = Group.query.filter_by(name=name).first()
        if group is None:
            group = Group(name=name, app=app, year=year)
            db.session.add(group)
        return group


class Membership(db.Model):
    """'out' is an explicit opt-out; 'invited' is asked but not answered;
    no row means never asked."""
    __tablename__ = 'memberships'
    __table_args__ = (db.UniqueConstraint('group_id', 'user_id'),)

    id = db.Column(db.Integer, primary_key=True)
    group_id = db.Column(db.Integer, db.ForeignKey('groups.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    status = db.Column(db.String(10), nullable=False, default=STATUS_IN)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    group = db.relationship('Group', back_populates='memberships')
    user = db.relationship('User', back_populates='memberships')


class EmailLog(db.Model):
    __tablename__ = 'email_log'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='SET NULL'))
    to_address = db.Column(db.String(254), nullable=False)
    subject = db.Column(db.String(200), nullable=False)
    ok = db.Column(db.Boolean, nullable=False)
    detail = db.Column(db.Text)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
