# Bowl pool

The college bowl pool at `/bowl`, moved here from the `bowl_pool` repo.
The scoreboard, picks page, scoring, live scores, and skins are the same.

## Who can do what

- Anyone can see the scoreboard and past results, signed in or not.
- Anyone signed in can make picks. A person joins the pool, and appears
  on the scoreboard, once they have picked every game that is open.
- Pool admin pages (`/bowl/admin`) need site admin rights.

## Seasons

Every game, pick, and round belongs to a season, named for the year it
starts in: the 2026 season ends in January 2027. The pool shows one
season at a time. The people playing a season are the `in` members of
that season's group, "Bowl pool 2026", which the pool keeps up to date as
picks are made. Email the group from the main site's admin pages.

To start a new season:

1. Run `python tools/fetch_bowl_odds.py --season YEAR` to write
   `family/bowl/data/bowls_YEAR.json`, review it, and push.
2. On `/bowl/admin`, change the season. The pool is then empty and the
   previous season appears under History.
3. On Manage Bowl Games, press the update button to load the games file.
   It is safe to press again later to refresh spreads: games in a locked
   round or already started are left alone.
4. On Manage Round Status, sync the rounds and lock the later ones.

The 2025 season predates stored seasons. Its page is the hand-written
`history_2025.html`.

## Live scores

One background service follows ESPN's live feed and also polls every
five minutes in case the feed stops. It runs inside one of the web
server's worker processes: each worker tries to take a lock on
`/var/family/data/family.db.scores.lock` when it starts, and the winner
runs the service. If that worker dies, its replacement takes over.
Scores and the in-game details (clock, down, possession) are written to
the database, so every worker serves the same scoreboard.

The start script sets `FAMILY_BACKGROUND_JOBS=1` for the web server.
`flask` commands do not set it and never start the service.

Admins can still enter or correct a score by hand, and "Update scores
now" on the scores page polls immediately.

## Skins

See [bowl skins](bowl_skins.md).

## What changed in the move

- Seasons, as above. Changing season replaces hand-built history pages.
- Participants are group members, so the pool no longer has its own
  people, email, or backup pages; the admin page links to the main
  site's.
- A pick is now refused when its game has started or its round is
  locked. The old site checked this only when drawing the page.
- The web server runs two workers. The old site was limited to one
  because the score service kept live details in memory.
- People sign in, manage their link, and sign out on the main site.

## Moving the pool from the old site

The old site stays in charge until its address is redirected, so picks
and scores keep changing there. The import can be repeated to pick up
the latest.

1. On `https://bowl.libertyfamily.us/admin/backup`, download a backup
   and copy it to edge.
2. As the `family` user, with the environment set as in
   [users](users.md#first-admin):

   ```bash
   /var/family/venv/bin/flask --app wsgi bowl import bowl-backup.db --season 2026
   ```

   This adds anyone new (as `users import-bowl` does), then copies the
   games, scores, picks, round locks, and skin settings, and sets the
   current season if none is set. A SQLite `.sql` dump works too.

   On later runs add `--replace`. It discards this site's games and picks
   for that season first, including any picks made here.
3. Check `https://www.libertyfamily.us/bowl/`: the scoreboard totals
   should match the old site.
4. Later, redirect the old host. In `/etc/caddy/Caddyfile` replace the
   `bowl.libertyfamily.us` block with:

   ```
   bowl.libertyfamily.us {
       redir https://www.libertyfamily.us/bowl{uri}
   }
   ```

   then `sudo systemctl reload caddy`, run the import one last time with
   `--replace` just before, and stop the old service. Old bookmarks and
   emailed login links keep working. Until then, tell people to keep
   using the old address: picks made on this site are lost by the next
   `--replace`.
