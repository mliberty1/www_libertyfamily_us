import sqlite3

import pytest

from family.cookbook import pdf, store
from family.models import Group, User, db

RECIPE = {
    'name': 'Buckeyes', 'author': 'Grandma Example', 'description': 'Peanut butter candy',
    'category': 'Desserts', 'difficulty': 'Easy', 'total_time': 'PT1H30M',
    'recipe_yield': '48', 'ingredients': '## Filling\n1 cup peanut butter\n\n2 cups sugar\n'
                                         '## Coating\n12 oz chocolate',
    'instructions': 'Mix the filling.\nDip in chocolate.\n🛈 Freezes well.',
}


@pytest.fixture
def cook(make_user, sign_in):
    """A signed-in member of the cookbook group."""
    user = make_user('Cook Example', 'cook@example.com')
    Group.ensure('Cookbook', 'cookbook').set_status(user, 'in')
    db.session.commit()
    sign_in(user)
    return user


@pytest.fixture
def buckeyes(client, cook):
    response = client.post('/cookbook/recipe/new', data=RECIPE)
    assert response.headers['Location'] == '/cookbook/recipe/buckeyes'


def test_helpers():
    assert store.slugify("  Mom's Best: Apple-Pie!  ") == 'moms-best-apple-pie'
    assert store.format_duration('PT1H30M') == '1 hour 30 minutes'
    assert store.format_duration('PT2H') == '2 hours'
    assert store.format_duration('PT1M') == '1 minute'
    assert store.format_duration('TODO') == 'Not specified'
    assert store.format_duration('') == 'Not specified'
    assert store.format_duration('soon') == 'soon'
    assert store.parse_ingredients('## Cake\n\n 1 egg \n') == [
        {'ingredient_text': '## Cake', 'is_section_header': True, 'section_name': 'Cake'},
        {'ingredient_text': '1 egg', 'is_section_header': False, 'section_name': None}]
    assert store.parse_instructions('Stir.\n🛈 Hot!') == [
        {'instruction_text': 'Stir.', 'is_note': False},
        {'instruction_text': '🛈 Hot!', 'is_note': True}]


def test_empty_cookbook_is_public(client):
    page = client.get('/cookbook/').get_data(as_text=True)
    assert 'No recipes found' in page
    assert 'New Recipe' not in page and 'Login' in page
    assert client.get('/cookbook/search').status_code == 200
    assert client.get('/cookbook/static/style.css').status_code == 200


@pytest.mark.parametrize('path', ['/cookbook/recipe/new', '/cookbook/recipe/buckeyes/edit'])
def test_editing_needs_cookbook_membership(client, make_user, sign_in, path):
    assert client.get(path).headers['Location'].startswith('/login?next=/cookbook/')
    outsider = make_user('Bowl Only')
    Group.ensure('Bowl pool 2026', 'bowl', 2026).set_status(outsider, 'in')
    opted_out = make_user('Opted Out')
    Group.ensure('Cookbook', 'cookbook').set_status(opted_out, 'out')
    db.session.commit()
    for user in (outsider, opted_out):
        sign_in(user)
        assert client.get(path).status_code == 403
        assert client.post(path, data=RECIPE).status_code == 403
    assert store.query('SELECT COUNT(*) AS n FROM recipes', one=True)['n'] == 0


def test_admin_can_edit_without_membership(client, admin):
    assert client.get('/cookbook/recipe/new').status_code == 200
    assert 'New Recipe' in client.get('/cookbook/').get_data(as_text=True)


def test_create_and_view(client, cook, buckeyes):
    page = client.get('/cookbook/recipe/buckeyes').get_data(as_text=True)
    for text in ('Buckeyes', 'by Grandma Example', '1 hour 30 minutes', 'Filling', 'Coating',
                 '1 cup peanut butter', 'Dip in chocolate.', 'Freezes well.', 'Edit Recipe'):
        assert text in page
    assert '🛈 Freezes well.' not in page  # the marker is stripped from notes
    recipe = store.current_recipe('buckeyes')
    assert (recipe['version_number'], recipe['version_created_by_name']) == (1, 'Cook Example')
    assert '"recipeIngredient": ["## Filling", "1 cup peanut butter"' in recipe['jsonld_data']
    assert 'Buckeyes' in client.get('/cookbook/').get_data(as_text=True)


def test_create_rejects_duplicate_and_keeps_typed_text(client, cook, buckeyes):
    response = client.post('/cookbook/recipe/new', data=dict(RECIPE, description='Second try'))
    page = response.get_data(as_text=True)
    assert 'already exists' in page
    assert 'Second try' in page and '12 oz chocolate' in page
    for name, reason in (('', 'name is required'), ('!!!', 'letters or numbers')):
        assert reason in client.post('/cookbook/recipe/new',
                                     data=dict(RECIPE, name=name)).get_data(as_text=True)
    assert store.query('SELECT COUNT(*) AS n FROM recipes', one=True)['n'] == 1
    assert store.query('SELECT COUNT(*) AS n FROM recipe_versions', one=True)['n'] == 1


def test_edit_adds_a_version_and_keeps_history(client, cook, buckeyes):
    form = client.get('/cookbook/recipe/buckeyes/edit').get_data(as_text=True)
    assert '## Coating' in form and 'Freezes well.' in form
    client.post('/cookbook/recipe/buckeyes/edit', data=dict(
        RECIPE, name='Ohio Buckeyes', ingredients='3 cups sugar', total_time='',
        change_description='More sugar'))
    client.post('/cookbook/recipe/buckeyes/edit', data=dict(RECIPE, name='Ohio Buckeyes'))

    recipe = store.current_recipe('buckeyes')  # the slug never changes
    assert (recipe['name'], recipe['version_number']) == ('Ohio Buckeyes', 3)
    history = client.get('/cookbook/recipe/buckeyes/history').get_data(as_text=True)
    assert 'More sugar' in history and 'Updated by Cook Example' in history
    assert 'Initial version' in history and 'by Cook Example' in history
    assert 'cook@example.com' not in history

    first = client.get('/cookbook/recipe/buckeyes?v=1').get_data(as_text=True)
    second = client.get('/cookbook/recipe/buckeyes?v=2').get_data(as_text=True)
    assert '2 cups sugar' in first and '3 cups sugar' not in first
    assert '3 cups sugar' in second and 'Not specified' in second


def test_missing_recipe_redirects(client, cook):
    for path in ('/cookbook/recipe/nope', '/cookbook/recipe/nope?v=2',
                 '/cookbook/recipe/nope/history', '/cookbook/recipe/nope/edit'):
        assert client.get(path).headers['Location'] == '/cookbook/'


@pytest.mark.parametrize('params, found', [
    ({'q': 'Buckeyes'}, True),
    ({'q': 'Buck'}, True),                         # prefix
    ({'q': 'candy'}, True),                        # description
    ({'q': 'Bukeyes'}, True),                      # fuzzy
    ({'q': 'Grandma', 'type': 'author'}, True),
    ({'q': 'chocolate', 'type': 'ingredient'}, True),
    ({'q': 'peanut cup', 'type': 'ingredient'}, True),
    ({'category': 'Desserts'}, True),
    ({'category': 'Soups'}, False),
    ({'q': 'zzzzqqqq'}, False),
    ({'q': 'anchovy', 'type': 'ingredient'}, False),
    ({'q': '"'}, False),                           # not valid full-text syntax
    ({'q': 'AND OR *'}, False),
    ({}, False),
])
def test_search(client, buckeyes, params, found):
    data = client.get('/cookbook/api/search', query_string=params).get_json()
    assert data['count'] == (1 if found else 0)
    if found:
        assert data['recipes'] == [{
            'slug': 'buckeyes', 'name': 'Buckeyes', 'author': 'Grandma Example',
            'description': 'Peanut butter candy', 'recipe_category': 'Desserts',
            'educational_level': 'Easy'}]
    page = client.get('/cookbook/search', query_string=params).get_data(as_text=True)
    assert ('/cookbook/recipe/buckeyes' in page) == found


def test_fuzzy_search_matches_one_word_of_a_longer_name(client, cook):
    client.post('/cookbook/recipe/new', data=dict(RECIPE, name='Buttermilk Pancakes'))
    client.post('/cookbook/recipe/new', data=dict(RECIPE, name='Apple Pie', author='Aunt Example'))
    def slugs(**q):
        data = client.get('/cookbook/api/search', query_string=q).get_json()
        return sorted(r['slug'] for r in data['recipes'])
    assert slugs(q='panckes') == ['buttermilk-pancakes']
    assert slugs(q='aple pie') == ['apple-pie']
    assert slugs(q='Grandmma', type='author') == ['buttermilk-pancakes']
    assert slugs(q='choclate', type='ingredient') == ['apple-pie', 'buttermilk-pancakes']


def test_search_only_finds_current_versions(client, cook, buckeyes):
    client.post('/cookbook/recipe/buckeyes/edit',
                data=dict(RECIPE, ingredients='1 cup carob'))
    def count(q):
        return client.get('/cookbook/api/search',
                          query_string={'q': q, 'type': 'ingredient'}).get_json()['count']
    assert count('carob') == 1
    assert count('chocolate') == 0


def test_pdf_download(client, buckeyes):
    response = client.get('/cookbook/download-pdf')
    assert response.mimetype == 'application/pdf'
    assert response.data.startswith(b'%PDF')
    assert 'Family_Cookbook_' in response.headers['Content-Disposition']
    data = pdf.cookbook_data()
    assert list(data) == ['Desserts']
    assert len(data['Desserts'][0]['ingredients']) == 5


def test_pdf_failure_is_reported(client, buckeyes, monkeypatch):
    monkeypatch.setattr(pdf, 'HTML', None)
    monkeypatch.setattr(pdf, 'UNAVAILABLE_REASON', 'no pango', raising=False)
    response = client.get('/cookbook/download-pdf', follow_redirects=True)
    assert b'PDF generation is not available: no pango' in response.data


def test_old_site_addresses_still_work(client, make_user):
    user = make_user('Cook Example')
    token = user.tokens[0].token
    response = client.get(f'/cookbook/login?token={token}')
    assert response.headers['Location'] == f'/login?token={token}&next=/cookbook/'
    assert client.get(response.headers['Location']).headers['Location'] == '/cookbook/'
    assert client.get('/cookbook/cookbook/download-pdf').headers['Location'] == '/cookbook/download-pdf'
    assert client.get('/cookbook/admin').headers['Location'] == '/admin/'
    assert client.get('/cookbook/admin/users').headers['Location'] == '/admin/'


# --- Import from the old site ----------------------------------------------

@pytest.fixture
def old_cookbook(tmp_path):
    path = tmp_path / 'cookbook.db'
    connection = sqlite3.connect(path)
    connection.executescript('''
        CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT, email TEXT, auth_token TEXT,
                            is_admin BOOLEAN, is_active BOOLEAN);
        CREATE TABLE recipes (id INTEGER PRIMARY KEY, slug TEXT, current_version_id INTEGER,
                              created_by_user_id INTEGER, created_at TIMESTAMP);
        CREATE TABLE recipe_versions (id INTEGER PRIMARY KEY, recipe_id INTEGER,
            version_number INTEGER, jsonld_data TEXT, name TEXT, author TEXT, description TEXT,
            recipe_category TEXT, educational_level TEXT, total_time TEXT, recipe_yield TEXT,
            creative_work_status TEXT, date_created TEXT, date_modified TEXT,
            date_published TEXT, created_by_user_id INTEGER, created_at TIMESTAMP,
            change_description TEXT);
        CREATE TABLE recipe_ingredients (id INTEGER PRIMARY KEY, recipe_version_id INTEGER,
            order_index INTEGER, ingredient_text TEXT, is_section_header BOOLEAN,
            section_name TEXT);
        CREATE TABLE recipe_instructions (id INTEGER PRIMARY KEY, recipe_version_id INTEGER,
            order_index INTEGER, instruction_text TEXT, is_note BOOLEAN);
        INSERT INTO users VALUES (7, 'Cook Example', 'Cook@Example.com', 'cook-token', 1, 1);
        INSERT INTO users VALUES (9, 'Left Family', 'left@example.com', 'left-token', 0, 0);
        INSERT INTO recipes VALUES (40, 'chili', 402, 9, '2024-01-02 03:04:05');
        INSERT INTO recipes VALUES (41, 'toast', 410, 7, '2024-02-02 03:04:05');
        INSERT INTO recipe_versions VALUES (401, 40, 1, '{}', 'Chili', 'Left Family', 'Spicy',
            'Soups', 'Easy', 'PT2H', '8', 'Published', '2020-01-01', '2020-01-01',
            '2020-01-01', 9, '2024-01-02 03:04:05', 'Initial version');
        INSERT INTO recipe_versions VALUES (402, 40, 2, '{}', 'Chili', 'Left Family', 'Milder',
            'Soups', 'Easy', 'PT2H', '8', 'Published', '2020-01-01', '2024-03-01',
            '2020-01-01', 7, '2024-03-01 03:04:05', 'Less heat');
        INSERT INTO recipe_versions VALUES (410, 41, 1, '{}', 'Toast', 'Cook Example', 'Bread',
            'Breakfast', 'Easy', 'PT5M', '1', 'Published', '2024-02-02', '2024-02-02',
            '2024-02-02', 7, '2024-02-02 03:04:05', 'Initial version');
        INSERT INTO recipe_ingredients VALUES (1, 401, 0, '4 habaneros', 0, NULL);
        INSERT INTO recipe_ingredients VALUES (2, 402, 0, '1 jalapeno', 0, NULL);
        INSERT INTO recipe_ingredients VALUES (3, 410, 0, '1 slice bread', 0, NULL);
        INSERT INTO recipe_instructions VALUES (1, 402, 0, 'Simmer.', 0);
        INSERT INTO recipe_instructions VALUES (2, 410, 0, 'Toast it.', 0);
    ''')
    connection.close()
    return str(path)


@pytest.fixture
def run(app):
    runner = app.test_cli_runner()
    return lambda *args: runner.invoke(args=list(args))


def test_import_recipes(client, run, old_cookbook):
    assert run('users', 'import-cookbook', old_cookbook).exit_code == 0
    cook = User.query.filter_by(email='cook@example.com').one()
    result = run('cookbook', 'import', old_cookbook)
    assert result.exit_code == 0, result.output
    assert 'added Left Family as an inactive person' in result.output
    assert '2 recipes, 3 recipe_versions, 3 recipe_ingredients, 2 recipe_instructions' in result.output

    left = User.query.filter_by(email='left@example.com').one()
    assert not left.is_active and left.tokens == []
    chili = store.current_recipe('chili')
    assert (chili['recipe_id'], chili['version_id'], chili['description']) == (40, 402, 'Milder')
    assert chili['recipe_created_by_name'] == 'Left Family'
    assert chili['version_created_by_name'] == 'Cook Example'
    assert store.query('SELECT created_by_user_id FROM recipes WHERE id = 41',
                       one=True)['created_by_user_id'] == cook.id

    assert 'Chili' in client.get('/cookbook/').get_data(as_text=True)
    assert '1 jalapeno' in client.get('/cookbook/recipe/chili').get_data(as_text=True)
    assert '4 habaneros' in client.get('/cookbook/recipe/chili?v=1').get_data(as_text=True)
    search = lambda **q: client.get('/cookbook/api/search', query_string=q).get_json()['count']
    assert search(q='Toast') == 1                       # the full-text index was built
    assert search(q='jalapeno', type='ingredient') == 1

    # A member can carry on editing an imported recipe.
    client.get('/login?token=cook-token')
    client.post('/cookbook/recipe/chili/edit', data=dict(RECIPE, name='Chili'))
    assert store.current_recipe('chili')['version_number'] == 3


def test_import_refuses_to_run_twice_unless_replacing(client, run, old_cookbook):
    run('users', 'import-cookbook', old_cookbook)
    assert run('cookbook', 'import', old_cookbook).exit_code == 0
    client.get('/login?token=cook-token')
    client.post('/cookbook/recipe/new', data=RECIPE)

    result = run('cookbook', 'import', old_cookbook)
    assert result.exit_code != 0 and 'already has 3 recipes' in result.output
    assert store.current_recipe('buckeyes')

    result = run('cookbook', 'import', old_cookbook, '--replace')
    assert result.exit_code == 0, result.output
    assert store.current_recipe('buckeyes') is None
    assert store.query('SELECT COUNT(*) AS n FROM recipe_versions', one=True)['n'] == 3
    assert User.query.filter_by(email='left@example.com').count() == 1
    count = client.get('/cookbook/api/search', query_string={'q': 'Buckeyes'}).get_json()['count']
    assert count == 0  # the replaced recipe is gone from the search index too
    assert client.get('/cookbook/api/search', query_string={'q': 'Chili'}).get_json()['count'] == 1
