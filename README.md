# www.libertyfamily.us

The Liberty family website: one Flask application with shared user
management and one blueprint per sub-application.

The cookbook, the bowl pool, the games, and the gift exchanges live
here. [The plan](doc/plans/consolidation.md) records how they moved.

This repo is public. Family names, email addresses, and exchange history
belong in the database, never in the repo.

## Development

```bash
python -m venv venv
venv/bin/pip install -r requirements-dev.txt
export FLASK_ENV=development
venv/bin/flask --app wsgi db upgrade
venv/bin/flask --app wsgi users add "Your Name" you@example.com --admin
venv/bin/flask --app wsgi run
venv/bin/python -m pytest
node tests/js/test_scaler.js
```

## Layout

| Path                | Purpose                                           |
|---------------------|---------------------------------------------------|
| `family/`           | The Flask package; `create_app()` is the factory  |
| `family/models.py`  | Database models, the source of truth for schema   |
| `family/auth.py`    | Login links, session check, profile               |
| `family/admin.py`   | Admin pages: people, groups, email, backup        |
| `family/mail.py`    | Mailgun sender with per-person templates          |
| `family/cli.py`     | `flask users ...` commands and importers          |
| `family/core.py`    | Landing page, `/healthz`, `/webhook/update`       |
| `family/cookbook/`  | The cookbook: recipes, search, history, PDF       |
| `family/bowl/`      | The bowl pool: picks, scoreboard, live scores     |
| `family/games/`     | Scorecards (Oh Hell) and the game history         |
| `family/exchange/`  | Gift exchanges: who has whom, limits, the draw    |
| `family/news/`      | News headlines from RSS and Atom feeds            |
| `tools/`            | `fetch_bowl_odds.py` builds a season's games file |
| `migrations/`       | Alembic schema migrations                         |
| `wsgi.py`           | gunicorn entry point (`wsgi:app`)                 |
| `deploy/`           | systemd unit and start script for edge            |
| `doc/`              | Users, each sub-app, deployment, the plan         |
| `tests/`            | pytest suite                                      |

After changing a model, generate a migration and review it:

```bash
venv/bin/flask --app wsgi db migrate -m "what changed"
```

## Deployment

Pushing to `main` runs the tests and then redeploys to edge. See
[doc/deployment.md](doc/deployment.md).
