"""Recipe storage. The cookbook keeps its original SQL schema and queries;
they run on the shared SQLAlchemy connection so one commit covers a save.
"""
import json
import re
from datetime import datetime

from ..models import db

RECIPE_CATEGORIES = [
    'Appetizers',
    'Beverages',
    'Breads',
    'Breakfast',
    'Desserts',
    'Entrees',
    'Salads',
    'Sides',
    'Soups',
]
DIFFICULTY_LEVELS = ['Easy', 'Medium', 'Hard']
NOTE_PREFIX = '🛈 '
SECTION_PREFIX = '## '
UNSPECIFIED = 'TODO'


def query(sql, args=(), one=False):
    rows = db.session.connection().exec_driver_sql(sql, tuple(args)).mappings().all()
    return (rows[0] if rows else None) if one else rows


def execute(sql, args=()):
    """Run a statement in the current transaction; returns the new row id."""
    return db.session.connection().exec_driver_sql(sql, tuple(args)).lastrowid


def slugify(text):
    """Convert a recipe name to a URL-friendly slug."""
    slug = re.sub(r'[^\w\s-]', '', text.lower())
    slug = re.sub(r'[-\s]+', '-', slug)
    return slug.strip('-')


def parse_ingredients(text):
    """Split the text area into rows, marking "## Section" headers."""
    parsed = []
    for line in (line.strip() for line in text.split('\n')):
        if not line:
            continue
        is_header = line.startswith(SECTION_PREFIX)
        parsed.append({
            'ingredient_text': line,
            'is_section_header': is_header,
            'section_name': line[len(SECTION_PREFIX):].strip() if is_header else None,
        })
    return parsed


def parse_instructions(text):
    """Split the text area into rows, marking info notes."""
    return [{'instruction_text': line, 'is_note': line.startswith(NOTE_PREFIX)}
            for line in (line.strip() for line in text.split('\n')) if line]


def format_duration(duration):
    """Convert an ISO 8601 duration such as PT1H30M to readable text."""
    if not duration or duration == UNSPECIFIED:
        return 'Not specified'
    match = re.match(r'PT(?:(\d+)H)?(?:(\d+)M)?', duration)
    if not match:
        return duration
    hours, minutes = match.groups()
    parts = []
    if hours:
        parts.append(f"{hours} hour{'s' if int(hours) > 1 else ''}")
    if minutes:
        parts.append(f"{minutes} minute{'s' if int(minutes) > 1 else ''}")
    return ' '.join(parts) if parts else 'Not specified'


def current_recipe(slug):
    return query('SELECT * FROM current_recipes WHERE slug = ?', [slug], one=True)


def recipe_version(slug, version_number):
    return query('''
        SELECT rv.*, rv.id AS version_id, r.slug, r.id AS recipe_id
        FROM recipe_versions rv
        JOIN recipes r ON rv.recipe_id = r.id
        WHERE r.slug = ? AND rv.version_number = ?
    ''', [slug, version_number], one=True)


def ingredients_of(version_id):
    return query('''SELECT * FROM recipe_ingredients
                    WHERE recipe_version_id = ? ORDER BY order_index''', [version_id])


def instructions_of(version_id):
    return query('''SELECT * FROM recipe_instructions
                    WHERE recipe_version_id = ? ORDER BY order_index''', [version_id])


def recipes_by_category():
    """Current recipes as {category: [recipe, ...]}, both sorted."""
    grouped = {}
    for recipe in query('SELECT * FROM current_recipes ORDER BY recipe_category, name'):
        grouped.setdefault(recipe['recipe_category'], []).append(recipe)
    return grouped


def save_version(fields, user, recipe=None):
    """Store a new recipe (recipe=None) or a new version of an existing one.

    fields: name, author, description, category, difficulty, total_time,
    recipe_yield, ingredients, instructions, change_description (all text).
    Raises ValueError with a message for the person. Does not commit.
    Returns (slug, version_number).
    """
    name = fields['name']
    if not name:
        raise ValueError('Recipe name is required')
    now = datetime.now()
    today = now.strftime('%Y-%m-%d')
    stamp = now.isoformat(sep=' ')

    if recipe is None:
        slug = slugify(name)
        if not slug:
            raise ValueError('Recipe name must contain letters or numbers')
        if query('SELECT id FROM recipes WHERE slug = ?', [slug], one=True):
            raise ValueError('A recipe with this name already exists')
        recipe_id = execute(
            'INSERT INTO recipes (slug, created_by_user_id, created_at) VALUES (?, ?, ?)',
            [slug, user.id, stamp])
        version_number = 1
        date_created = date_published = today
        change_description = 'Initial version'
    else:
        slug, recipe_id = recipe['slug'], recipe['recipe_id']
        latest = query('SELECT MAX(version_number) AS n FROM recipe_versions WHERE recipe_id = ?',
                       [recipe_id], one=True)
        version_number = (latest['n'] or 0) + 1
        date_created, date_published = recipe['date_created'], recipe['date_published']
        change_description = fields.get('change_description') or f'Updated by {user.name}'

    ingredients = parse_ingredients(fields['ingredients'])
    instructions = parse_instructions(fields['instructions'])
    total_time = fields['total_time'] or UNSPECIFIED
    recipe_yield = fields['recipe_yield'] or UNSPECIFIED
    jsonld = {
        '@context': 'https://schema.org',
        '@type': 'Recipe',
        'creativeWorkStatus': 'Published',
        'dateCreated': date_created,
        'dateModified': today,
        'datePublished': date_published,
        'name': name,
        'recipeCategory': fields['category'],
        'author': fields['author'],
        'description': fields['description'],
        'educationalLevel': fields['difficulty'],
        'totalTime': total_time,
        'recipeYield': recipe_yield,
        'recipeIngredient': [row['ingredient_text'] for row in ingredients],
        'recipeInstructions': [row['instruction_text'] for row in instructions],
    }
    version_id = execute('''
        INSERT INTO recipe_versions (
            recipe_id, version_number, jsonld_data,
            name, author, description, recipe_category,
            educational_level, total_time, recipe_yield,
            creative_work_status, date_created, date_modified,
            date_published, created_by_user_id, created_at,
            change_description
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', [
        recipe_id, version_number, json.dumps(jsonld, ensure_ascii=False),
        name, fields['author'], fields['description'], fields['category'],
        fields['difficulty'], total_time, recipe_yield,
        'Published', date_created, today,
        date_published, user.id, stamp,
        change_description,
    ])
    execute('UPDATE recipes SET current_version_id = ? WHERE id = ?', [version_id, recipe_id])
    for index, row in enumerate(ingredients):
        execute('''INSERT INTO recipe_ingredients (recipe_version_id, order_index,
                       ingredient_text, is_section_header, section_name)
                   VALUES (?, ?, ?, ?, ?)''',
                [version_id, index, row['ingredient_text'],
                 row['is_section_header'], row['section_name']])
    for index, row in enumerate(instructions):
        execute('''INSERT INTO recipe_instructions (recipe_version_id, order_index,
                       instruction_text, is_note)
                   VALUES (?, ?, ?, ?)''',
                [version_id, index, row['instruction_text'], row['is_note']])
    return slug, version_number
