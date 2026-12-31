"""WSGI entry point: ``gunicorn wsgi:app``."""
from family import create_app

app = create_app()

if __name__ == '__main__':
    app.run(debug=True)
