# Consolidation plan

Move the cookbook, bowl pool, Oh Hell scorecard, and the gift exchanges
into this one site with shared user management. Each stage deploys on its
own, and the old sites keep running until their redirect flips.

| Stage | Scope                                             | Status  |
|-------|---------------------------------------------------|---------|
| 0     | Baseline site and push-to-deploy                  | Done    |
| 1     | Users, login, groups, email, admin                | Done    |
| 2     | Cookbook moves to `/cookbook`                     | Done    |
| 3     | Bowl pool moves to `/bowl`, gains seasons         | Done    |
| 4     | Game scores at `/games` (Oh Hell, Hearts, others) | Partly  |
| 5     | Gift exchanges at `/exchange`                     | Done    |
| 6     | Retire the old sites and repos                    | Planned |

## Decisions

- **One Flask app, one blueprint per sub-application**, served by path
  under `www.libertyfamily.us`. The old subdomains redirect.
- **One SQLite database** at `/var/family/data/family.db`.
- **Flask-SQLAlchemy for data access, Alembic (Flask-Migrate) for schema.**
  The models are the single source of truth; the start script runs
  `flask db upgrade` on every deploy. The bowl pool already uses
  SQLAlchemy models. The cookbook's raw SQL, FTS5 tables, and triggers
  move into hand-written migrations and run on the same connection.
- **Login stays a personal link** (`/login?token=...`), as today. Tokens
  are stored as-is, not hashed, because the admin pages and bulk emails
  must be able to show each person their link.
- **This repo is public.** Names, emails, and exchange history enter
  through imports and admin pages, never through commits.

## Stage 1: users, login, groups, email, admin

Data model:

- `users`: name, nickname, email (unique, optional), admin flag, active
  flag, `household_id`. A household links spouses; the exchange draw
  uses it in stage 5.
- `login_tokens`: several per user, each with a source (`hub`,
  `cookbook`, `bowl`) and an optional revoked time. Importing keeps each
  person's existing cookbook and bowl links working. "Get a new link"
  revokes the old tokens and issues one new one.
- `groups`: a named set of people tied to a sub-application and
  optionally a year, such as "Cookbook" or "Bowl pool 2026". A group may
  allow self-service, so members can opt in or out themselves.
- `memberships`: one row per person per group, status `in` or `out`.
  `out` records an explicit opt-out, which is different from never
  having been asked.
- `email_log`: one row per message sent, with the Mailgun result.

Pages:

- `/login`, `/logout`: token link or pasted token. After a link login the
  site redirects to a clean URL so the token leaves the address bar.
- `/`: signed out, a short welcome; signed in, the person's applications
  and their group memberships with opt in/out where allowed.
- `/profile`: nickname, email, get a new login link.
- `/admin/users`: list, add, edit, deactivate, make admin, show or reissue
  a login link, set household.
- `/admin/groups`: create and edit groups, tick members in or out.
- `/admin/email`: write a message with `{{ display_name }}` and
  `{{ login_url }}`, send it to a group, to everyone active, or to chosen
  people.
- `/admin/backup`: download a consistent snapshot of the database.

Command line (run on edge as `family`):

- `flask users add NAME EMAIL [--admin]`: creates the first admin and
  prints the login link.
- `flask users import-cookbook DB` and `flask users import-bowl DB`: read
  a downloaded backup of the old site, merge people by email, keep their
  tokens, and report anyone who could not be matched.

Cross-cutting:

- CSRF protection on every form; the deploy webhook is exempt.
- Sessions last a year and are re-checked on each request, so
  deactivating a person or revoking a token takes effect at once.
- New environment variables: `MAILGUN_API_KEY`, `MAILGUN_DOMAIN`,
  `EMAIL_FROM`, `REPLY_TO`; see [deployment](../deployment.md).

How to use it is in [users](../users.md).

## Stage 2: cookbook

Port `family_cookbook` as the `cookbook` blueprint: recipes, versions,
search, PDF export. Recipe rows keep their ids; their user references are
remapped to the merged users. Editing requires membership of the Cookbook
group. `cookbook.libertyfamily.us/*` then redirects to
`www.libertyfamily.us/cookbook/*`, including old login links.

The cutover steps are in [cookbook](../cookbook.md).

## Stage 3: bowl pool

Port `bowl_pool` as the `bowl` blueprint and add a season to bowls,
picks, and rounds, so past years are stored results and not hand-written
pages. Participation becomes membership of that year's group. The score
updater stays in the web process, but only the one worker holding a file
lock runs it, and live details go to the database; that lifts the
one-worker limit without a second systemd unit.

The code is deployed and the 2026 season can be imported and re-imported.
The redirect of `bowl.libertyfamily.us/*` waits until Matt chooses to cut
over; the steps are in [bowl](../bowl.md).

## Stage 4: game scores

A generic results log: game, date, event (such as "Christmas 2026"),
players, scores, and optional per-round detail. Oh Hell is served from
this site with a player picker fed by the family list and submits its
final scores when the game ends; it still works signed out. Hearts and
other games get a simple entry form. The GitHub Pages copy becomes a
stub that forwards here.

Done: the games page, the Oh Hell scorecard, and the signed-in-only
history; see [games](../games.md). Not done: Hearts and other games, and
the forwarding stub in the `oh_hell` repo.

## Stage 5: gift exchanges

An exchange has a year, a kind (gifts or stockings), spending rules, and
a participant group. Each person sees only their own assignment on the
landing page, with a link to the full list. This site is the
authoritative record of who has whom.

- **Liberty side** (gifts and stockings): drawn one year at a time, from
  that year's participants. Hard rules: only participants; never
  yourself or your household; never the person you had last year in
  either exchange; never the same person for both gift and stocking.
  Soft rules: older pairings are less likely the more recent they are;
  a couple should not cover both members of another couple across all
  of its assignments that year. The draw samples complete valid
  assignments by weight, so the result does not depend on the order of
  givers.
- **Engle side** (gifts): the existing fixed four-year rotation,
  entered as stored assignments.
- History from 2014 on is imported so the recency rules have data.

Done; see [exchange](../exchange.md). History and the fixed rotation are
pasted in by an admin on the site, since names do not belong in the repo.
The draw is a weighted random walk over complete valid assignments.

## Stage 6: retire the old sites

Caddy redirects for both subdomains, a redirect from the apex domain to
`www`, a nightly backup timer for `family.db`, and archiving the three
old repos.
