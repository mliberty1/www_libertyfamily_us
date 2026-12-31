"""cookbook tables

The cookbook keeps the schema of the original family_cookbook site, written
as SQL: it uses FTS5 virtual tables, triggers, and views that the models do
not describe. Its user columns refer to this site's users table.

Revision ID: 1c00b00c0001
Revises: 0b1fc6990156
"""
from alembic import op

revision = '1c00b00c0001'
down_revision = '0b1fc6990156'
branch_labels = None
depends_on = None

UPGRADE = [
    '''CREATE TABLE recipes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT UNIQUE NOT NULL,
    current_version_id INTEGER,
    created_by_user_id INTEGER NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (created_by_user_id) REFERENCES users(id),
    FOREIGN KEY (current_version_id) REFERENCES recipe_versions(id)
)''',
    '''CREATE INDEX idx_recipes_slug ON recipes(slug)''',
    '''CREATE INDEX idx_recipes_created_by ON recipes(created_by_user_id)''',
    '''CREATE TABLE recipe_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    recipe_id INTEGER NOT NULL,
    version_number INTEGER NOT NULL,
    jsonld_data TEXT NOT NULL,
    name TEXT NOT NULL,
    author TEXT,
    description TEXT,
    recipe_category TEXT,
    educational_level TEXT,
    total_time TEXT,
    recipe_yield TEXT,
    creative_work_status TEXT,
    date_created TEXT,
    date_modified TEXT,
    date_published TEXT,
    created_by_user_id INTEGER NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    change_description TEXT,
    FOREIGN KEY (recipe_id) REFERENCES recipes(id) ON DELETE CASCADE,
    FOREIGN KEY (created_by_user_id) REFERENCES users(id),
    UNIQUE(recipe_id, version_number)
)''',
    '''CREATE INDEX idx_recipe_versions_recipe_id ON recipe_versions(recipe_id)''',
    '''CREATE INDEX idx_recipe_versions_created_by ON recipe_versions(created_by_user_id)''',
    '''CREATE INDEX idx_recipe_versions_name ON recipe_versions(name)''',
    '''CREATE INDEX idx_recipe_versions_author ON recipe_versions(author)''',
    '''CREATE INDEX idx_recipe_versions_category ON recipe_versions(recipe_category)''',
    '''CREATE INDEX idx_recipe_versions_created_at ON recipe_versions(created_at)''',
    '''CREATE VIRTUAL TABLE recipe_versions_fts USING fts5(
    name,
    author,
    description,
    content=recipe_versions,
    content_rowid=id
)''',
    '''CREATE TRIGGER recipe_versions_fts_insert AFTER INSERT ON recipe_versions BEGIN
    INSERT INTO recipe_versions_fts(rowid, name, author, description)
    VALUES (new.id, new.name, new.author, new.description);
END''',
    '''CREATE TRIGGER recipe_versions_fts_delete AFTER DELETE ON recipe_versions BEGIN
    DELETE FROM recipe_versions_fts WHERE rowid = old.id;
END''',
    '''CREATE TRIGGER recipe_versions_fts_update AFTER UPDATE ON recipe_versions BEGIN
    DELETE FROM recipe_versions_fts WHERE rowid = old.id;
    INSERT INTO recipe_versions_fts(rowid, name, author, description)
    VALUES (new.id, new.name, new.author, new.description);
END''',
    '''CREATE TABLE recipe_ingredients (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    recipe_version_id INTEGER NOT NULL,
    order_index INTEGER NOT NULL,
    ingredient_text TEXT NOT NULL,
    is_section_header BOOLEAN DEFAULT 0,
    section_name TEXT,
    FOREIGN KEY (recipe_version_id) REFERENCES recipe_versions(id) ON DELETE CASCADE
)''',
    '''CREATE INDEX idx_recipe_ingredients_version_id ON recipe_ingredients(recipe_version_id)''',
    '''CREATE INDEX idx_recipe_ingredients_text ON recipe_ingredients(ingredient_text)''',
    '''CREATE VIRTUAL TABLE recipe_ingredients_fts USING fts5(
    ingredient_text,
    content=recipe_ingredients,
    content_rowid=id
)''',
    '''CREATE TRIGGER recipe_ingredients_fts_insert AFTER INSERT ON recipe_ingredients BEGIN
    INSERT INTO recipe_ingredients_fts(rowid, ingredient_text)
    VALUES (new.id, new.ingredient_text);
END''',
    '''CREATE TRIGGER recipe_ingredients_fts_delete AFTER DELETE ON recipe_ingredients BEGIN
    DELETE FROM recipe_ingredients_fts WHERE rowid = old.id;
END''',
    '''CREATE TRIGGER recipe_ingredients_fts_update AFTER UPDATE ON recipe_ingredients BEGIN
    DELETE FROM recipe_ingredients_fts WHERE rowid = old.id;
    INSERT INTO recipe_ingredients_fts(rowid, ingredient_text)
    VALUES (new.id, new.ingredient_text);
END''',
    '''CREATE TABLE recipe_instructions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    recipe_version_id INTEGER NOT NULL,
    order_index INTEGER NOT NULL,
    instruction_text TEXT NOT NULL,
    is_note BOOLEAN DEFAULT 0,
    FOREIGN KEY (recipe_version_id) REFERENCES recipe_versions(id) ON DELETE CASCADE
)''',
    '''CREATE INDEX idx_recipe_instructions_version_id ON recipe_instructions(recipe_version_id)''',
    '''CREATE VIEW current_recipes AS
SELECT
    r.id AS recipe_id,
    r.slug,
    r.created_at AS recipe_created_at,
    rv.id AS version_id,
    rv.version_number,
    rv.name,
    rv.author,
    rv.description,
    rv.recipe_category,
    rv.educational_level,
    rv.total_time,
    rv.recipe_yield,
    rv.creative_work_status,
    rv.date_created,
    rv.date_modified,
    rv.date_published,
    rv.jsonld_data,
    rv.created_at AS version_created_at,
    rv.created_by_user_id AS version_created_by_user_id,
    u.name AS version_created_by_name,
    creator.name AS recipe_created_by_name
FROM recipes r
JOIN recipe_versions rv ON r.current_version_id = rv.id
LEFT JOIN users u ON rv.created_by_user_id = u.id
LEFT JOIN users creator ON r.created_by_user_id = creator.id''',
    '''CREATE VIEW recipe_history AS
SELECT
    r.id AS recipe_id,
    r.slug,
    rv.id AS version_id,
    rv.version_number,
    rv.name,
    rv.author,
    rv.description,
    rv.recipe_category,
    rv.created_at AS version_created_at,
    rv.change_description,
    u.name AS edited_by_user_name,
    u.email AS edited_by_user_email
FROM recipes r
JOIN recipe_versions rv ON r.id = rv.recipe_id
LEFT JOIN users u ON rv.created_by_user_id = u.id
ORDER BY r.id, rv.version_number DESC''',
]

DOWNGRADE = [
    'DROP VIEW recipe_history',
    'DROP VIEW current_recipes',
    'DROP TABLE recipe_instructions',
    'DROP TRIGGER recipe_ingredients_fts_update',
    'DROP TRIGGER recipe_ingredients_fts_delete',
    'DROP TRIGGER recipe_ingredients_fts_insert',
    'DROP TABLE recipe_ingredients_fts',
    'DROP TABLE recipe_ingredients',
    'DROP TRIGGER recipe_versions_fts_update',
    'DROP TRIGGER recipe_versions_fts_delete',
    'DROP TRIGGER recipe_versions_fts_insert',
    'DROP TABLE recipe_versions_fts',
    'DROP TABLE recipe_versions',
    'DROP TABLE recipes',
]


def upgrade():
    for statement in UPGRADE:
        op.execute(statement)


def downgrade():
    for statement in DOWNGRADE:
        op.execute(statement)
