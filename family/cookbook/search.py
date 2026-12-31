"""Recipe search: exact SQL and full-text first, fuzzy matching as a fallback."""
from rapidfuzz import fuzz, process
from sqlalchemy.exc import OperationalError

from .store import query as _query

SEARCH_TYPES = [
    ('all', 'All (name, description, author)'),
    ('ingredient', 'Ingredients'),
    ('author', 'Author'),
]


def query_db(sql, args=()):
    # Results are extended with fuzzy matches below, so they must be lists.
    return list(_query(sql, args))


def full_text(match):
    """Recipes whose name, author, or description match an FTS5 expression.
    Text that is not valid FTS5 syntax (a stray quote, say) matches nothing."""
    try:
        return query_db('''
            SELECT * FROM current_recipes
            WHERE version_id IN (
                SELECT rowid FROM recipe_versions_fts
                WHERE recipe_versions_fts MATCH ?
            )
            ORDER BY name
        ''', [match])
    except OperationalError:
        return []


FUZZY_LIMIT = 10


def _fuzzy_keys(text, choices, scorer, cutoff):
    """Keys of the {key: text} choices that roughly match."""
    return {key for _choice, _score, key in process.extract(
        text, choices, scorer=scorer, processor=str.lower,
        limit=FUZZY_LIMIT, score_cutoff=cutoff)}


def fuzzy_search(query, search_type, category):
    """Approximate matches, for typos, when the exact search finds little."""
    if category:
        all_recipes = query_db('SELECT * FROM current_recipes WHERE recipe_category = ?',
                               [category])
    else:
        all_recipes = query_db('SELECT * FROM current_recipes')
    if not all_recipes:
        return []

    if search_type == 'ingredient':
        rows = query_db('''
            SELECT ri.id, ri.recipe_version_id, ri.ingredient_text
            FROM recipe_ingredients ri
            JOIN recipes r ON r.current_version_id = ri.recipe_version_id
        ''')
        version_of = {row['id']: row['recipe_version_id'] for row in rows}
        hits = _fuzzy_keys(query, {row['id']: row['ingredient_text'] for row in rows},
                           fuzz.partial_ratio, 70)
        versions = {version_of[key] for key in hits}
        return [r for r in all_recipes if r['version_id'] in versions]

    if search_type == 'author':
        matched = _fuzzy_keys(query, {r['recipe_id']: r['author'] or '' for r in all_recipes},
                              fuzz.partial_ratio, 70)
    else:
        # Names first, which is the most accurate for typos; widen to the
        # description only if that finds little.
        # WRatio also catches a typo in one word of a longer name.
        matched = _fuzzy_keys(query, {r['recipe_id']: r['name'] for r in all_recipes},
                              fuzz.WRatio, 75)
        if len(matched) < 5:
            matched |= _fuzzy_keys(
                query, {r['recipe_id']: f"{r['name']} {r['description'] or ''}"
                        for r in all_recipes},
                fuzz.token_set_ratio, 50)
    return [r for r in all_recipes if r['recipe_id'] in matched]


def perform_search(query, search_type, category):
    """Execute search and return results.

    Args:
        query: Search query string
        search_type: Type of search ('all', 'ingredient', 'author')
        category: Category filter (optional)

    Returns:
        List of recipe dictionaries matching the search criteria
    """
    if not query and not category:
        return []

    recipes = []
    if category:
        # Filter by category only
        recipes = query_db('''
            SELECT * FROM current_recipes
            WHERE recipe_category = ?
            ORDER BY name
        ''', [category])
    elif search_type == 'ingredient':
        # Search by ingredient with enhanced partial matching
        # Split query into words and match each
        words = query.split()
        if len(words) > 1:
            conditions = ' AND '.join(['ri.ingredient_text LIKE ?'] * len(words))
            params = [f'%{word}%' for word in words]

            recipes = query_db(f'''
                SELECT DISTINCT r.*
                FROM current_recipes r
                JOIN recipe_ingredients ri ON r.version_id = ri.recipe_version_id
                WHERE {conditions}
                ORDER BY r.name
            ''', params)
        else:
            recipes = query_db('''
                SELECT DISTINCT r.*
                FROM current_recipes r
                JOIN recipe_ingredients ri ON r.version_id = ri.recipe_version_id
                WHERE ri.ingredient_text LIKE ?
                ORDER BY r.name
            ''', [f'%{query}%'])
    elif search_type == 'author':
        # Search by author
        recipes = query_db('''
            SELECT * FROM current_recipes
            WHERE author LIKE ?
            ORDER BY name
        ''', [f'%{query}%'])
    else:
        # Full-text search; if nothing matches, retry as a prefix so that
        # "Buck" finds "Buckeyes".
        recipes = full_text(query) or full_text(f'{query}*')

    # If few results and query is long enough, try fuzzy matching
    if len(recipes) < 3 and query and len(query) > 2:
        fuzzy_recipes = fuzzy_search(query, search_type, category)

        # Combine and deduplicate results
        # Use slug for deduplication (unique per recipe)
        seen_slugs = {r['slug'] for r in recipes}
        for fuzzy_recipe in fuzzy_recipes:
            if fuzzy_recipe['slug'] not in seen_slugs:
                recipes.append(fuzzy_recipe)
                seen_slugs.add(fuzzy_recipe['slug'])

    return recipes
