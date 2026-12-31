"""The family cookbook: browse, search, edit with history, and PDF export.

Anyone may read. Editing needs membership of a cookbook group.
"""
from datetime import date, datetime
from functools import wraps
from io import BytesIO

from flask import (Blueprint, abort, current_app, flash, g, jsonify, redirect,
                   render_template, request, send_file, url_for)

from ..auth import login_required
from ..models import db
from . import pdf, search as search_module, store

APP_KEY = 'cookbook'

bp = Blueprint('cookbook', __name__, url_prefix='/cookbook',
               template_folder='templates', static_folder='static')

bp.add_app_template_filter(store.format_duration, 'format_duration')


def can_edit():
    return bool(g.user and g.user.in_app(APP_KEY))


@bp.context_processor
def inject():
    return {'can_edit': can_edit(), 'current_year': lambda: datetime.now().year}


def editor_required(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if not can_edit():
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def _not_found():
    flash('Recipe not found', 'error')
    return redirect(url_for('cookbook.index'))


@bp.route('/')
def index():
    return render_template('cookbook/index.html', by_category=store.recipes_by_category())


@bp.route('/recipe/<slug>')
def recipe_detail(slug):
    version = request.args.get('v', type=int)
    recipe = store.recipe_version(slug, version) if version else store.current_recipe(slug)
    if not recipe:
        return _not_found()
    return render_template('cookbook/recipe.html', recipe=recipe,
                           ingredients=store.ingredients_of(recipe['version_id']),
                           instructions=store.instructions_of(recipe['version_id']))


@bp.route('/recipe/<slug>/history')
def recipe_history(slug):
    versions = store.query('''SELECT * FROM recipe_history
                              WHERE slug = ? ORDER BY version_number DESC''', [slug])
    if not versions:
        return _not_found()
    return render_template('cookbook/history.html', slug=slug, versions=versions,
                           recipe_name=versions[0]['name'])


def _search_args():
    return (request.args.get('q', ''), request.args.get('type', 'all'),
            request.args.get('category', ''))


@bp.route('/search')
def search():
    query, search_type, category = _search_args()
    return render_template('cookbook/search.html',
                           recipes=search_module.perform_search(query, search_type, category),
                           query=query, search_type=search_type, category=category,
                           categories=store.RECIPE_CATEGORIES,
                           search_types=search_module.SEARCH_TYPES)


SEARCH_FIELDS = ('slug', 'name', 'author', 'description', 'recipe_category',
                 'educational_level')


@bp.route('/api/search')
def api_search():
    recipes = search_module.perform_search(*_search_args())
    return jsonify({'recipes': [{k: r[k] for k in SEARCH_FIELDS} for r in recipes],
                    'count': len(recipes)})


@bp.route('/download-pdf')
def download_pdf():
    try:
        data = pdf.generate()
    except Exception as ex:
        current_app.logger.exception('PDF generation failed')
        flash(f'Error generating PDF: {ex}', 'error')
        return redirect(url_for('cookbook.index'))
    return send_file(BytesIO(data), mimetype='application/pdf', as_attachment=True,
                     download_name=f'Family_Cookbook_{date.today().isoformat()}.pdf')


def _form_fields():
    text = lambda key: request.form.get(key, '').strip()  # noqa: E731
    return {
        'name': text('name'), 'author': text('author'), 'description': text('description'),
        'category': text('category'), 'difficulty': request.form.get('difficulty', 'Medium'),
        'total_time': text('total_time'), 'recipe_yield': text('recipe_yield'),
        'ingredients': text('ingredients'), 'instructions': text('instructions'),
        'change_description': text('change_description'),
    }


def _edit(recipe):
    """Shared by new (recipe=None) and edit: save on POST, else show the form."""
    values = None
    if request.method == 'POST':
        fields = _form_fields()
        try:
            slug, version = store.save_version(fields, g.user, recipe)
            db.session.commit()
        except ValueError as ex:
            db.session.rollback()
            flash(str(ex), 'error')
            # Show what was typed again instead of losing it.
            values = dict(recipe or {}, slug=recipe['slug'] if recipe else None,
                          name=fields['name'], author=fields['author'],
                          description=fields['description'],
                          recipe_category=fields['category'],
                          educational_level=fields['difficulty'],
                          total_time=fields['total_time'],
                          recipe_yield=fields['recipe_yield'])
            texts = fields['ingredients'], fields['instructions']
        else:
            if recipe is None:
                flash(f'Recipe "{fields["name"]}" created successfully!', 'success')
            else:
                flash(f'Recipe "{fields["name"]}" updated successfully! (Version {version})',
                      'success')
            return redirect(url_for('cookbook.recipe_detail', slug=slug))
    if values is None:
        values = recipe
        texts = ('', '') if recipe is None else (
            '\n'.join(r['ingredient_text'] for r in store.ingredients_of(recipe['version_id'])),
            '\n'.join(r['instruction_text'] for r in store.instructions_of(recipe['version_id'])))
    return render_template('cookbook/recipe_form.html', recipe=values, is_new=recipe is None,
                           ingredients_text=texts[0], instructions_text=texts[1],
                           categories=store.RECIPE_CATEGORIES,
                           difficulty_levels=store.DIFFICULTY_LEVELS)


@bp.route('/recipe/new', methods=['GET', 'POST'])
@editor_required
def recipe_new():
    return _edit(None)


@bp.route('/recipe/<slug>/edit', methods=['GET', 'POST'])
@editor_required
def recipe_edit(slug):
    recipe = store.current_recipe(slug)
    if not recipe:
        return _not_found()
    return _edit(recipe)


# --- Addresses from the old cookbook.libertyfamily.us site -----------------
# Caddy redirects that host to /cookbook/<path>, so these keep emailed login
# links and bookmarks working.

@bp.route('/login')
def legacy_login():
    return redirect(url_for('auth.login', token=request.args.get('token'),
                            next=url_for('cookbook.index')))


@bp.route('/cookbook/download-pdf')
def legacy_download_pdf():
    return redirect(url_for('cookbook.download_pdf'))


@bp.route('/admin')
@bp.route('/admin/<path:_rest>')
def legacy_admin(_rest=None):
    return redirect(url_for('admin.index'))
