# www.libertyfamily.us

The Liberty family website: one Flask application with shared user
management and one blueprint per sub-application.

Planned sub-applications: cookbook, bowl pool, game scores, and gift
exchanges. They currently live in separate repos (`family_cookbook`,
`bowl_pool`, `oh_hell`) and move here in stages.

This repo is public. Family names, email addresses, and exchange history
belong in the database, never in the repo.

## Development

```bash
python -m venv venv
venv/bin/pip install -r requirements-dev.txt
FLASK_ENV=development venv/bin/python wsgi.py
venv/bin/python -m pytest
```

## Layout

| Path                | Purpose                                         |
|---------------------|-------------------------------------------------|
| `family/`           | The Flask package; `create_app()` is the factory |
| `family/core.py`    | Landing page, `/healthz`, `/webhook/update`     |
| `wsgi.py`           | gunicorn entry point (`wsgi:app`)               |
| `deploy/`           | systemd unit and start script for edge          |
| `doc/deployment.md` | How deployment works and first-time host setup  |
| `tests/`            | pytest suite                                    |

## Deployment

Pushing to `main` runs the tests and then redeploys to edge. See
[doc/deployment.md](doc/deployment.md).
