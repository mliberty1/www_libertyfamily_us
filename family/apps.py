"""Registry of sub-applications. Groups refer to these keys."""
from dataclasses import dataclass


@dataclass(frozen=True)
class SubApp:
    key: str
    name: str
    url: str          # where it lives today; becomes a local path as each moves in
    blurb: str


APPS = (
    SubApp('cookbook', 'Family Cookbook', '/cookbook/',
           'Family recipes, with history and a printable book.'),
    SubApp('bowl', 'Bowl Pool', '/bowl/',
           'Pick the college bowl games against the spread.'),
    SubApp('games', 'Games', '/games/',
           'Scorecards and history'),
    SubApp('exchange', 'Gift Exchanges', '/exchange/',
           'Who you have for gifts and stockings, and the limits.'),
    SubApp('news', 'News', '/news/',
           'Headlines from reliable, straightforward sources.'),
)

def visible_apps(user):
    """The sub-applications to offer a person (None when signed out).
    Someone marked gift-exchange-only is shown nothing else."""
    if user is not None and user.exchange_only:
        return tuple(app for app in APPS if app.key == 'exchange')
    return APPS


APP_KEYS = tuple(a.key for a in APPS)
APP_BY_KEY = {a.key: a for a in APPS}
