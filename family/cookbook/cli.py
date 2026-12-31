"""`flask cookbook import`: copy recipes from the old family_cookbook site."""
import click
from flask.cli import AppGroup

from ..cli import read_backup
from ..models import User, db
from ..validate import clean_email, clean_text
from . import store

cookbook_cli = AppGroup('cookbook', help='Cookbook maintenance.')

# Copied in this order; ids are kept so links and history stay intact.
TABLES = {
    'recipes': ['id', 'slug', 'created_by_user_id', 'created_at'],
    'recipe_versions': [
        'id', 'recipe_id', 'version_number', 'jsonld_data', 'name', 'author',
        'description', 'recipe_category', 'educational_level', 'total_time',
        'recipe_yield', 'creative_work_status', 'date_created', 'date_modified',
        'date_published', 'created_by_user_id', 'created_at', 'change_description'],
    'recipe_ingredients': ['id', 'recipe_version_id', 'order_index', 'ingredient_text',
                           'is_section_header', 'section_name'],
    'recipe_instructions': ['id', 'recipe_version_id', 'order_index', 'instruction_text',
                            'is_note'],
}
FTS_TABLES = ('recipe_versions_fts', 'recipe_ingredients_fts')


def _user_map(database):
    """Old cookbook user id -> this site's user id, matched on email.

    Someone not found here (inactive in the old cookbook, so not imported
    as a person) is added as an inactive person so their edits keep a name.
    """
    mapping = {}
    for row in read_backup(database, 'SELECT id, name, email FROM users ORDER BY id'):
        email = clean_email(row['email'])
        user = User.query.filter_by(email=email).first() if email else None
        if user is None:
            user = User(name=clean_text(row['name'], 100) or 'Unknown', email=email,
                        is_active=False)
            db.session.add(user)
            db.session.flush()
            click.echo(f'  added {user.name} as an inactive person (recipe history only)')
        mapping[row['id']] = user.id
    return mapping


def _clear():
    store.execute('UPDATE recipes SET current_version_id = NULL')
    for table in reversed(TABLES):
        store.execute(f'DELETE FROM {table}')


def import_recipes(database, replace=False):
    """Copy every recipe and version. Returns {table: row count}."""
    existing = store.query('SELECT COUNT(*) AS n FROM recipes', one=True)['n']
    if existing and not replace:
        raise click.ClickException(
            f'this site already has {existing} recipes; use --replace to discard '
            'them and import again')
    users = _user_map(database)
    if existing:
        _clear()

    counts = {}
    for table, columns in TABLES.items():
        rows = read_backup(database, f"SELECT {', '.join(columns)} FROM {table} ORDER BY id")
        marks = ', '.join('?' * len(columns))
        for row in rows:
            if 'created_by_user_id' in row:
                row['created_by_user_id'] = users[row['created_by_user_id']]
            store.execute(f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({marks})",
                          [row[c] for c in columns])
        counts[table] = len(rows)

    # recipes.current_version_id refers to recipe_versions, so it goes in last.
    for row in read_backup(database, 'SELECT id, current_version_id FROM recipes'):
        store.execute('UPDATE recipes SET current_version_id = ? WHERE id = ?',
                      [row['current_version_id'], row['id']])
    for table in FTS_TABLES:
        store.execute(f"INSERT INTO {table}({table}) VALUES ('rebuild')")
    db.session.commit()
    return counts


@cookbook_cli.command('import')
@click.argument('database', type=click.Path(exists=True, dir_okay=False))
@click.option('--replace', is_flag=True,
              help='Discard the recipes already here and import again.')
def import_command(database, replace):
    """Import recipes from a family_cookbook backup.

    Run `flask users import-cookbook` on the same backup first so that
    people exist to own the recipes.
    """
    counts = import_recipes(database, replace)
    click.echo(', '.join(f'{n} {table}' for table, n in counts.items()))
