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
           'Scorecards, starting with Oh Hell, and the family game history.'),
    SubApp('exchange', 'Gift Exchanges', '/exchange/',
           'Who you have for gifts and stockings, and the limits.'),
)

APP_KEYS = tuple(a.key for a in APPS)
APP_BY_KEY = {a.key: a for a in APPS}
