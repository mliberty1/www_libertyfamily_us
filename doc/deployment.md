# Deployment

The site runs on `edge` behind Caddy, using the same restart-is-deploy
pattern as `bowl_pool` and `family_cookbook`.

```
push to main
  -> GitHub Actions: run tests
  -> POST https://www.libertyfamily.us/webhook/update  (Bearer DEPLOY_TOKEN)
  -> app sends SIGTERM to its gunicorn master
  -> systemd (Restart=always) runs deploy/family-start.sh
       git reset --hard origin/main, then re-exec the updated script
       pip install -r requirements.txt   (only when it changed)
       flask db upgrade                  (apply schema migrations)
       exec gunicorn wsgi:app on 127.0.0.1:8882
  -> Actions polls /healthz until git_sha matches the pushed commit
```

The start script fails open: if GitHub or PyPI is unreachable it logs a
warning to `/var/family/log/deploy.log` and starts the code already on disk.
If a push breaks the app so badly that the webhook cannot answer, push a fix
and run `sudo systemctl restart family` once.

## Host layout

| Path                             | Purpose                                 |
|----------------------------------|-----------------------------------------|
| `/var/family/app/`               | `git clone` of this repo                |
| `/var/family/venv/`              | Python venv                             |
| `/var/family/data/`              | Database and the score service lock     |
| `/var/family/log/`               | `deploy.log`                            |
| `/var/family/env`                | Environment file, `root:family` 0640    |
| `/var/family/.requirements-hash` | Stamp so pip runs only on a change      |

## Environment file

| Variable          | Purpose                                               |
|-------------------|-------------------------------------------------------|
| `SECRET_KEY`      | Session signing key, unique to this site. Required.   |
| `DEPLOY_TOKEN`    | Must equal the repo's `DEPLOY_TOKEN` Actions secret.  |
| `MAILGUN_API_KEY` | Mailgun sending key. Needed to send email.            |
| `MAILGUN_DOMAIN`  | For example `mg.libertyfamily.us`.                    |
| `EMAIL_FROM`      | For example `Liberty Family <postmaster@mg...>`.      |
| `REPLY_TO`        | Optional address that receives replies.               |
| `DATABASE_PATH`   | Optional; defaults to `/var/family/data/family.db`.   |

Do not set `FLASK_ENV=development` on edge; it enables a fallback
`SECRET_KEY`.

## Native libraries

The cookbook's PDF export uses WeasyPrint, which needs pango and harfbuzz:

```bash
sudo apt install -y libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0
```

Without them the site still runs; only the PDF download reports an error.

## First-time setup on edge

The `family` user and `/var/family/env` already exist.

```bash
sudo -iu family
mkdir -p /var/family/data /var/family/log
chmod 0750 /var/family /var/family/data /var/family/log
git clone https://github.com/mliberty1/www_libertyfamily_us /var/family/app
python3 -m venv /var/family/venv
exit

sudo cp /var/family/app/deploy/family.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now family
curl -s http://127.0.0.1:8882/healthz
```

Add the site to `/etc/caddy/Caddyfile` and reload Caddy:

```
www.libertyfamily.us {
    reverse_proxy 127.0.0.1:8882
    encode gzip
}
```

```bash
sudo systemctl reload caddy
curl -s https://www.libertyfamily.us/healthz
```

The first start installs the requirements into the empty venv. Until this
setup is done, the deploy job of each push fails at the webhook step; re-run
it from the Actions page afterwards.

## Site icon and home-screen install

`family/static/favicon.svg` is the site icon: a bell with a heart. The
`app-icon-*.png` files are the same art on a square background, made
with `rsvg-convert -w SIZE`; phones round the corners themselves.
`family/templates/_icons.html` links the icon and `/manifest.json`,
which lets a phone add the site to its home screen as a full-screen
app. The cookbook and the bowl pool keep their own icons.

For a signed-in person the manifest's start address is their own login
link, so the installed app opens signed in; an iPhone keeps a separate
login for home-screen apps and would otherwise ask for the code. The
icon is then as private as the link, and stops working if the link is
reissued: remove it and add it again.
