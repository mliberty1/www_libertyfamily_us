from datetime import datetime, timedelta

import pytest

from family.models import db, utcnow
from family.news import fetch
from family.news.models import NewsFeed, NewsItem

NOW = datetime(2027, 1, 2, 12, 0)

RSS = '''<?xml version="1.0"?><rss version="2.0"><channel><title>Example</title>
<item><title>Storm &amp;amp; flood - Example Wire</title><link>https://example.com/storm</link>
  <guid>storm-1</guid><pubDate>Sat, 02 Jan 2027 10:00:00 GMT</pubDate>
  <description>&lt;p&gt;Heavy &lt;b&gt;rain&lt;/b&gt; fell.&lt;/p&gt;&lt;script&gt;alert(1)&lt;/script&gt;</description></item>
<item><title>Same again</title><link>https://example.com/again</link><guid>storm-1</guid></item>
<item><title>Bad link</title><link>javascript:alert(1)</link><guid>bad</guid></item>
<item><title></title><link>https://example.com/untitled</link></item>
<item><title>From the future</title><link>https://example.com/future</link>
  <pubDate>Sat, 02 Jan 2029 10:00:00 GMT</pubDate></item>
<item><title>Repeats itself here</title><link>https://example.com/repeat</link>
  <description>&lt;a href="x"&gt;Repeats itself here&lt;/a&gt; Example</description></item>
</channel></rss>'''

ATOM = '''<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><title>A</title>
<entry><title>Atom story</title><link href="https://example.org/atom"/><id>tag:a,1</id>
  <updated>2027-01-01T08:00:00Z</updated><summary>Plain summary.</summary></entry></feed>'''


def test_parse_rss_keeps_only_safe_text_and_links():
    items = fetch.parse(RSS, 'Example Wire', NOW)
    assert [i['title'] for i in items] == ['Storm & flood', 'From the future',
                                           'Repeats itself here']
    storm, future, repeat = items
    assert storm['link'] == 'https://example.com/storm'
    assert storm['published_at'] == datetime(2027, 1, 2, 10, 0)
    assert '<' not in storm['summary'] and storm['summary'].startswith('Heavy rain fell.')
    assert future['published_at'] == NOW          # never later than now
    assert repeat['summary'] is None


def test_parse_atom():
    item, = fetch.parse(ATOM, 'A', NOW)
    assert (item['title'], item['link'], item['guid'], item['summary']) == (
        'Atom story', 'https://example.org/atom', 'tag:a,1', 'Plain summary.')
    assert item['published_at'] == datetime(2027, 1, 1, 8, 0)


def test_plain_text_truncates_on_a_word():
    assert fetch.plain_text('one two three four', 12) == 'one two…'


@pytest.fixture
def feeds(app, monkeypatch):
    """Replace the seeded feeds with two test feeds served from memory."""
    NewsFeed.query.delete()
    good = NewsFeed(name='Example Wire', url='https://example.com/rss')
    bad = NewsFeed(name='Broken', url='https://broken.example/rss')
    db.session.add_all([good, bad])
    db.session.commit()
    pages = {good.url: RSS.encode()}

    def download(url):
        if url not in pages:
            raise OSError('could not connect')
        return pages[url]
    monkeypatch.setattr(fetch, 'download', download)
    return good, bad, pages


def test_migration_seeds_feeds(app):
    names = {feed.name for feed in NewsFeed.query}
    assert {'AP News', 'BBC News', 'NPR', 'PBS NewsHour'} <= names


def test_refresh_adds_once_and_records_failures(feeds):
    good, bad, _pages = feeds
    assert fetch.refresh_all() == 3
    assert fetch.refresh_all() == 0               # nothing is added twice
    assert good.error is None and good.fetched_at is not None
    assert bad.error == 'could not connect'
    assert NewsItem.query.count() == 3


def test_refresh_drops_old_headlines(feeds):
    good, _bad, _pages = feeds
    good.items.append(NewsItem(guid='old', title='Old', link='https://example.com/old',
                               published_at=utcnow() - timedelta(days=fetch.KEEP_DAYS + 1)))
    db.session.commit()
    fetch.refresh_all()
    assert NewsItem.query.filter_by(guid='old').count() == 0


def test_a_page_that_is_not_a_feed_is_an_error(feeds):
    good, _bad, pages = feeds
    pages[good.url] = b'<html><body>Not a feed</body></html>'
    fetch.refresh_all()
    assert 'no headlines' in good.error


def test_news_page_filters_by_source(client, admin, feeds):
    good, bad, _pages = feeds
    fetch.refresh_all()
    bad.items.append(NewsItem(guid='b', title='Other story', link='https://broken.example/b',
                              published_at=utcnow()))
    db.session.commit()
    page = client.get('/news/').get_data(as_text=True)
    assert 'Storm &amp; flood' in page and 'Other story' in page
    assert 'href="https://example.com/storm" target="_blank" rel="noopener noreferrer"' in page
    page = client.get(f'/news/?source={bad.id}').get_data(as_text=True)
    assert 'Other story' in page and 'Storm' not in page
    bad.is_active = False
    db.session.commit()
    assert 'Other story' not in client.get('/news/').get_data(as_text=True)


def test_combined_list_limits_each_feed(client, admin, feeds, monkeypatch):
    good, _bad, _pages = feeds
    from family import news
    monkeypatch.setattr(news, 'PER_FEED', 2)
    fetch.refresh_all()
    assert client.get('/news/').get_data(as_text=True).count('<li>\n') == 2
    assert client.get(f'/news/?source={good.id}').get_data(as_text=True).count('<li>\n') == 3


def test_ago():
    from family.news import ago
    now = utcnow()
    assert ago(now - timedelta(minutes=5)) == '5 min ago'
    assert ago(now - timedelta(hours=5)) == '5 h ago'
    assert ago(now - timedelta(days=3)) == '3 days ago'


def test_feed_admin_needs_admin(client, make_user, sign_in):
    assert client.get('/news/admin').status_code == 302
    sign_in(make_user('Pat Example'))
    assert client.get('/news/admin').status_code == 403
    assert client.post('/news/admin', data={'action': 'refresh'}).status_code == 403


def test_feed_admin_adds_hides_and_removes(client, admin, feeds):
    good, _bad, pages = feeds
    pages['https://new.example/atom'] = ATOM.encode()
    assert client.get('/news/admin').status_code == 200
    client.post('/news/admin', data={'action': 'add', 'name': 'New Source',
                                     'url': 'https://new.example/atom'})
    new = NewsFeed.query.filter_by(name='New Source').one()
    assert len(new.items) == 1 and new.error is None
    for data in ({'name': 'Again', 'url': 'https://new.example/atom'},
                 {'name': 'Bad', 'url': 'ftp://new.example/x'},
                 {'name': '', 'url': 'https://other.example/x'}):
        client.post('/news/admin', data={'action': 'add', **data})
    assert NewsFeed.query.count() == 3
    client.post('/news/admin', data={'action': 'add', 'name': 'Dead',
                                     'url': 'https://dead.example/rss'})
    assert NewsFeed.query.filter_by(name='Dead').one().error == 'could not connect'

    client.post('/news/admin', data={'action': 'toggle', 'feed_id': new.id})
    assert db.session.get(NewsFeed, new.id).is_active is False
    client.post('/news/admin', data={'action': 'refresh'})
    assert NewsItem.query.filter_by(feed_id=good.id).count() == 3
    client.post('/news/admin', data={'action': 'delete', 'feed_id': new.id})
    assert db.session.get(NewsFeed, new.id) is None
    assert NewsItem.query.filter_by(feed_id=new.id).count() == 0


def test_news_is_for_admins_only(client, make_user, sign_in):
    assert b'/news/' not in client.get('/').data
    assert client.get('/news/').status_code == 302
    sign_in(make_user('Pat Example'))
    assert b'/news/' not in client.get('/').data
    assert client.get('/news/').status_code == 403
    sign_in(make_user('Admin Person', is_admin=True))
    assert b'/news/' in client.get('/').data
    assert client.get('/news/').status_code == 200


def test_refresh_command(app, feeds):
    result = app.test_cli_runner().invoke(args=['news', 'refresh'])
    assert '3 new headlines' in result.output and 'Broken: could not connect' in result.output
