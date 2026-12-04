from app.main import app
from app.models.knowledge import FoodItem
from app.models.user import User
from app.schemas.knowledge import CategoryResponse, FoodUpdate


def test_catalog_routes_and_storage_contract():
    paths = app.openapi()["paths"]
    assert {"get", "post"} <= paths["/api/knowledge/categories"].keys()
    assert {"put", "delete"} <= paths["/api/knowledge/categories/{category_code}"].keys()
    assert "post" in paths["/api/knowledge/foods"]
    assert {"get", "put", "delete"} <= paths["/api/knowledge/foods/{food_code}"].keys()
    assert {fk.target_fullname for fk in FoodItem.__table__.c.category.foreign_keys} == {
        "food_categories.category_code"
    }
    assert User.__table__.c.is_admin.nullable is False


def test_preexisting_category_codes_can_be_read_and_used():
    assert CategoryResponse(category_code="鲜果", name_zh="鲜果").category_code == "鲜果"
    assert FoodUpdate(category="fruit", name_zh="样例食物").category == "fruit"
