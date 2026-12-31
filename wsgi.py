"""WSGI entry point: ``gunicorn wsgi:app``."""
import os

from family import create_app
from family.bowl import service
from family.news import fetch as news_fetch

app = create_app()

# Set by deploy/family-start.sh for the web server only, so that `flask`
# commands do not start background threads.
if os.environ.get('FAMILY_BACKGROUND_JOBS') == '1':
    # Only the worker that wins the score service's lock runs the jobs.
    if service.start(app):
        news_fetch.start(app)

if __name__ == '__main__':
    app.run(debug=True)
