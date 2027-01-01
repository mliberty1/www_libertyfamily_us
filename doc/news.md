# News

`/news/` shows recent headlines from a short list of news organizations.
It is optional reading: a card on the front page and a menu entry, with
nothing sent by email.

The feature is on trial: only admins see the card and the menu entry,
and only admins can open the page. To open it to everyone, remove
`news` from `ADMIN_ONLY` in `family/apps.py` and the `admin_required`
line on the page in `family/news/__init__.py`.

Each headline links to the story on the publisher's own site. Only the
headline, a short plain-text summary, the link, and the time are stored.

## Sources

The starting list favors original reporting, a clear line between news
and opinion, and published corrections. Check a source's standing at
[AllSides](https://www.allsides.com/media-bias) or
[Ad Fontes](https://adfontesmedia.com/) before adding it.

| Source                    | Why                                          |
|---------------------------|----------------------------------------------|
| AP News                   | Wire service; most US papers run its stories |
| Reuters                   | Wire service; business and world news        |
| BBC News                  | World news from outside US politics          |
| NPR                       | US public radio                              |
| PBS NewsHour              | US public television                         |
| Christian Science Monitor | Calm, explanatory reporting                  |
| The Hill                  | Congress and Washington; news section only   |
| NewsNation                | US cable news aiming for the center          |
| Tangle                    | One topic a day with views from left and right |
| FactCheck.org             | Checks claims by politicians of both parties |

AP and Reuters publish no feeds of their own, so theirs come from a
Google News search limited to their sites. Those headlines link through
Google News to the story. Reuters asks readers to register.

## Managing feeds

Admin, then "News feeds": add a feed by name and RSS or Atom address,
hide one, remove one, or refresh now. Adding reads the feed at once and
reports whether it worked. The list shows each feed's last error.

The name matters for aggregated feeds: a trailing " - NAME" is removed
from each headline.

## How it works

- `family/news/fetch.py` downloads each active feed every 30 minutes,
  in the same gunicorn worker that updates bowl scores (see
  [bowl](bowl.md)). `flask --app wsgi news refresh` does it by hand.
- Feed content is untrusted. Markup is stripped, links must be http(s),
  and a download is capped at 5 MB.
- Headlines older than 14 days are deleted.
- The combined list shows the newest 12 per source so that a busy feed
  does not bury the others; a source's own page shows its newest 60.
- Tables: `news_feeds`, `news_items`.
