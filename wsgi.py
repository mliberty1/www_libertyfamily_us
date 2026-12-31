"""WSGI entry point: ``gunicorn wsgi:app``."""
import os

from family import create_app
from family.bowl import service

app = create_app()

# Set by deploy/family-start.sh for the web server only, so that `flask`
# commands do not start background threads.
if os.environ.get('FAMILY_BACKGROUND_JOBS') == '1':
    service.start(app)

if __name__ == '__main__':
    app.run(debug=True)
