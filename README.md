# www.libertyfamily.us

The Liberty family website: one Flask application with shared user
management and one blueprint per sub-application.

The cookbook lives here. The bowl pool, game scores, and gift exchanges
follow in stages; see [the plan](doc/plans/consolidation.md).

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
| `migrations/`       | Alembic schema migrations                         |
| `wsgi.py`           | gunicorn entry point (`wsgi:app`)                 |
| `deploy/`           | systemd unit and start script for edge            |
| `doc/`              | Users, cookbook, deployment, consolidation plan   |
| `tests/`            | pytest suite                                      |

After changing a model, generate a migration and review it:

```bash
venv/bin/flask --app wsgi db migrate -m "what changed"
```

## Deployment

Pushing to `main` runs the tests and then redeploys to edge. See
[doc/deployment.md](doc/deployment.md).
