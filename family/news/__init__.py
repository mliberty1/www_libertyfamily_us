"""News: headlines from a short list of reputable feeds. See doc/news.md."""
import click
from flask import Blueprint, flash, redirect, render_template, request, url_for

from ..auth import admin_required
from ..models import db, utcnow
from ..validate import clean_text
from . import fetch
from .models import NewsFeed, NewsItem

bp = Blueprint('news', __name__, url_prefix='/news', template_folder='templates')

PER_FEED = 12        # in the combined list, so a busy feed does not bury the rest
PER_PAGE = 60


@bp.app_template_filter('ago')
def ago(when):
    minutes = max(0, int((utcnow() - when).total_seconds() // 60))
    if minutes < 60:
        return f'{minutes} min ago'
    if minutes < 48 * 60:
        return f'{minutes // 60} h ago'
    return f'{minutes // (24 * 60)} days ago'


@bp.route('/')
@admin_required        # on trial; see ADMIN_ONLY in family/apps.py
def index():
    feeds = NewsFeed.query.filter_by(is_active=True).order_by(NewsFeed.name).all()
    chosen = next((f for f in feeds if f.id == request.args.get('source', type=int)), None)
    newest = NewsItem.published_at.desc()
    if chosen:
        items = NewsItem.query.filter_by(feed_id=chosen.id).order_by(newest).limit(PER_PAGE).all()
    else:
        items = []
        for feed in feeds:
            items += NewsItem.query.filter_by(feed_id=feed.id).order_by(newest).limit(PER_FEED)
        items.sort(key=lambda item: item.published_at, reverse=True)
    return render_template('news/index.html', feeds=feeds, chosen=chosen, items=items)


@bp.route('/admin', methods=['GET', 'POST'])
@admin_required
def admin():
    if request.method == 'POST':
        action = request.form.get('action')
        if action == 'add':
            try:
                name = clean_text(request.form.get('name'), 60)
                url = (request.form.get('url') or '').strip()
                if not name:
                    raise ValueError('a name is required')
                if not url.startswith(('https://', 'http://')) or len(url) > 500:
                    raise ValueError('the address must start with https://')
                if NewsFeed.query.filter_by(url=url).first():
                    raise ValueError('that feed is already listed')
            except ValueError as ex:
                flash(f'Not added: {ex}.', 'error')
            else:
                feed = NewsFeed(name=name, url=url)
                db.session.add(feed)
                db.session.flush()
                added = fetch.refresh_feed(feed)
                db.session.commit()
                if feed.error:
                    flash(f'Added {name}, but it could not be read: {feed.error}', 'error')
                else:
                    flash(f'Added {name} with {added} headlines.', 'success')
        elif action == 'refresh':
            flash(f'Refreshed: {fetch.refresh_all()} new headlines.', 'success')
        else:
            feed = db.get_or_404(NewsFeed, request.form.get('feed_id', type=int))
            if action == 'toggle':
                feed.is_active = not feed.is_active
            elif action == 'delete':
                db.session.delete(feed)
                flash(f'Removed {feed.name}.', 'success')
            db.session.commit()
        return redirect(url_for('news.admin'))
    return render_template('news/admin.html',
                           feeds=NewsFeed.query.order_by(NewsFeed.name).all())


news_cli = click.Group('news', help='News feeds.')


@news_cli.command('refresh')
def refresh_command():
    """Fetch every active feed now."""
    click.echo(f'{fetch.refresh_all()} new headlines')
    for feed in NewsFeed.query.filter(NewsFeed.error.isnot(None)).all():
        click.echo(f'  {feed.name}: {feed.error}')
