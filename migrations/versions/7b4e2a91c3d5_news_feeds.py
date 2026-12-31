"""news feeds

Revision ID: 7b4e2a91c3d5
Revises: 3a7c9e5d1b20
Create Date: 2027-01-01 00:30:00

"""
from alembic import op
import sqlalchemy as sa

revision = '7b4e2a91c3d5'
down_revision = '3a7c9e5d1b20'
branch_labels = None
depends_on = None

GOOGLE = 'https://news.google.com/rss/search?q=site:{}+when:1d&hl=en-US&gl=US&ceid=US:en'
# The starting list; the admin page edits it afterwards. The Associated
# Press and Reuters publish no feeds of their own, so theirs come by way
# of Google News. See doc/news.md.
FEEDS = (
    ('AP News', GOOGLE.format('apnews.com')),
    ('Reuters', GOOGLE.format('reuters.com')),
    ('BBC News', 'https://feeds.bbci.co.uk/news/rss.xml'),
    ('NPR', 'https://feeds.npr.org/1001/rss.xml'),
    ('PBS NewsHour', 'https://www.pbs.org/newshour/feeds/rss/headlines'),
    ('Christian Science Monitor', 'https://rss.csmonitor.com/feeds/all'),
    ('The Hill', 'https://thehill.com/homenews/feed/'),
    ('NewsNation', 'https://www.newsnationnow.com/feed/'),
    ('Tangle', 'https://www.readtangle.com/rss/'),
    ('FactCheck.org', 'https://www.factcheck.org/feed/'),
)


def upgrade():
    feeds = op.create_table(
        'news_feeds',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=60), nullable=False),
        sa.Column('url', sa.String(length=500), nullable=False),
        sa.Column('is_active', sa.Boolean(), server_default='1', nullable=False),
        sa.Column('fetched_at', sa.DateTime(), nullable=True),
        sa.Column('error', sa.String(length=200), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('url'))
    op.create_table(
        'news_items',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('feed_id', sa.Integer(), nullable=False),
        sa.Column('guid', sa.String(length=500), nullable=False),
        sa.Column('title', sa.String(length=300), nullable=False),
        sa.Column('link', sa.String(length=1000), nullable=False),
        sa.Column('summary', sa.String(length=400), nullable=True),
        sa.Column('published_at', sa.DateTime(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['feed_id'], ['news_feeds.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('feed_id', 'guid'))
    with op.batch_alter_table('news_items', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_news_items_published_at'), ['published_at'],
                              unique=False)
    op.bulk_insert(feeds, [{'name': name, 'url': url} for name, url in FEEDS])


def downgrade():
    op.drop_table('news_items')
    op.drop_table('news_feeds')
