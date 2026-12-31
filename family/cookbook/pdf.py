"""The complete cookbook as a printable PDF."""
import os
from datetime import date

from flask import render_template

from . import store

# WeasyPrint needs the pango libraries; see doc/deployment.md.
try:
    from weasyprint import CSS, HTML
except (ImportError, OSError) as ex:  # pragma: no cover - depends on the host
    HTML = CSS = None
    UNAVAILABLE_REASON = str(ex)

STATIC = os.path.join(os.path.dirname(__file__), 'static')


def cookbook_data():
    """{category: [{'recipe', 'ingredients', 'instructions'}, ...]} in book order."""
    grouped = store.recipes_by_category()
    return {
        category: [{'recipe': recipe,
                    'ingredients': store.ingredients_of(recipe['version_id']),
                    'instructions': store.instructions_of(recipe['version_id'])}
                   for recipe in grouped[category]]
        for category in store.RECIPE_CATEGORIES if category in grouped
    }


def _css(name):
    with open(os.path.join(STATIC, name), encoding='utf-8') as f:
        # pdf.css imports print.css for browsers; here both are passed in.
        return CSS(string=f.read().replace("@import url('print.css');", ''))


def generate():
    """Render every current recipe to PDF bytes. Raises RuntimeError if
    WeasyPrint cannot load."""
    if HTML is None:
        raise RuntimeError(f'PDF generation is not available: {UNAVAILABLE_REASON}')
    html = render_template('cookbook/pdf/cookbook.html',
                           cookbook_data=cookbook_data(),
                           iso_date=date.today().isoformat())
    return HTML(string=html).write_pdf(stylesheets=[_css('print.css'), _css('pdf.css')])
