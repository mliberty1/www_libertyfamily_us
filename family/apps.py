"""Registry of sub-applications. Groups refer to these keys."""
from dataclasses import dataclass


@dataclass(frozen=True)
class SubApp:
    key: str
    name: str
    url: str          # where it lives today; becomes a local path as each moves in
    blurb: str


APPS = (
    SubApp('cookbook', 'Family Cookbook', 'https://cookbook.libertyfamily.us/',
           'Family recipes, with history and a printable book.'),
    SubApp('bowl', 'Bowl Pool', 'https://bowl.libertyfamily.us/',
           'Pick the college bowl games against the spread.'),
    SubApp('games', 'Game Scores', 'https://mliberty1.github.io/oh_hell/',
           'Oh Hell scorecard. A shared score history is coming.'),
    SubApp('exchange', 'Gift Exchanges', '',
           'Who has whom for gifts and stockings. Coming soon.'),
)

APP_KEYS = tuple(a.key for a in APPS)
APP_BY_KEY = {a.key: a for a in APPS}
