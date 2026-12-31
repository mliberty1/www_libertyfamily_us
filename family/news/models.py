"""News: the feeds to read, and the headlines fetched from them."""
from ..models import db, utcnow


class NewsFeed(db.Model):
    __tablename__ = 'news_feeds'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(60), nullable=False)
    url = db.Column(db.String(500), nullable=False, unique=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True, server_default='1')
    fetched_at = db.Column(db.DateTime)
    error = db.Column(db.String(200))       # why the last fetch failed, if it did

    items = db.relationship('NewsItem', back_populates='feed', cascade='all, delete-orphan',
                            passive_deletes=True)


class NewsItem(db.Model):
    __tablename__ = 'news_items'
    __table_args__ = (db.UniqueConstraint('feed_id', 'guid'),)

    id = db.Column(db.Integer, primary_key=True)
    feed_id = db.Column(db.Integer, db.ForeignKey('news_feeds.id', ondelete='CASCADE'),
                        nullable=False)
    guid = db.Column(db.String(500), nullable=False)
    title = db.Column(db.String(300), nullable=False)
    link = db.Column(db.String(1000), nullable=False)
    summary = db.Column(db.String(400))
    published_at = db.Column(db.DateTime, nullable=False, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    feed = db.relationship('NewsFeed', back_populates='items')
