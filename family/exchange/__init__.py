"""Gift exchanges: who has whom, with the spending limits.

Each person sees their own assignments, and can open the full list for the
circles they take part in. Admins set up a year, draw names, and publish.
See doc/exchange.md.
"""
import json
import random
import re
from datetime import date

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from ..auth import admin_required, login_required
from .. import mail
from ..models import STATUS_IN, STATUS_INVITED, STATUS_OUT, Membership, User, db, short_names
from ..validate import clean_text
from .draw import Draw, DrawError
from .models import DRAFT, PUBLISHED, SETUP, Assignment, Circle, Exchange, ExchangeYear

bp = Blueprint('exchange', __name__, url_prefix='/exchange', template_folder='templates')


def this_year():
    return date.today().year


# --- What a person sees ---------------------------------------------------------

def my_assignments(user, year=None):
    """The user's published assignments for a year, as Assignment rows."""
    return (Assignment.query.join(ExchangeYear).join(Exchange)
            .filter(Assignment.giver_id == user.id, ExchangeYear.year == (year or this_year()),
                    ExchangeYear.status == PUBLISHED)
            .order_by(Exchange.circle_id, Exchange.id).all())


def my_circles(user):
    """Circles the user may look at: all for an admin, else those they have
    given or received in, or are invited to and have not declined."""
    circles = Circle.query.order_by(Circle.name).all()
    if user.is_admin:
        return circles
    involved = {row[0] for row in db.session.query(Exchange.circle_id).join(ExchangeYear)
                .join(Assignment).filter(db.or_(Assignment.giver_id == user.id,
                                                Assignment.receiver_id == user.id))}
    involved |= {row[0] for row in db.session.query(Exchange.circle_id).join(ExchangeYear)
                 .join(Membership, Membership.group_id == ExchangeYear.group_id)
                 .filter(Membership.user_id == user.id, Membership.status != STATUS_OUT)}
    return [circle for circle in circles if circle.id in involved]


def my_signups(user):
    """Exchanges still open for the user to answer, as [(ExchangeYear, status)]."""
    rows = (db.session.query(ExchangeYear, Membership.status).join(Exchange)
            .join(Membership, Membership.group_id == ExchangeYear.group_id)
            .filter(Membership.user_id == user.id, ExchangeYear.status != PUBLISHED)
            .order_by(ExchangeYear.year, Exchange.circle_id, Exchange.id).all())
    return [(entry, status) for entry, status in rows if entry.group.self_service]


def home_summary(user):
    """For the site's front page: this year's assignments and any open sign-ups."""
    group_ids = {row[0] for row in db.session.query(ExchangeYear.group_id)
                 .filter(ExchangeYear.group_id.isnot(None))}
    return {'year': this_year(), 'assignments': my_assignments(user),
            'signups': my_signups(user), 'group_ids': group_ids}


@bp.route('/')
@login_required
def index():
    year = this_year()
    circles = my_circles(g.user)
    waiting = [entry for circle in circles for exchange in circle.exchanges
               for entry in [exchange.year(year)]
               if entry is None or not entry.is_published]
    return render_template('exchange/index.html', year=year, circles=circles,
                           assignments=my_assignments(g.user, year),
                           signups=my_signups(g.user),
                           nothing_drawn=bool(circles) and len(waiting) == sum(
                               len(circle.exchanges) for circle in circles))


@bp.route('/<int:exchange_id>')
@login_required
def exchange_list(exchange_id):
    """Everyone's assignments, year by year, like the old spreadsheet."""
    exchange = db.get_or_404(Exchange, exchange_id)
    if exchange.circle not in my_circles(g.user):
        abort(403)
    years = [entry for entry in exchange.years if entry.is_published]
    people = {a.giver for entry in years for a in entry.assignments}
    people |= {a.receiver for entry in years for a in entry.assignments}
    names = short_names(people)
    current = next((entry for entry in years if entry.year == this_year()), None)
    # Givers of the newest year first, then people who only gave in the past.
    newest = years[-1].pairs() if years else {}
    givers = sorted({a.giver for entry in years for a in entry.assignments},
                    key=lambda user: (user.id not in newest, names[user.id]))
    return render_template('exchange/list.html', exchange=exchange, years=years, givers=givers,
                           names=names, current=current,
                           pairs={entry.id: entry.pairs() for entry in years})


# --- Admin: set up, draw, publish ---------------------------------------------------

def _whole_number(field, required=False):
    text = (request.form.get(field) or '').strip().lstrip('$')
    if not text:
        if required:
            raise ValueError(f'{field.replace("_", " ")} is required')
        return None
    if not text.isdigit() or not 0 < int(text) < 100000:
        raise ValueError(f'{field.replace("_", " ")} must be a whole number')
    return int(text)


def _apply_limits(target):
    """Copy the posted limits onto an Exchange or ExchangeYear."""
    target.dollar_limit = _whole_number('dollar_limit')
    target.item_limit = _whole_number('item_limit')
    target.note = clean_text(request.form.get('note'), 200) or None


@bp.route('/admin', methods=['GET', 'POST'])
@admin_required
def admin_index():
    if request.method == 'POST':
        try:
            name = clean_text(request.form.get('name'), 60)
            if not name:
                raise ValueError('a name is required')
            circle_id = request.form.get('circle_id', type=int)
            if circle_id:
                circle = db.get_or_404(Circle, circle_id)
                if any(e.name.lower() == name.lower() for e in circle.exchanges):
                    raise ValueError(f'{circle.name} already has {name}')
                exchange = Exchange(circle=circle, name=name)
                _apply_limits(exchange)
                db.session.add(exchange)
            else:
                if Circle.query.filter(db.func.lower(Circle.name) == name.lower()).first():
                    raise ValueError(f'{name} already exists')
                db.session.add(Circle(name=name))
            db.session.commit()
            flash(f'Added {name}.', 'success')
        except ValueError as ex:
            db.session.rollback()
            flash(f'Not saved: {ex}.', 'error')
        return redirect(url_for('exchange.admin_index'))
    return render_template('exchange/admin_index.html', year=this_year(),
                           circles=Circle.query.order_by(Circle.name).all())


@bp.route('/admin/exchanges/<int:exchange_id>', methods=['POST'])
@admin_required
def admin_exchange(exchange_id):
    """Change the usual limits. Years already set up keep their own."""
    exchange = db.get_or_404(Exchange, exchange_id)
    try:
        _apply_limits(exchange)
        db.session.commit()
        flash(f'Saved the usual limits for {exchange.title}.', 'success')
    except ValueError as ex:
        db.session.rollback()
        flash(f'Not saved: {ex}.', 'error')
    return redirect(url_for('exchange.admin_index'))


def _circle_year(circle, year):
    """[ExchangeYear] of a circle for one year, in exchange order."""
    return [entry for exchange in circle.exchanges for entry in [exchange.year(year)] if entry]


@bp.route('/admin/circles/<int:circle_id>/setup', methods=['POST'])
@admin_required
def admin_setup(circle_id):
    """Start a year: copy the usual limits and last time's givers."""
    circle = db.get_or_404(Circle, circle_id)
    year = request.form.get('year', type=int)
    if not year or not 2000 <= year <= 2200:
        flash('Not set up: enter a year.', 'error')
        return redirect(url_for('exchange.admin_index'))
    for exchange in circle.exchanges:
        entry = exchange.year(year)
        if entry is None:
            entry = ExchangeYear(exchange=exchange, year=year, dollar_limit=exchange.dollar_limit,
                                 item_limit=exchange.item_limit, note=exchange.note)
            db.session.add(entry)
        # A year that already has names (a fixed rotation, or history) is
        # complete as it stands: its givers are its participants.
        if entry.group is None and not entry.assignments:
            group = entry.ensure_group()
            db.session.flush()
            earlier = [e for e in exchange.years if e.year < year and e.assignments]
            if earlier and not group.memberships:
                # Last time's givers are invited; each answers for themselves.
                for user in earlier[-1].participants():
                    if user.is_active:
                        group.set_status(user, STATUS_INVITED)
    db.session.commit()
    return redirect(url_for('exchange.admin_year', circle_id=circle.id, year=year))


@bp.route('/admin/circles/<int:circle_id>/<int:year>')
@admin_required
def admin_year(circle_id, year):
    circle = db.get_or_404(Circle, circle_id)
    entries = _circle_year(circle, year)
    if not entries:
        abort(404)
    everyone = User.query.order_by(User.name).all()
    names = short_names(everyone)
    check = None
    if any(entry.assignments for entry in entries):
        draw, assignment = _draw_for(circle, year, entries, only_unpublished=False)
        check = {'covered': draw.couples_covered(assignment), 'homes': _home_names(entries)}
    waiting = sorted({names[user.id] for entry in entries if not entry.is_published
                      for user in entry.answers()[STATUS_INVITED]})
    no_home = sorted({names[user.id] for entry in entries for user in entry.participants()
                      if user.household_id is None})
    return render_template('exchange/admin_year.html', circle=circle, year=year, entries=entries,
                           everyone=everyone, names=names, check=check, no_home=no_home,
                           waiting=waiting, emails=EMAILS,
                           SETUP=SETUP, DRAFT=DRAFT, PUBLISHED=PUBLISHED)


def _home_names(entries):
    return {user.household_id: user.household.name for entry in entries
            for user in entry.participants() if user.household}


def _history(circle, year):
    """Earlier assignments of the circle as (exchange_id, giver, receiver, age),
    with age counted in years that were actually drawn."""
    history, age = [], 0
    for past in (y for y in circle.years() if y < year):       # newest first
        entries = [entry for entry in _circle_year(circle, past)
                   if entry.is_published and entry.assignments]
        for entry in entries:
            history += [(entry.exchange_id, a.giver_id, a.receiver_id, age)
                        for a in entry.assignments]
        age += bool(entries)
    return history


def _draw_for(circle, year, entries, only_unpublished=True, rng=None):
    """(Draw, current assignment) for the circle's year. Published exchanges
    are left out of the draw when only_unpublished."""
    drawn = [entry for entry in entries if not (only_unpublished and entry.is_published)]
    participants = {entry.exchange_id: [user.id for user in entry.participants()]
                    for entry in drawn}
    household = {user.id: user.household_id for entry in entries for user in entry.participants()
                 if user.household_id is not None}
    history = _history(circle, year)
    # An exchange already published this year still rules out its pairs.
    history += [(entry.exchange_id, a.giver_id, a.receiver_id, 0)
                for entry in entries if entry not in drawn for a in entry.assignments]
    draw = Draw(participants, household, history, rng)
    return draw, {entry.exchange_id: entry.pairs() for entry in entries}


@bp.route('/admin/circles/<int:circle_id>/<int:year>/draw', methods=['POST'])
@admin_required
def admin_draw(circle_id, year):
    """Draw every exchange of the circle that is not yet published, together."""
    circle = db.get_or_404(Circle, circle_id)
    entries = [entry for entry in _circle_year(circle, year) if not entry.is_published]
    back = redirect(url_for('exchange.admin_year', circle_id=circle.id, year=year))
    if not entries:
        flash('Nothing to draw: every exchange is published. Take one back first.', 'error')
        return back
    try:
        for entry in entries:
            if len(entry.participants()) < 2:
                raise DrawError(f'{entry.title} needs at least two people')
        draw, _ = _draw_for(circle, year, _circle_year(circle, year), rng=random.Random())
        result = draw.run()
    except DrawError as ex:
        flash(f'Not drawn: {ex}.', 'error')
        return back
    for entry in entries:
        entry.set_pairs(result[entry.exchange_id])
        entry.status = DRAFT
    db.session.commit()
    flash('Names drawn. Nobody else can see them until you publish.', 'success')
    return back


@bp.route('/admin/years/<int:year_id>', methods=['POST'])
@admin_required
def admin_year_save(year_id):
    """Save limits, publish or take back, or set the assignments by hand."""
    entry = db.get_or_404(ExchangeYear, year_id)
    action = request.form.get('action')
    try:
        if action == 'limits':
            _apply_limits(entry)
        elif action == 'publish':
            if not entry.assignments:
                raise ValueError('there are no assignments yet')
            entry.status = PUBLISHED
            if entry.group:
                entry.group.self_service = False      # the list is now fixed
        elif action == 'unpublish':
            entry.status = DRAFT
        elif action == 'assign':
            pairs = {}
            for giver, receiver in zip(request.form.getlist('giver', type=int),
                                       request.form.getlist('receiver', type=int)):
                if giver and receiver:
                    if giver in pairs:
                        raise ValueError('someone is listed as a giver twice')
                    pairs[giver] = receiver
            if len(set(pairs.values())) != len(pairs):
                raise ValueError('two people have the same person')
            if any(giver == receiver for giver, receiver in pairs.items()):
                raise ValueError('someone has themselves')
            if User.query.filter(User.id.in_(set(pairs) | set(pairs.values()))).count() != len(
                    set(pairs) | set(pairs.values())):
                raise ValueError('unknown person')
            entry.set_pairs(pairs)
            if entry.status == SETUP and pairs:
                entry.status = DRAFT
        elif action == 'delete':
            if entry.is_published:
                raise ValueError('take it back first')
            circle_id, year = entry.exchange.circle_id, entry.year
            db.session.delete(entry)
            db.session.commit()
            flash('Removed.', 'success')
            if _circle_year(db.session.get(Circle, circle_id), year):
                return redirect(url_for('exchange.admin_year', circle_id=circle_id, year=year))
            return redirect(url_for('exchange.admin_index'))
        else:
            abort(400)
        db.session.commit()
        flash(f'Saved {entry.title}.', 'success')
    except ValueError as ex:
        db.session.rollback()
        flash(f'Not saved: {ex}.', 'error')
    return redirect(url_for('exchange.admin_year', circle_id=entry.exchange.circle_id,
                            year=entry.year))


# --- Admin: email the invitation and the results --------------------------------------------

EMAILS = {
    'invite': {
        'label': 'Invitation, to everyone invited',
        'subject': '{{ circle }} {{ year }} gift exchange: are you in?',
        'body': """Hello {{ display_name }},

It is time to sign up for the {{ year }} {{ circle }} exchange. Please say whether \
you are in or out for each of these:

{{ exchanges }}

Use your personal link, then choose In or Out at the top of the page:

{{ login_url }}

Keep the link to yourself; it signs you in without a password.

Matt""",
    },
    'remind': {
        'label': 'Reminder, to those who have not answered',
        'subject': 'Reminder: {{ circle }} {{ year }} gift exchange',
        'body': """Hello {{ display_name }},

We still need your answer for the {{ year }} {{ circle }} exchange:

{{ exchanges }}

Use your personal link, then choose In or Out at the top of the page:

{{ login_url }}

Matt""",
    },
    'results': {
        'label': 'Results, to everyone who has someone',
        'subject': '{{ circle }} {{ year }} gift exchange: who you have',
        'body': """Hello {{ display_name }},

The names for {{ year }} are drawn.

{{ assignments }}

You can see this any time on the family site with your personal link:

{{ login_url }}

Matt""",
    },
}


def _email_audience(kind, entries):
    """The active people an exchange email goes to, by name."""
    people = set()
    for entry in entries:
        answers = entry.answers()
        if kind == 'invite':
            people.update(answers[STATUS_INVITED] + answers[STATUS_IN])
        elif kind == 'remind':
            people.update(answers[STATUS_INVITED])
        elif kind == 'results' and entry.is_published:
            people.update(a.giver for a in entry.assignments if a.giver.is_active)
    return sorted(people, key=lambda user: user.name)


def _email_values(user, circle, year, entries):
    """What an exchange email can say to one person."""
    asked = [entry for entry in entries if entry.group and not entry.is_published
             and entry.group.status_of(user) is not None]
    names = short_names(a.receiver for a in my_assignments(user, year))
    has = [f'{a.exchange_year.exchange.name}: you have {names[a.receiver_id]}'
           + (f' ({a.exchange_year.limits_short()})' if a.exchange_year.limits_short() else '')
           for a in my_assignments(user, year) if a.exchange_year in entries]
    return {
        'circle': circle.name, 'year': year,
        'exchanges': '\n'.join(
            f'- {entry.exchange.name}'
            + (f' ({entry.limits_short()})' if entry.limits_short() else '') for entry in asked),
        'assignments': '\n'.join(has),
    }


@bp.route('/admin/circles/<int:circle_id>/<int:year>/email', methods=['GET', 'POST'])
@admin_required
def admin_email(circle_id, year):
    circle = db.get_or_404(Circle, circle_id)
    entries = _circle_year(circle, year)
    kind = request.values.get('kind')
    if not entries or kind not in EMAILS:
        abort(404)
    people = _email_audience(kind, entries)
    back = url_for('exchange.admin_year', circle_id=circle.id, year=year)
    if request.method == 'POST':
        subject = (request.form.get('subject') or '').strip()
        body = (request.form.get('body') or '').strip()
        try:
            if not subject or not body:
                raise ValueError('a subject and a message are required')
            if not people:
                raise ValueError('there is nobody to send to')
            sent, failures = mail.send_to_users(
                people, subject, body, lambda user: _email_values(user, circle, year, entries))
        except (ValueError, mail.MailError) as ex:
            db.session.rollback()
            flash(f'Nothing sent: {ex}.', 'error')
        else:
            if sent:
                flash(f'Sent {sent} email(s).', 'success')
            for person, reason in failures:
                flash(f'Not sent to {person.name}: {reason}', 'error')
            return redirect(back)
    preview = None
    if people:
        values = _email_values(people[0], circle, year, entries)
        try:
            preview = (people[0], mail.render(request.form.get('body') or EMAILS[kind]['body'],
                                              people[0], values))
        except mail.MailError:
            preview = None
    return render_template('exchange/admin_email.html', circle=circle, year=year, kind=kind,
                           email=EMAILS[kind], people=people, preview=preview, back=back,
                           form=request.form)


# --- Admin: paste earlier years from the spreadsheet -------------------------------------

_YEAR = re.compile(r'^(19|20)\d\d$')


def _enter_year(exchange, year, replace, pairs):
    """Store {giver_id: receiver_id} as a published year. Returns False, and
    changes nothing, when the year already has names and replace is off."""
    if len(set(pairs.values())) != len(pairs):
        raise ValueError(f'in {exchange.title} {year} two people have the same person')
    if any(giver == receiver for giver, receiver in pairs.items()):
        raise ValueError(f'in {exchange.title} {year} someone has themselves')
    entry = exchange.year(year)
    if entry is not None and entry.assignments and not replace:
        return False
    if entry is None:
        entry = ExchangeYear(exchange=exchange, year=year, note=exchange.note,
                             dollar_limit=exchange.dollar_limit, item_limit=exchange.item_limit)
        db.session.add(entry)
    entry.set_pairs(pairs)
    entry.status = PUBLISHED
    return True


def _limit(value):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not 0 < value < 100000:
        raise ValueError('a limit must be a whole number')
    return value


def import_file(data, replace=False):
    """Load circles, exchanges, limits, and years from a prepared file.

    {"people": {"<user id>": "<full name>"},
     "circles": [{"name", "exchanges": [{"name", "dollar_limit", "item_limit",
                  "note", "years": {"<year>": {"<giver id>": <receiver id>}}}]}]}

    People are given by their id on this site. "people" must name everyone
    used, and each name must match, so a file made for other data is refused.
    Circles and exchanges are found by name or created. Returns a summary.
    Raises ValueError; the caller rolls back.
    """
    try:
        people = {int(key): name for key, name in data['people'].items()}
        circles = data['circles']
        users = {user.id: user for user in User.query.filter(User.id.in_(people))}
        for user_id, name in people.items():
            if user_id not in users or users[user_id].name != name:
                found = users[user_id].name if user_id in users else 'nobody'
                raise ValueError(f'person {user_id} should be {name} but is {found} here')
        entered = skipped = 0
        for circle_data in circles:
            name = clean_text(circle_data['name'], 60)
            circle = Circle.query.filter(db.func.lower(Circle.name) == name.lower()).first()
            if circle is None:
                circle = Circle(name=name)
                db.session.add(circle)
            for exchange_data in circle_data['exchanges']:
                name = clean_text(exchange_data['name'], 60)
                exchange = next((e for e in circle.exchanges if e.name.lower() == name.lower()),
                                None)
                if exchange is None:
                    exchange = Exchange(circle=circle, name=name)
                    db.session.add(exchange)
                    replace_limits = True
                else:
                    replace_limits = replace
                if replace_limits:
                    exchange.dollar_limit = _limit(exchange_data.get('dollar_limit'))
                    exchange.item_limit = _limit(exchange_data.get('item_limit'))
                    exchange.note = clean_text(exchange_data.get('note'), 200) or None
                db.session.flush()
                for year, pairs in sorted(exchange_data['years'].items()):
                    year = int(year)
                    if not 1900 <= year <= 2200:
                        raise ValueError(f'{year} is not a year')
                    pairs = {int(giver): receiver for giver, receiver in pairs.items()}
                    unknown = (set(pairs) | set(pairs.values())) - set(people)
                    if unknown:
                        raise ValueError(f'{exchange.title} {year} uses people the file does '
                                         f'not name: {sorted(map(str, unknown))}')
                    if _enter_year(exchange, year, replace, pairs):
                        entered += 1
                    else:
                        skipped += 1
    except (KeyError, TypeError, AttributeError) as ex:
        raise ValueError(f'the file is not laid out as expected ({ex!r})') from ex
    return {'entered': entered, 'skipped': skipped}


@bp.route('/admin/import-file', methods=['POST'])
@admin_required
def admin_import_file():
    upload = request.files.get('file')
    try:
        if upload is None or not upload.filename:
            raise ValueError('choose a file')
        try:
            data = json.loads(upload.read(2_000_000).decode('utf-8'))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ValueError('the file is not JSON') from None
        summary = import_file(data, bool(request.form.get('replace')))
        db.session.commit()
        flash(f'Entered {summary["entered"]} years.' + (
            f' Left {summary["skipped"]} alone that already had names.'
            if summary['skipped'] else ''), 'success')
    except ValueError as ex:
        db.session.rollback()
        flash(f'Not entered: {ex}.', 'error')
    return redirect(url_for('exchange.admin_index'))


def parse_grid(text):
    """Read a block copied from the spreadsheet: a header row holding the
    years, then one row per giver with a recipient under each year.

    Returns {year: {giver name: receiver name}}. Raises ValueError.
    """
    rows = [[cell.strip() for cell in re.split(r'\t|,', line)] for line in text.splitlines()]
    header = next((i for i, row in enumerate(rows) if any(_YEAR.match(c) for c in row)), None)
    if header is None:
        raise ValueError('no row of years was found')
    columns = {i: int(cell) for i, cell in enumerate(rows[header]) if _YEAR.match(cell)}
    result = {year: {} for year in columns.values()}
    for row in rows[header + 1:]:
        giver = row[0] if row else ''
        cells = {i: row[i] for i in columns if i < len(row) and row[i]}
        if not giver or not cells:
            if result and any(result.values()):
                break                      # the notes under the table
            continue
        for i, receiver in cells.items():
            if giver in result[columns[i]]:
                raise ValueError(f'{giver} is listed twice')
            result[columns[i]][giver] = receiver
    result = {year: pairs for year, pairs in result.items() if pairs}
    if not result:
        raise ValueError('no givers were found under the years')
    return result


def _match_names(sheet_names, everyone):
    """{sheet name: User or None} by exact name or nickname, ignoring case."""
    index = {}
    for user in everyone:
        for name in {user.name, user.nickname}:
            if name:
                index.setdefault(name.lower(), set()).add(user)
    return {name: next(iter(index[name.lower()])) if len(index.get(name.lower(), ())) == 1 else None
            for name in sheet_names}


@bp.route('/admin/exchanges/<int:exchange_id>/import', methods=['GET', 'POST'])
@admin_required
def admin_import(exchange_id):
    exchange = db.get_or_404(Exchange, exchange_id)
    everyone = User.query.order_by(User.name).all()
    grid, matches, text = None, {}, request.form.get('grid', '')
    if request.method == 'POST':
        try:
            grid = parse_grid(text)
            sheet_names = sorted({n for pairs in grid.values() for pair in pairs.items()
                                  for n in pair})
            matches = _match_names(sheet_names, everyone)
            by_id = {user.id: user for user in everyone}
            unknown = []
            for index, name in enumerate(sheet_names):
                choice = request.form.get(f'person-{index}')
                if choice == 'new':
                    # Someone from earlier years who has no account: kept for the record.
                    matches[name] = User(name=clean_text(name, 100), is_active=False)
                    db.session.add(matches[name])
                elif choice and choice.isdigit() and int(choice) in by_id:
                    matches[name] = by_id[int(choice)]
                if matches[name] is None:
                    unknown.append(name)
            if unknown or not request.form.get('confirmed'):
                db.session.rollback()
                if request.form.get('confirmed'):
                    flash('Choose a person for each name that was not recognised.', 'error')
                return render_template('exchange/admin_import.html', exchange=exchange,
                                       everyone=everyone, grid=grid, text=text,
                                       sheet_names=sheet_names, matches=matches)
            if len({user for user in matches.values()}) != len(matches):
                raise ValueError('two names were given the same person')
            db.session.flush()
            replace, done, skipped = bool(request.form.get('replace')), [], []
            for year, pairs in sorted(grid.items()):
                entered = _enter_year(exchange, year, replace, {
                    matches[giver].id: matches[receiver].id for giver, receiver in pairs.items()})
                (done if entered else skipped).append(str(year))
            db.session.commit()
            flash(f'Entered {", ".join(done) or "no years"}.'
                  + (f' Left alone, already entered: {", ".join(skipped)}.' if skipped else ''),
                  'success')
            return redirect(url_for('exchange.exchange_list', exchange_id=exchange.id))
        except ValueError as ex:
            db.session.rollback()
            flash(f'Not entered: {ex}.', 'error')
    return render_template('exchange/admin_import.html', exchange=exchange, everyone=everyone,
                           grid=None, text=text, sheet_names=[], matches={})
