"""Fetch the news feeds (RSS or Atom) and store their headlines.

Feed content is untrusted: only plain text and http(s) links are kept.
"""
import calendar
import html
import logging
import re
import threading
from datetime import datetime, timedelta, timezone

import feedparser
import requests

from ..models import db, utcnow
from .models import NewsFeed, NewsItem

logger = logging.getLogger(__name__)

REFRESH_INTERVAL_S = 30 * 60
KEEP_DAYS = 14
MAX_BYTES = 5_000_000
USER_AGENT = 'Mozilla/5.0 (compatible; family-news-reader)'

_TAG = re.compile(r'<[^>]*>')
_SPACE = re.compile(r'\s+')


def plain_text(value, limit):
    """Text with markup removed and whitespace collapsed, at most limit long."""
    text = _SPACE.sub(' ', html.unescape(_TAG.sub(' ', value or ''))).strip()
    if len(text) > limit:
        text = text[:limit - 1].rsplit(' ', 1)[0] + '…'
    return text


def _published(entry, now):
    parsed = entry.get('published_parsed') or entry.get('updated_parsed')
    if not parsed:
        return now
    try:
        when = datetime.fromtimestamp(calendar.timegm(parsed), timezone.utc).replace(tzinfo=None)
    except (OverflowError, ValueError):
        return now
    return min(when, now)


def parse(content, feed_name, now):
    """[{guid, title, link, summary, published_at}] from a feed document."""
    items, seen = [], set()
    for entry in feedparser.parse(content).entries:
        link = (entry.get('link') or '').strip()
        title = plain_text(entry.get('title'), 300)
        # Aggregated feeds put the source after the headline.
        title = title.removesuffix(f' - {feed_name}')
        guid = (entry.get('id') or link)[:500]
        if not title or not link.startswith(('https://', 'http://')) or len(link) > 1000 \
                or guid in seen:
            continue
        seen.add(guid)
        summary = plain_text(entry.get('summary'), 400)
        if summary.startswith(title[:40]):
            summary = ''        # just the headline again
        items.append({'guid': guid, 'title': title, 'link': link, 'summary': summary or None,
                      'published_at': _published(entry, now)})
    return items


def download(url):
    with requests.get(url, headers={'User-Agent': USER_AGENT}, timeout=20, stream=True) as response:
        response.raise_for_status()
        content = response.raw.read(MAX_BYTES + 1, decode_content=True)
    if len(content) > MAX_BYTES:
        raise ValueError('feed is too large')
    return content


def refresh_feed(feed, now=None):
    """Fetch one feed and add its new items. Returns how many were added."""
    now = now or utcnow()
    feed.fetched_at = now
    try:
        items = parse(download(feed.url), feed.name, now)
        if not items:
            raise ValueError('no headlines found; is this an RSS or Atom feed?')
    except Exception as ex:  # one bad feed must not stop the others
        feed.error = str(ex)[:200] or type(ex).__name__
        return 0
    feed.error = None
    cutoff = now - timedelta(days=KEEP_DAYS)
    known = {guid for guid, in db.session.query(NewsItem.guid).filter_by(feed_id=feed.id)}
    fresh = [item for item in items
             if item['guid'] not in known and item['published_at'] >= cutoff]
    feed.items.extend(NewsItem(**item) for item in fresh)
    return len(fresh)


def refresh_all():
    """Fetch every active feed and drop old headlines. Returns items added."""
    added = 0
    for feed in NewsFeed.query.filter_by(is_active=True).all():
        added += refresh_feed(feed)
        db.session.commit()
    NewsItem.query.filter(
        NewsItem.published_at < utcnow() - timedelta(days=KEEP_DAYS)).delete()
    db.session.commit()
    return added


def _refresh_forever(app, stop):
    while True:
        with app.app_context():
            try:
                refresh_all()
            except Exception:
                logger.exception('News refresh failed')
                db.session.rollback()
        if stop.wait(REFRESH_INTERVAL_S):
            return


def start(app):
    """Start the refresh thread. Call only in the background-jobs worker."""
    threading.Thread(target=_refresh_forever, args=(app, threading.Event()),
                     name='news-refresh', daemon=True).start()
    logger.info('This worker is refreshing the news')
