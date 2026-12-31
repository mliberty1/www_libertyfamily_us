# Cookbook

The family cookbook at `/cookbook`, moved here from the `family_cookbook`
repo. The pages, styles, recipe scaler, search, version history, and PDF
export are the same.

## Who can do what

- Anyone can browse, search, and download the PDF, signed in or not.
- Adding or editing a recipe needs membership of a group whose application
  is Cookbook (the import creates one named "Cookbook"), or admin rights.
- Every edit stores a new version; nothing is overwritten or deleted.

## Data

The recipe tables keep the original site's schema and ids. They are
created by a hand-written migration because they use SQLite FTS5 tables,
triggers, and views. Recipe rows refer to this site's `users` table.

## What changed in the move

- Saving a recipe is now one transaction, so a failure cannot leave half
  a version behind.
- A rejected form (duplicate or missing name) shows what was typed again.
- Typo-tolerant search now works. In the old site the fuzzy fallback never
  returned anything.
- Search text that is not valid full-text syntax, such as a lone quote, no
  longer causes a server error.
- People sign in, manage their link, and sign out on the main site.

## Moving the recipes from the old site

Do the import and the redirect together: anything edited on the old site
after its backup is taken is not carried over.

1. On `https://cookbook.libertyfamily.us/admin`, download a backup and copy
   it to edge.
2. As the `family` user, with the environment set as in
   [users](users.md#first-admin):

   ```bash
   /var/family/venv/bin/flask --app wsgi users import-cookbook cookbook-backup.db
   /var/family/venv/bin/flask --app wsgi cookbook import cookbook-backup.db
   ```

   The first command is safe to repeat and picks up anyone added since the
   last run. The second copies every recipe and version. A person who is
   inactive in the old cookbook is added here as inactive, so the history
   still shows their name.

   To try the import ahead of time and repeat it at cutover, add
   `--replace` on later runs. It discards the recipes here first, including
   any edits made on this site.
3. Check `https://www.libertyfamily.us/cookbook/`: recipe counts per
   category, one recipe's history, a search, and the PDF download.
4. Redirect the old host. In `/etc/caddy/Caddyfile` replace the
   `cookbook.libertyfamily.us` block with:

   ```
   cookbook.libertyfamily.us {
       redir https://www.libertyfamily.us/cookbook{uri}
   }
   ```

   then `sudo systemctl reload caddy`. Old recipe links, bookmarks, and
   emailed login links keep working. Add `permanent` to the `redir` line
   once you are satisfied.
5. Stop the old service: `sudo systemctl disable --now cookbook`. Keep
   `/var/cookbook` until you are sure nothing is missing, then archive the
   `family_cookbook` repo. Its deploy workflow fails once the redirect is
   in place, which is expected.
