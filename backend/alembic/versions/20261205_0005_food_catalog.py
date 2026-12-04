"""Add relational food catalog management to existing PostgreSQL databases."""
import sqlalchemy as sa
from alembic import op

revision = "20261205_0005"
down_revision = "20260511_0004"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "food_categories",
        sa.Column("category_code", sa.String(50), primary_key=True),
        sa.Column("name_zh", sa.String(100), nullable=False),
    )
    op.execute("""
        INSERT INTO food_categories (category_code, name_zh)
        SELECT DISTINCT category, CASE category
            WHEN 'BEVERAGE' THEN '饮品' WHEN 'DAIRY' THEN '乳制品'
            WHEN 'FRUIT' THEN '水果' WHEN 'MEAT' THEN '肉类'
            WHEN 'SEAFOOD' THEN '水产' WHEN 'SNACK' THEN '零食'
            WHEN 'SOY' THEN '豆制品' WHEN 'STAPLE' THEN '主食'
            WHEN 'VEG' THEN '蔬菜' ELSE category END
        FROM food_items
    """)
    op.create_foreign_key("fk_catalog_food_category", "food_items", "food_categories",
                          ["category"], ["category_code"], ondelete="RESTRICT")
    op.drop_constraint("disease_food_rules_food_code_fkey", "disease_food_rules", type_="foreignkey")
    op.create_foreign_key("fk_rules_food", "disease_food_rules", "food_items",
                          ["food_code"], ["food_code"], ondelete="RESTRICT")
    op.add_column("food_items", sa.Column("nutrition_source", sa.String(500), nullable=True))
    op.add_column("users", sa.Column("is_admin", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    op.drop_column("users", "is_admin")
    op.drop_column("food_items", "nutrition_source")
    op.drop_constraint("fk_rules_food", "disease_food_rules", type_="foreignkey")
    op.create_foreign_key("disease_food_rules_food_code_fkey", "disease_food_rules", "food_items",
                          ["food_code"], ["food_code"], ondelete="CASCADE")
    op.drop_constraint("fk_catalog_food_category", "food_items", type_="foreignkey")
    op.drop_table("food_categories")
