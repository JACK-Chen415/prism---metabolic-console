"""PRISM Diet Management MCP Server powered by official `mcp.server.fastmcp`."""

from __future__ import annotations

import json
from typing import Any, List, Optional

from mcp.server.fastmcp import FastMCP
from sqlalchemy import func, select

from app.core.database import async_session_maker
from app.models.health_condition import ConditionStatus, ConditionType, HealthCondition
from app.models.knowledge import Disease, FoodItem
from app.models.user import Gender, User
from app.services.agent.hybrid_search import calculate_portion_plan, search_foods_hybrid
from app.services.chat_tools import _run_food_compare
from app.services.knowledge import KnowledgeService


def create_prism_mcp_server() -> FastMCP:
    """Instantiate a standard FastMCP server exposing PRISM nutrition & safety tools."""
    mcp = FastMCP("PRISM-Diet-Agent")
    knowledge_svc = KnowledgeService()

    @mcp.resource("prism://catalog/summary")
    async def catalog_summary() -> str:
        """Overview of PRISM local authoritative food catalog and supported clinical diseases."""
        async with async_session_maker() as db:
            food_count = int((await db.scalar(select(func.count()).select_from(FoodItem))) or 0)
            diseases = list((await db.execute(select(Disease).where(Disease.is_enabled.is_(True)))).scalars().all())
            return json.dumps(
                {
                    "food_count": food_count,
                    "diseases": [{"code": d.disease_code, "name_zh": d.name_zh} for d in diseases],
                    "primary_sources": [
                        "《中国食物成分表标准版（第6版）》",
                        "USDA FoodData Central (SR Legacy)",
                        "USDA & ODS-NIH Purine Database Release 2 (2025)",
                    ],
                },
                ensure_ascii=False,
            )

    @mcp.tool()
    async def prism_search_foods(query: str, category: Optional[str] = None, limit: int = 6) -> str:
        """Search the 158-item PRISM authoritative food catalog via BM25 hybrid retrieval."""
        async with async_session_maker() as db:
            res = await search_foods_hybrid(db, query=query, category=category, limit=limit)
            return json.dumps(
                {"markdown": res["markdown"], "items": res.get("items", [])},
                ensure_ascii=False,
            )

    @mcp.tool()
    async def prism_compare_foods(food_a: str, food_b: str) -> str:
        """Compare two foods per 100g across calories, protein, fat, sodium, and purine."""
        async with async_session_maker() as db:
            res = await _run_food_compare(db, {"food_names": [food_a, food_b]})
            return json.dumps(
                {"markdown": res["markdown"], "chart": res.get("chart")},
                ensure_ascii=False,
            )

    @mcp.tool()
    async def prism_evaluate_food_for_conditions(food_name: str, condition_codes: List[str]) -> str:
        """Evaluate local safety guardrails for a food against specified chronic diseases/allergies."""
        async with async_session_maker() as db:
            user = User(id=0, phone="mcp_anon", password_hash="x", gender=Gender.MALE, age=30, height=175, weight=70)
            conds = [
                HealthCondition(
                    user_id=0,
                    condition_type=ConditionType.CHRONIC,
                    condition_code=code,
                    title=code,
                    status=ConditionStatus.ACTIVE,
                )
                for code in condition_codes
            ]
            summary = await knowledge_svc.summarize_query_for_user(
                db, user=user, conditions=conds, query=food_name
            )
            return json.dumps(
                {
                    "fallback_status": summary.fallback_status.value,
                    "origin": summary.origin.value,
                    "markdown": knowledge_svc.render_local_markdown(summary),
                    "matched_food_codes": summary.matched_food_codes,
                    "matched_disease_codes": summary.matched_disease_codes,
                },
                ensure_ascii=False,
            )

    @mcp.tool()
    async def prism_calculate_portion(
        food_names: Optional[List[str]] = None,
        meal_slot: str = "下一餐",
        condition_codes: Optional[List[str]] = None,
    ) -> str:
        """Calculate exact gram portions constrained by metabolic calories/sodium/purine budgets."""
        async with async_session_maker() as db:
            user = User(id=0, phone="mcp_anon", password_hash="x", gender=Gender.MALE, age=30, height=175, weight=70)
            conds = [
                HealthCondition(
                    user_id=0,
                    condition_type=ConditionType.CHRONIC,
                    condition_code=code,
                    title=code,
                    status=ConditionStatus.ACTIVE,
                )
                for code in (condition_codes or [])
            ]
            res = await calculate_portion_plan(
                db, user=user, conditions=conds, food_names=food_names, meal_slot=meal_slot
            )
            return json.dumps(
                {"markdown": res["markdown"], "allocations": res.get("allocations", [])},
                ensure_ascii=False,
            )

    return mcp


if __name__ == "__main__":
    create_prism_mcp_server().run()
