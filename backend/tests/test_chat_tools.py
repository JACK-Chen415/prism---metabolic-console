from datetime import date, timedelta
import pytest

from app.models.health_condition import ConditionStatus, ConditionType, HealthCondition
from app.models.knowledge import CatalogCategory, FoodItem
from app.models.meal import FoodCategory, Meal, MealType
from app.models.user import Gender, User
from app.services.chat_tools import (
    AGENT_TOOL_DEFINITIONS,
    build_today_intake_context,
    detect_local_chart_or_food_intent,
    execute_agent_tool_call,
    run_chat_visualization_tool,
)


class _ScalarList:
    def __init__(self, items):
        self._items = items

    def all(self):
        return self._items


class _ExecResult:
    def __init__(self, items):
        self._items = items

    def scalars(self):
        return _ScalarList(self._items)


class _ToolFakeDb:
    def __init__(self, *, meals=None, foods=None):
        self.meals = meals or []
        self.foods = foods or []

    async def execute(self, stmt):
        stmt_text = str(stmt)
        if "FROM food_items" in stmt_text:
            return _ExecResult(self.foods)
        if "FROM meals" in stmt_text:
            return _ExecResult(self.meals)
        return _ExecResult([])


def _sample_user() -> User:
    return User(
        id=1,
        phone="13900009999",
        password_hash="x",
        nickname="演示同学",
        gender=Gender.MALE,
        age=25,
        height=175,
        weight=68,
    )


def _sample_foods() -> list[FoodItem]:
    return [
        FoodItem(
            food_code="chicken_egg",
            name_zh="鸡蛋",
            aliases_json=["全蛋"],
            category="EGG",
            nutrition_source="《中国食物成分表标准版（第6版）》编号 111101x",
            calories_per_100g=139,
            protein_per_100g=13.1,
            carbs_per_100g=2.4,
            fat_per_100g=8.6,
            fiber_per_100g=0,
            sodium_per_100g=131.5,
            purine_per_100g=0,
            is_enabled=True,
        ),
        FoodItem(
            food_code="salted_duck_egg",
            name_zh="咸鸭蛋",
            aliases_json=["熟咸鸭蛋"],
            category="EGG",
            nutrition_source="《中国食物成分表标准版（第6版）》编号 112203",
            calories_per_100g=177,
            protein_per_100g=13.8,
            carbs_per_100g=0,
            fat_per_100g=13.5,
            fiber_per_100g=0,
            sodium_per_100g=1131.0,
            purine_per_100g=None,
            is_enabled=True,
        ),
        FoodItem(
            food_code="duck_egg",
            name_zh="鸭蛋",
            aliases_json=["鲜鸭蛋"],
            category="EGG",
            nutrition_source="《中国食物成分表标准版（第6版）》编号 112101",
            calories_per_100g=180,
            protein_per_100g=12.6,
            carbs_per_100g=3.1,
            fat_per_100g=13.0,
            fiber_per_100g=0,
            sodium_per_100g=106.0,
            purine_per_100g=None,
            is_enabled=True,
        ),
    ]


@pytest.mark.asyncio
async def test_today_intake_context_reports_empty_and_filled_meals():
    user = _sample_user()
    today = date.today()

    empty_ctx = await build_today_intake_context(_ToolFakeDb(meals=[]), user, [], target_date=today)
    assert "尚未记录" in empty_ctx

    meal = Meal(
        id=1,
        user_id=user.id,
        client_id="c1",
        name="鸡胸肉",
        portion="100g",
        calories=165,
        sodium=74,
        purine=150,
        protein=31,
        carbs=0,
        fat=3.6,
        fiber=0,
        meal_type=MealType.LUNCH,
        category=FoodCategory.MEAT,
        record_date=today,
    )
    filled_ctx = await build_today_intake_context(_ToolFakeDb(meals=[meal]), user, [], target_date=today)
    assert "鸡胸肉" in filled_ctx
    assert "165" in filled_ctx


@pytest.mark.asyncio
async def test_all_five_visualization_tools_return_structured_charts():
    user = _sample_user()
    today = date.today()
    meals = [
        Meal(
            id=1,
            user_id=user.id,
            client_id="m1",
            name="白米饭",
            portion="1碗",
            calories=232,
            sodium=4,
            purine=14,
            protein=5.2,
            carbs=51.8,
            fat=0.6,
            fiber=0.6,
            meal_type=MealType.LUNCH,
            category=FoodCategory.STAPLE,
            record_date=today,
        ),
        Meal(
            id=2,
            user_id=user.id,
            client_id="m2",
            name="鸡蛋",
            portion="1个",
            calories=139,
            sodium=131.5,
            purine=0,
            protein=13.1,
            carbs=2.4,
            fat=8.6,
            fiber=0,
            meal_type=MealType.BREAKFAST,
            category=FoodCategory.MEAT,
            record_date=today - timedelta(days=1),
        ),
    ]
    db = _ToolFakeDb(meals=meals, foods=_sample_foods())

    r1 = await run_chat_visualization_tool(db, user=user, conditions=[], tool_id="today_metabolic")
    assert r1["chart"]["chart_type"] == "today_metabolic"
    assert len(r1["chart"]["metrics"]) == 3

    r2 = await run_chat_visualization_tool(db, user=user, conditions=[], tool_id="trend_7d")
    assert r2["chart"]["chart_type"] == "trend_7d"
    assert len(r2["chart"]["points"]) == 7

    r3 = await run_chat_visualization_tool(db, user=user, conditions=[], tool_id="macro_ratio")
    assert r3["chart"]["chart_type"] == "macro_ratio"
    assert len(r3["chart"]["segments"]) == 3

    r4 = await run_chat_visualization_tool(
        db, user=user, conditions=[], tool_id="food_compare", params={"food_codes": ["chicken_egg", "salted_duck_egg"]}
    )
    assert r4["chart"]["chart_type"] == "food_compare"
    assert r4["chart"]["left"]["food_code"] == "chicken_egg"
    assert r4["chart"]["right"]["food_code"] == "salted_duck_egg"

    r5 = await run_chat_visualization_tool(db, user=user, conditions=[], tool_id="risk_ranking")
    assert r5["chart"]["chart_type"] == "risk_ranking"
    assert "sodium" in r5["chart"]["rankings"]


@pytest.mark.asyncio
async def test_detect_local_chart_intent_avoids_false_positive_and_prefers_longest_match():
    user = _sample_user()
    db = _ToolFakeDb(foods=_sample_foods())

    # With allow_food_card_fallback=False (cloud Agent enabled), open-ended meal question returns None so LLM chooses
    assert (
        await detect_local_chart_or_food_intent(
            db, user=user, conditions=[], query="晚餐怎么搭配", allow_food_card_fallback=False
        )
        is None
    )

    # With allow_food_card_fallback=True (local offline Agent), meal planning routes cleanly to plan_next_meal_and_risks
    meal_plan = await detect_local_chart_or_food_intent(
        db, user=user, conditions=[], query="晚餐怎么搭配", allow_food_card_fallback=True
    )
    assert meal_plan is not None
    assert meal_plan["chart"]["chart_type"] == "today_metabolic"
    assert len(meal_plan["agent_steps"]) == 3

    compared = await detect_local_chart_or_food_intent(
        db,
        user=user,
        conditions=[],
        query="对比一下鸡蛋和咸鸭蛋，哪个更适合控钠？",
        allow_food_card_fallback=False,
    )
    assert compared is not None
    assert compared["chart"]["chart_type"] == "food_compare"
    codes = {compared["chart"]["left"]["food_code"], compared["chart"]["right"]["food_code"]}
    assert codes == {"chicken_egg", "salted_duck_egg"}
    assert compared["agent_steps"][0]["tool"] == "compare_foods"

    review = await detect_local_chart_or_food_intent(
        db,
        user=user,
        conditions=[],
        query="帮我复盘今天的代谢余额和饮食风险，下一餐怎么吃？",
        allow_food_card_fallback=False,
    )
    assert review is not None
    assert review["chart"]["chart_type"] == "today_metabolic"
    assert any(s["tool"] == "plan_next_meal_and_risks" for s in review["agent_steps"])

    ranking = await detect_local_chart_or_food_intent(
        db, user=user, conditions=[], query="哪些食物高嘌呤", allow_food_card_fallback=False
    )
    assert ranking is not None
    assert ranking["chart"]["chart_type"] == "risk_ranking"


@pytest.mark.asyncio
async def test_agent_tool_definitions_and_next_meal_plan_filtering():
    tool_names = {t["function"]["name"] for t in AGENT_TOOL_DEFINITIONS}
    assert {
        "get_today_metabolic_dashboard",
        "get_7d_metabolic_trend",
        "get_macro_and_fiber_ratio",
        "compare_foods",
        "get_food_risk_ranking",
        "plan_next_meal_and_risks",
        "lookup_food_nutrition",
    }.issubset(tool_names)

    user = _sample_user()
    conditions = [
        HealthCondition(
            user_id=1,
            condition_type=ConditionType.CHRONIC,
            condition_code="hypertension",
            title="高血压",
            status=ConditionStatus.ALERT,
        )
    ]
    db = _ToolFakeDb(foods=_sample_foods())
    res = await execute_agent_tool_call(
        db,
        user=user,
        conditions=conditions,
        tool_name="plan_next_meal_and_risks",
        arguments={"meal_slot": "晚餐"},
    )
    assert res is not None
    assert "晚餐安全食材库推荐" in res["markdown"]
    assert "咸鸭蛋" not in res["markdown"].split("**3. 执行原则**")[0]
    assert res["chart"]["chart_type"] == "today_metabolic"
    assert len(res["agent_steps"]) == 3


def test_all_seed_foods_have_nutrition_source():
    import json
    from pathlib import Path

    foods_path = Path(__file__).resolve().parents[1] / "app" / "seed_data" / "knowledge" / "core_v1" / "foods.json"
    foods = json.loads(foods_path.read_text(encoding="utf-8"))
    assert len(foods) >= 158
    missing = [item["food_code"] for item in foods if not (item.get("nutrition_source") or "").strip()]
    assert missing == []
