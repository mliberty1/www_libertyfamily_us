# Users, groups, and email

One list of people serves every sub-application.

## Concepts

- **Person** (`users`): name, optional nickname and email, an active flag,
  and an admin flag. Inactive people cannot sign in and receive no email.
- **Login link** (`login_tokens`): `/login?token=...` signs a person in
  with no password, and the session lasts a year. A person can hold
  several links; links imported from the cookbook and the bowl pool keep
  working. "Get a new link" on the profile page, or "Replace with a new
  link" on the admin page, revokes every old link at once. Links are
  stored as-is so they can be shown and emailed again.
- **Household** (`households`): people who live together. The gift
  exchange draw keeps household members apart.
- **Group** (`groups`): a set of people for one sub-application and,
  optionally, one year, such as "Bowl pool 2026". Each person is `in`,
  `out` (an explicit opt-out), or not answered. With self-service on,
  people switch themselves in or out from the landing page; otherwise
  only an admin can.
- **Email log** (`email_log`): one row per message with the result. The
  admin home page shows the latest.

## First admin

On edge, as the `family` user:

```bash
cd /var/family/app
set -a; . /var/family/env; set +a
export DATABASE_PATH=/var/family/data/family.db
/var/family/venv/bin/flask --app wsgi users add "Your Name" you@example.com --admin
```

This prints the login link. `flask --app wsgi users link EMAIL` prints it
again later.

## Importing from the old sites

Download a backup from each old site's admin page, copy both files to
edge, and run, with the environment set as above:

```bash
/var/family/venv/bin/flask --app wsgi users import-cookbook cookbook-backup.db
/var/family/venv/bin/flask --app wsgi users import-bowl bowl-backup.db --year 2026
```

- People are matched on email address. A bowl pool participant with no
  email is matched on an exact, unique name; otherwise a new person is
  created. Review the output and fix names or merge by hand in the admin
  pages if two rows turn out to be the same person.
- Existing tokens are kept, so links already sent keep working.
- Admin rights are never imported; grant them on the person's page.
- Inactive cookbook users are skipped. Bowl pool participants who are
  not active this year are imported but not added to the year's group.
- The commands create the "Cookbook" and "Bowl pool YEAR" groups and can
  be re-run safely; an existing in or out answer is never overwritten.

## Sending email

Admin, Email. Choose everyone, one group's members, or ticked people.
The subject and message accept `{{ display_name }}`, `{{ name }}`, and
`{{ login_url }}`, filled in per person. People without an email address
are reported and skipped.
