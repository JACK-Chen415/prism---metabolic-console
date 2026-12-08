"""Built-in visualization tools and live intake context for AI chat."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.health_condition import HealthCondition
from app.models.knowledge import FallbackStatus, FoodItem, KnowledgeOrigin
from app.models.meal import Meal, MealType
from app.models.user import User
from app.services.knowledge.matcher import normalize_food_text
from app.services.target_service import calculate_daily_targets

MEAL_TYPE_LABELS = {
    MealType.BREAKFAST.value: "早餐",
    MealType.LUNCH.value: "午餐",
    MealType.DINNER.value: "晚餐",
    MealType.SNACK.value: "加餐",
}

CATALOG_TO_MEAL_CATEGORY = {
    "STAPLE": "STAPLE",
    "MEAT": "MEAT",
    "SEAFOOD": "MEAT",
    "EGG": "MEAT",
    "SOY": "MEAT",
    "DAIRY": "DRINK",
    "BEVERAGE": "DRINK",
    "VEG": "VEG",
    "FRUIT": "VEG",
    "FUNGI": "VEG",
    "SNACK": "SNACK",
    "NUT": "SNACK",
}

TOOL_IDS = {
    "today_metabolic",
    "trend_7d",
    "macro_ratio",
    "food_compare",
    "risk_ranking",
    "next_meal_plan",
}

TEXT_INTAKE_TOOL: Dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "draft_text_intake",
        "description": (
            "根据用户已吃喝的内容生成待确认的饮食草稿，不写入日志。仅在用户请求记录、"
            "主动告诉你自己实际吃喝了什么，或明确补充 Agent 正在追问的这顿饮食时调用。"
            "咨询可否、要不要、如何吃，请求推荐或计划，提到假设、未来、他人或未吃的餐食，均不调用。"
            "例如‘早餐可以不吃吗’、‘早餐吃两个鸡蛋够吗’直接回答，"
            "‘我早餐吃了两个鸡蛋’或‘帮我记一下午餐’可以调用。"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "continue_previous_draft": {
                    "type": "boolean",
                    "description": "仅当最新消息在回答上一条记餐追问时设为 true。新餐食设为 false。",
                },
            },
        },
    },
}

AGENT_TOOL_DEFINITIONS: List[Dict[str, Any]] = [
    TEXT_INTAKE_TOOL,
    {
        "type": "function",
        "function": {
            "name": "get_today_metabolic_dashboard",
            "description": "获取用户今日饮食已摄入与剩余热量、钠、嘌呤预算，并生成交互式今日代谢仪表盘图表。当用户询问今天吃了多少、还剩多少额度或查看今日代谢时调用。",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_7d_metabolic_trend",
            "description": "统计用户近7天热量、钠、嘌呤摄入时间序列，并生成可切换指标的7日趋势折线图。当用户询问最近一周/近7天/趋势波动时调用。",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_macro_and_fiber_ratio",
            "description": "按DRIs计算用户今日碳水化合物、蛋白质、脂肪供能比及膳食纤维达标情况，并生成环形结构图。",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "compare_foods",
            "description": "从本地158项权威食物库调取两种食物每100g可食部的热量、蛋白、脂肪、钠、嘌呤数据，并生成5维对比雷达图。",
            "parameters": {
                "type": "object",
                "properties": {
                    "food_a": {"type": "string", "description": "第一种食物中文名称"},
                    "food_b": {"type": "string", "description": "第二种食物中文名称"},
                },
                "required": ["food_a", "food_b"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_food_risk_ranking",
            "description": "生成本地158项食物库的高嘌呤预警、高钠警惕、高蛋白优选或高膳食纤维Top8排行榜。",
            "parameters": {
                "type": "object",
                "properties": {
                    "metric": {
                        "type": "string",
                        "enum": ["purine", "sodium", "protein", "fiber"],
                        "description": "排序维度：purine/sodium/protein/fiber",
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "plan_next_meal_and_risks",
            "description": "结合用户慢病/过敏档案、今日代谢剩余额度与本地安全食材库，分析今日饮食风险并给出下一餐具体搭配方案，同时附带今日代谢图表。",
            "parameters": {
                "type": "object",
                "properties": {
                    "meal_slot": {"type": "string", "description": "目标餐次，如 午餐/晚餐/加餐"}
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "lookup_food_nutrition",
            "description": "检索本地158项权威食物成分库中单个食物的每100g热量、宏量营养素、钠和嘌呤实测数据。",
            "parameters": {
                "type": "object",
                "properties": {
                    "food_name": {"type": "string", "description": "食物中文名称"}
                },
                "required": ["food_name"],
            },
        },
    },
]


def _agent_step(tool: str, label: str, detail: Optional[str] = None) -> Dict[str, Any]:
    step: Dict[str, Any] = {"tool": tool, "label": label, "status": "done"}
    if detail:
        step["detail"] = detail
    return step


def _enum_str(value: Any) -> str:
    return value.value if hasattr(value, "value") else str(value)


def _round1(value: Optional[float]) -> float:
    return round(float(value or 0), 1)


def _safe_pct(actual: float, target: float) -> float:
    if target <= 0:
        return 0.0
    return round((actual / target) * 100, 1)


async def build_today_intake_context(
    db: AsyncSession,
    user: User,
    conditions: Sequence[HealthCondition],
    target_date: Optional[date] = None,
) -> str:
    """Build a compact Chinese summary of today's logged meals and remaining metabolic budget."""
    day = target_date or date.today()
    targets = calculate_daily_targets(user, list(conditions))
    cal_target = float(targets.recommended_calorie_target or targets.calories or 0)
    sod_limit = float(targets.sodium or 2300)
    pur_limit = float(targets.purine or 600)

    result = await db.execute(
        select(Meal)
        .where(Meal.user_id == user.id, Meal.record_date == day)
        .order_by(Meal.id.asc())
    )
    meals = list(result.scalars().all())

    if not meals:
        return (
            f"用户今日（{day.isoformat()}）尚未记录任何餐食；"
            f"今日代谢额度剩余：热量 {round(cal_target)}kcal，钠 {round(sod_limit)}mg，嘌呤 {round(pur_limit)}mg。"
        )

    total_cal = sum(float(m.calories or 0) for m in meals)
    total_sod = sum(float(m.sodium or 0) for m in meals)
    total_pur = sum(float(m.purine or 0) for m in meals)
    total_pro = sum(float(m.protein or 0) for m in meals)
    total_carb = sum(float(m.carbs or 0) for m in meals)
    total_fat = sum(float(m.fat or 0) for m in meals)
    total_fib = sum(float(m.fiber or 0) for m in meals)

    items = [
        f"{MEAL_TYPE_LABELS.get(_enum_str(m.meal_type), '餐食')}·{m.name}({m.portion}, {round(m.calories or 0)}kcal)"
        for m in meals[:10]
    ]
    rem_cal = round(cal_target - total_cal) if cal_target > 0 else 0
    rem_sod = round(sod_limit - total_sod)
    rem_pur = round(pur_limit - total_pur)

    return (
        f"今日（{day.isoformat()}）已记录 {len(meals)} 笔饮食：{'、'.join(items)}。\n"
        f"- 累计摄入：热量 {round(total_cal)}/{round(cal_target)}kcal，"
        f"钠 {round(total_sod)}/{round(sod_limit)}mg，"
        f"嘌呤 {round(total_pur)}/{round(pur_limit)}mg，"
        f"蛋白 {_round1(total_pro)}g / 碳水 {_round1(total_carb)}g / 脂肪 {_round1(total_fat)}g / 纤维 {_round1(total_fib)}g。\n"
        f"- 剩余额度：热量 {rem_cal}kcal，钠 {rem_sod}mg，嘌呤 {rem_pur}mg。"
    )


def _tool_knowledge_payload(matched_food_codes: Optional[List[str]] = None, sources: Optional[List[str]] = None) -> Dict[str, Any]:
    citations = []
    for idx, title in enumerate(sources or []):
        citations.append(
            {
                "source_code": f"local_tool_{idx + 1}",
                "source_title": title,
                "issuing_body": "PRISM 本地营养与膳食数据库",
                "source_year": 2025,
                "source_version": "6th Ed.",
                "source_tier": "TIER_1",
                "source_type": "GUIDELINE",
                "localization": "CN",
                "section_ref": "per 100g 可食部",
                "is_primary": idx == 0,
            }
        )
    return {
        "origin": KnowledgeOrigin.LOCAL_KNOWLEDGE.value,
        "fallback_status": FallbackStatus.LOCAL_COMPLETE.value,
        "matched_disease_codes": [],
        "matched_food_codes": matched_food_codes or [],
        "citations": citations,
        "unmapped_conditions": [],
        "called_cloud": False,
        "cloud_call_reason": None,
        "cloud_blocked_reason": "内置本地权威数据分析工具直出，无需调用云端。",
    }


async def _run_today_metabolic(
    db: AsyncSession,
    user: User,
    conditions: Sequence[HealthCondition],
) -> Dict[str, Any]:
    today = date.today()
    targets = calculate_daily_targets(user, list(conditions))
    cal_target = float(targets.recommended_calorie_target or targets.calories or 2000)
    sod_limit = float(targets.sodium or 2300)
    pur_limit = float(targets.purine or 600)

    meals = list(
        (
            await db.execute(
                select(Meal).where(Meal.user_id == user.id, Meal.record_date == today).order_by(Meal.id.asc())
            )
        )
        .scalars()
        .all()
    )

    total_cal = round(sum(float(m.calories or 0) for m in meals))
    total_sod = round(sum(float(m.sodium or 0) for m in meals))
    total_pur = round(sum(float(m.purine or 0) for m in meals))

    by_type: Dict[str, Dict[str, float]] = defaultdict(lambda: {"calories": 0.0, "sodium": 0.0, "purine": 0.0, "count": 0})
    for m in meals:
        key = _enum_str(m.meal_type)
        by_type[key]["calories"] += float(m.calories or 0)
        by_type[key]["sodium"] += float(m.sodium or 0)
        by_type[key]["purine"] += float(m.purine or 0)
        by_type[key]["count"] += 1

    meal_breakdown = []
    for key in (MealType.BREAKFAST.value, MealType.LUNCH.value, MealType.DINNER.value, MealType.SNACK.value):
        bucket = by_type.get(key)
        cal_val = round(bucket["calories"]) if bucket else 0
        meal_breakdown.append(
            {
                "meal_type": key,
                "label": MEAL_TYPE_LABELS[key],
                "calories": cal_val,
                "sodium": round(bucket["sodium"]) if bucket else 0,
                "purine": round(bucket["purine"]) if bucket else 0,
                "count": int(bucket["count"]) if bucket else 0,
                "share_pct": round((cal_val / total_cal) * 100, 1) if total_cal > 0 else 0.0,
            }
        )

    rem_cal = round(cal_target - total_cal)
    rem_sod = round(sod_limit - total_sod)
    rem_pur = round(pur_limit - total_pur)

    if not meals:
        summary = "今日暂未记录餐食，热量、钠与嘌呤额度均保持满额状态，可点下方记录或对话录入第一餐。"
    else:
        alerts = []
        if total_cal > cal_target:
            alerts.append(f"热量超出目标 {abs(rem_cal)} kcal")
        if total_sod > sod_limit:
            alerts.append(f"钠超出上限 {abs(rem_sod)} mg")
        if total_pur > pur_limit:
            alerts.append(f"嘌呤超出上限 {abs(rem_pur)} mg")
        summary = (
            f"注意：{'、'.join(alerts)}，下一餐建议选择低钠清淡蔬果与低嘌呤蛋白。"
            if alerts
            else f"今日已记录 {len(meals)} 笔饮食，剩余热量 {rem_cal} kcal、钠 {rem_sod} mg、嘌呤 {rem_pur} mg，整体节奏平稳。"
        )

    chart = {
        "chart_type": "today_metabolic",
        "title": "今日代谢仪表盘",
        "subtitle": f"{today.isoformat()} · 共 {len(meals)} 笔记录",
        "metrics": [
            {
                "key": "calories",
                "label": "能量",
                "unit": "kcal",
                "consumed": total_cal,
                "target": round(cal_target),
                "remaining": rem_cal,
                "percent": _safe_pct(total_cal, cal_target),
                "exceeded": total_cal > cal_target,
                "color": "#d9a441",
            },
            {
                "key": "sodium",
                "label": "钠",
                "unit": "mg",
                "consumed": total_sod,
                "target": round(sod_limit),
                "remaining": rem_sod,
                "percent": _safe_pct(total_sod, sod_limit),
                "exceeded": total_sod > sod_limit,
                "color": "#11c4d4",
            },
            {
                "key": "purine",
                "label": "嘌呤",
                "unit": "mg",
                "consumed": total_pur,
                "target": round(pur_limit),
                "remaining": rem_pur,
                "percent": _safe_pct(total_pur, pur_limit),
                "exceeded": total_pur > pur_limit,
                "color": "#9d4edd",
            },
        ],
        "meal_breakdown": meal_breakdown,
        "summary": summary,
    }

    return {
        "user_prompt": "帮我查看今日代谢仪表盘",
        "markdown": f"已汇总今日（**{today.isoformat()}**）的饮食记录与个人每日代谢上限：\n\n- {summary}",
        "chart": chart,
        "knowledge": _tool_knowledge_payload(sources=["PRISM 个人代谢目标计算模型（Mifflin-St Jeor + 慢病约束）"]),
        "agent_steps": [
            _agent_step("get_today_metabolic_dashboard", "今日代谢余额与限额核算", f"{len(meals)} 笔记录")
        ],
    }


async def _run_trend_7d(
    db: AsyncSession,
    user: User,
    conditions: Sequence[HealthCondition],
) -> Dict[str, Any]:
    today = date.today()
    start_day = today - timedelta(days=6)
    targets = calculate_daily_targets(user, list(conditions))
    cal_target = round(targets.recommended_calorie_target or targets.calories or 2000)
    sod_limit = round(targets.sodium or 2300)
    pur_limit = round(targets.purine or 600)

    meals = list(
        (
            await db.execute(
                select(Meal).where(
                    Meal.user_id == user.id,
                    Meal.record_date >= start_day,
                    Meal.record_date <= today,
                )
            )
        )
        .scalars()
        .all()
    )

    by_day: Dict[date, Dict[str, float]] = defaultdict(lambda: {"calories": 0.0, "sodium": 0.0, "purine": 0.0, "count": 0})
    for m in meals:
        by_day[m.record_date]["calories"] += float(m.calories or 0)
        by_day[m.record_date]["sodium"] += float(m.sodium or 0)
        by_day[m.record_date]["purine"] += float(m.purine or 0)
        by_day[m.record_date]["count"] += 1

    points = []
    active_days = 0
    for offset in range(7):
        day = start_day + timedelta(days=offset)
        bucket = by_day.get(day)
        count = int(bucket["count"]) if bucket else 0
        if count > 0:
            active_days += 1
        points.append(
            {
                "date": day.isoformat(),
                "label": f"{day.month}/{day.day}",
                "calories": round(bucket["calories"]) if bucket else 0,
                "sodium": round(bucket["sodium"]) if bucket else 0,
                "purine": round(bucket["purine"]) if bucket else 0,
                "meal_count": count,
            }
        )

    avg_cal = round(sum(p["calories"] for p in points) / active_days) if active_days > 0 else 0
    avg_sod = round(sum(p["sodium"] for p in points) / active_days) if active_days > 0 else 0
    avg_pur = round(sum(p["purine"] for p in points) / active_days) if active_days > 0 else 0

    summary = (
        "最近 7 天暂无饮食记录；开始记餐后，这里会自动绘出热量、钠与嘌呤的连续波动曲线。"
        if active_days == 0
        else f"近 7 天共记录 {active_days} 天饮食：日均热量 {avg_cal} kcal（目标 {cal_target}），日均钠 {avg_sod} mg，日均嘌呤 {avg_pur} mg。"
    )

    chart = {
        "chart_type": "trend_7d",
        "title": "近 7 天代谢趋势",
        "subtitle": f"{start_day.strftime('%m/%d')} – {today.strftime('%m/%d')} · 点击卡片胶囊切换指标",
        "active_days": active_days,
        "targets": {
            "calories": cal_target,
            "sodium": sod_limit,
            "purine": pur_limit,
        },
        "points": points,
        "summary": summary,
    }

    return {
        "user_prompt": "画出我近 7 天的代谢趋势图",
        "markdown": f"已拉取最近 7 天（**{start_day.isoformat()}** 至 **{today.isoformat()}**）的饮食记录序列：\n\n- {summary}",
        "chart": chart,
        "knowledge": _tool_knowledge_payload(sources=["PRISM 个人饮食日志时序统计"]),
        "agent_steps": [
            _agent_step("get_7d_metabolic_trend", "近 7 天时序代谢曲线统计", f"活跃 {active_days} 天")
        ],
    }


async def _run_macro_ratio(
    db: AsyncSession,
    user: User,
) -> Dict[str, Any]:
    today = date.today()
    meals = list(
        (
            await db.execute(
                select(Meal).where(Meal.user_id == user.id, Meal.record_date == today)
            )
        )
        .scalars()
        .all()
    )

    protein_g = _round1(sum(float(m.protein or 0) for m in meals))
    carbs_g = _round1(sum(float(m.carbs or 0) for m in meals))
    fat_g = _round1(sum(float(m.fat or 0) for m in meals))
    fiber_g = _round1(sum(float(m.fiber or 0) for m in meals))

    protein_kcal = round(protein_g * 4)
    carbs_kcal = round(carbs_g * 4)
    fat_kcal = round(fat_g * 9)
    macro_kcal_total = protein_kcal + carbs_kcal + fat_kcal

    def _status(pct: float, low: float, high: float) -> str:
        if macro_kcal_total <= 0:
            return "待记录"
        if pct < low:
            return "偏低"
        if pct > high:
            return "偏高"
        return "适中"

    pro_pct = round((protein_kcal / macro_kcal_total) * 100, 1) if macro_kcal_total > 0 else 0.0
    carb_pct = round((carbs_kcal / macro_kcal_total) * 100, 1) if macro_kcal_total > 0 else 0.0
    fat_pct = round((fat_kcal / macro_kcal_total) * 100, 1) if macro_kcal_total > 0 else 0.0

    fiber_target = 25.0
    if macro_kcal_total <= 0:
        summary = "今日暂未记录含蛋白/碳水/脂肪的详细营养数据；写入带明细的食物后可查看供能比结构。"
    else:
        summary = (
            f"今日三大营养素折算总能量 {macro_kcal_total} kcal：碳水 {carb_pct}%（{_status(carb_pct, 50, 65)}）、"
            f"蛋白质 {pro_pct}%（{_status(pro_pct, 10, 15)}）、脂肪 {fat_pct}%（{_status(fat_pct, 20, 30)}）；"
            f"膳食纤维已摄入 {fiber_g}g / 建议 {int(fiber_target)}g。"
        )

    chart = {
        "chart_type": "macro_ratio",
        "title": "三大营养素供能比与纤维评估",
        "subtitle": "对照《中国居民膳食营养素参考摄入量 (DRIs)》",
        "total_macro_kcal": macro_kcal_total,
        "segments": [
            {
                "key": "carbs",
                "label": "碳水化合物",
                "grams": carbs_g,
                "kcal": carbs_kcal,
                "percent": carb_pct,
                "recommended_range": "50%–65%",
                "status": _status(carb_pct, 50, 65),
                "color": "#11c4d4",
            },
            {
                "key": "protein",
                "label": "蛋白质",
                "grams": protein_g,
                "kcal": protein_kcal,
                "percent": pro_pct,
                "recommended_range": "10%–15%",
                "status": _status(pro_pct, 10, 15),
                "color": "#d9a441",
            },
            {
                "key": "fat",
                "label": "脂肪",
                "grams": fat_g,
                "kcal": fat_kcal,
                "percent": fat_pct,
                "recommended_range": "20%–30%",
                "status": _status(fat_pct, 20, 30),
                "color": "#9d4edd",
            },
        ],
        "fiber": {
            "grams": fiber_g,
            "target": fiber_target,
            "percent": _safe_pct(fiber_g, fiber_target),
        },
        "summary": summary,
    }

    return {
        "user_prompt": "分析我今日三大营养素供能比",
        "markdown": f"已按 Atwater 能量换算系数（碳水/蛋白 4 kcal/g，脂肪 9 kcal/g）统计今日宏量配比：\n\n- {summary}",
        "chart": chart,
        "knowledge": _tool_knowledge_payload(sources=["《中国居民膳食营养素参考摄入量 (DRIs)》"]),
        "agent_steps": [
            _agent_step("get_macro_and_fiber_ratio", "三大营养素供能比评估", f"{macro_kcal_total} kcal")
        ],
    }


def _food_to_compare_payload(food: FoodItem) -> Dict[str, Any]:
    return {
        "food_code": food.food_code,
        "name_zh": food.name_zh,
        "category": food.category,
        "meal_category": CATALOG_TO_MEAL_CATEGORY.get(food.category, "STAPLE"),
        "nutrition_source": food.nutrition_source or "PRISM 核心规则食物库",
        "calories": food.calories_per_100g,
        "protein": food.protein_per_100g,
        "carbs": food.carbs_per_100g,
        "fat": food.fat_per_100g,
        "fiber": food.fiber_per_100g,
        "sodium": food.sodium_per_100g,
        "purine": food.purine_per_100g,
    }


async def _find_best_food_by_token(db: AsyncSession, token: str) -> Optional[FoodItem]:
    norm = normalize_food_text(token)
    if not norm:
        return None
    foods = list(
        (await db.execute(select(FoodItem).where(FoodItem.is_enabled.is_(True)))).scalars().all()
    )
    for f in foods:
        if normalize_food_text(f.food_code) == norm or normalize_food_text(f.name_zh) == norm:
            return f
    for f in foods:
        if norm in [normalize_food_text(a) for a in (f.aliases_json or [])]:
            return f
    for f in foods:
        cands = [f.name_zh, *(f.aliases_json or [])]
        if any(norm in normalize_food_text(c) for c in cands):
            return f
    return None


async def _run_food_compare(
    db: AsyncSession,
    params: Dict[str, Any],
) -> Dict[str, Any]:
    foods_list = list(
        (await db.execute(select(FoodItem).where(FoodItem.is_enabled.is_(True)).order_by(FoodItem.id.asc())))
        .scalars()
        .all()
    )
    by_code = {f.food_code: f for f in foods_list}

    selected: List[FoodItem] = []
    for code in params.get("food_codes") or []:
        if code in by_code and by_code[code] not in selected:
            selected.append(by_code[code])

    for name in params.get("food_names") or []:
        if len(selected) >= 2:
            break
        hit = await _find_best_food_by_token(db, str(name))
        if hit and hit not in selected:
            selected.append(hit)

    if len(selected) < 2:
        for fallback_code in ("chicken_breast", "pork_belly", "chicken_egg", "salted_duck_egg", "white_rice", "brown_rice"):
            item = by_code.get(fallback_code)
            if item and item not in selected:
                selected.append(item)
            if len(selected) >= 2:
                break

    if len(selected) < 2:
        selected = foods_list[:2]

    left, right = selected[0], selected[1]
    left_p = _food_to_compare_payload(left)
    right_p = _food_to_compare_payload(right)

    dims = [
        ("calories", "热量", "kcal", "lower"),
        ("protein", "蛋白质", "g", "higher"),
        ("fat", "脂肪", "g", "lower"),
        ("sodium", "钠", "mg", "lower"),
        ("purine", "嘌呤", "mg", "lower"),
    ]
    dimensions = []
    wins: List[str] = []
    for key, label, unit, prefer in dims:
        lv = left_p[key]
        rv = right_p[key]
        max_val = max(float(lv or 0), float(rv or 0), 1.0)
        winner = "tie"
        if lv is not None and rv is not None and lv != rv:
            if prefer == "higher":
                winner = "left" if lv > rv else "right"
            else:
                winner = "left" if lv < rv else "right"
        if winner == "left":
            wins.append(f"{left.name_zh}{'更低' if prefer == 'lower' else '更高'}{label}")
        elif winner == "right":
            wins.append(f"{right.name_zh}{'更低' if prefer == 'lower' else '更高'}{label}")
        dimensions.append(
            {
                "key": key,
                "label": label,
                "unit": unit,
                "prefer": prefer,
                "left_value": lv,
                "right_value": rv,
                "left_norm": round((float(lv or 0) / max_val) * 100, 1) if lv is not None else 0.0,
                "right_norm": round((float(rv or 0) / max_val) * 100, 1) if rv is not None else 0.0,
                "winner": winner,
            }
        )

    summary = (
        f"每 100 克可食部对比：{'；'.join(wins[:4])}。"
        if wins
        else f"已载入 {left.name_zh} 与 {right.name_zh} 的每 100 克营养对比。"
    )

    chart = {
        "chart_type": "food_compare",
        "title": f"{left.name_zh} vs {right.name_zh}",
        "subtitle": "每 100 克可食部营养雷达与对比",
        "left": left_p,
        "right": right_p,
        "dimensions": dimensions,
        "summary": summary,
    }

    sources = [s for s in [left_p["nutrition_source"], right_p["nutrition_source"]] if s]
    return {
        "user_prompt": f"对比「{left.name_zh}」和「{right.name_zh}」的营养成分",
        "markdown": f"已从权威食物库调取 **{left.name_zh}** 与 **{right.name_zh}**（每 100g 可食部）的实测成分对比：\n\n- {summary}",
        "chart": chart,
        "knowledge": _tool_knowledge_payload(
            matched_food_codes=[left.food_code, right.food_code],
            sources=list(dict.fromkeys(sources)),
        ),
        "agent_steps": [
            _agent_step("compare_foods", "权威食材 5 维对比分析", f"{left.name_zh} vs {right.name_zh}")
        ],
    }


async def _run_risk_ranking(db: AsyncSession, params: Dict[str, Any]) -> Dict[str, Any]:
    foods = list(
        (await db.execute(select(FoodItem).where(FoodItem.is_enabled.is_(True)))).scalars().all()
    )
    default_metric = str(params.get("metric") or "purine")
    if default_metric not in {"purine", "sodium", "protein", "fiber"}:
        default_metric = "purine"

    def _top(attr: str) -> List[Dict[str, Any]]:
        valid = [f for f in foods if getattr(f, attr) is not None and float(getattr(f, attr)) > 0]
        top_items = sorted(valid, key=lambda f: float(getattr(f, attr)), reverse=True)[:8]
        max_v = float(getattr(top_items[0], attr)) if top_items else 1.0
        return [
            {
                "food_code": f.food_code,
                "name_zh": f.name_zh,
                "category": f.category,
                "value": getattr(f, attr),
                "percent": round((float(getattr(f, attr)) / max_v) * 100, 1) if max_v > 0 else 0.0,
                "nutrition_source": f.nutrition_source or "PRISM 核心规则食物库",
            }
            for f in top_items
        ]

    rankings = {
        "purine": {
            "label": "高嘌呤预警",
            "unit": "mg/100g",
            "tone": "warning",
            "color": "#9d4edd",
            "items": _top("purine_per_100g"),
        },
        "sodium": {
            "label": "高钠警惕",
            "unit": "mg/100g",
            "tone": "alert",
            "color": "#fa5c38",
            "items": _top("sodium_per_100g"),
        },
        "protein": {
            "label": "高蛋白优选",
            "unit": "g/100g",
            "tone": "positive",
            "color": "#11c4d4",
            "items": _top("protein_per_100g"),
        },
        "fiber": {
            "label": "高膳食纤维",
            "unit": "g/100g",
            "tone": "fiber",
            "color": "#10b981",
            "items": _top("fiber_per_100g"),
        },
    }

    summary = f"已检索本地权威库共 {len(foods)} 项食物，按每 100g 可食部生成「高嘌呤 / 高钠 / 高蛋白 / 高纤维」Top 8 榜单，点击任意食物可直接向 AI 追问。"

    chart = {
        "chart_type": "risk_ranking",
        "title": "权威食物营养红黑榜",
        "subtitle": f"基于本地 {len(foods)} 项实测成分（每 100g）· 点击食物可追问",
        "default_metric": default_metric,
        "rankings": rankings,
        "summary": summary,
    }

    return {
        "user_prompt": "展示食物营养红黑榜（高嘌呤 / 高钠 / 高蛋白 / 高纤维）",
        "markdown": f"已根据本地食物成分库生成的四维排行榜：\n\n- {summary}",
        "chart": chart,
        "knowledge": _tool_knowledge_payload(
            sources=[
                "《中国食物成分表标准版（第6版）》",
                "USDA & ODS-NIH Purine Database Release 2 (2025)",
            ]
        ),
        "agent_steps": [
            _agent_step("get_food_risk_ranking", "食物营养红黑榜检索", rankings[default_metric]["label"])
        ],
    }


def _condition_label(cond: HealthCondition) -> str:
    return str(getattr(cond, "title", None) or getattr(cond, "condition_name", None) or "").strip()


def _has_condition(conditions: Sequence[HealthCondition], keywords: tuple[str, ...]) -> bool:
    for cond in conditions:
        code = str(getattr(cond, "condition_code", "") or "").lower()
        name = _condition_label(cond).lower()
        if any(k in code or k in name for k in keywords):
            return True
    return False


def _allergy_tokens(conditions: Sequence[HealthCondition]) -> List[str]:
    tokens: List[str] = []
    for cond in conditions:
        ctype = _enum_str(getattr(cond, "condition_type", "")).upper()
        name = _condition_label(cond)
        if ctype == "ALLERGY" and name:
            cleaned = normalize_food_text(name.replace("过敏", ""))
            if cleaned:
                tokens.append(cleaned)
    return tokens


async def _run_next_meal_plan(
    db: AsyncSession,
    user: User,
    conditions: Sequence[HealthCondition],
    params: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    dashboard = await _run_today_metabolic(db, user, conditions)
    metrics = dashboard["chart"]["metrics"]
    cal_m, sod_m, pur_m = metrics[0], metrics[1], metrics[2]

    is_gout = _has_condition(conditions, ("gout", "痛风", "高尿酸"))
    is_htn = _has_condition(conditions, ("hypertension", "高血压", "血压"))
    is_dm = _has_condition(conditions, ("diabetes", "糖尿病", "血糖"))
    allergy_toks = _allergy_tokens(conditions)

    foods = list(
        (await db.execute(select(FoodItem).where(FoodItem.is_enabled.is_(True)).order_by(FoodItem.id.asc())))
        .scalars()
        .all()
    )

    def _is_safe(food: FoodItem) -> bool:
        if allergy_toks:
            texts = [normalize_food_text(food.name_zh), *(normalize_food_text(a) for a in (food.aliases_json or []))]
            if any(tok in t for tok in allergy_toks for t in texts if t):
                return False
        if is_gout and food.purine_per_100g is not None and float(food.purine_per_100g) > 100:
            return False
        if is_htn and food.sodium_per_100g is not None and float(food.sodium_per_100g) > 300:
            return False
        if is_dm and food.category in {"SNACK", "BEVERAGE"}:
            return False
        if float(food.sodium_per_100g or 0) > 450:
            return False
        return True

    safe_foods = [f for f in foods if _is_safe(f)]
    staples = [f for f in safe_foods if f.category == "STAPLE"]
    proteins = sorted(
        [f for f in safe_foods if f.category in {"MEAT", "SEAFOOD", "EGG", "SOY", "DAIRY"}],
        key=lambda f: (float(f.purine_per_100g or 0), float(f.sodium_per_100g or 0), -float(f.protein_per_100g or 0)),
    )
    veggies = sorted(
        [f for f in safe_foods if f.category in {"VEG", "FUNGI"}],
        key=lambda f: -float(f.fiber_per_100g or 0),
    )

    picks: List[tuple[str, FoodItem]] = []
    if staples:
        pref_staple = next((s for s in staples if "糙米" in s.name_zh or "燕麦" in s.name_zh), staples[0])
        picks.append(("优质主食", pref_staple))
    if proteins:
        picks.append(("安全蛋白", proteins[0]))
    if veggies:
        picks.append(("高纤蔬菜", veggies[0]))

    meal_slot = str((params or {}).get("meal_slot") or "下一餐").strip() or "下一餐"
    cond_names = [_condition_label(c) for c in conditions if _condition_label(c)]
    cond_summary = "、".join(cond_names) if cond_names else "常规控钠控嘌呤标准"

    risk_lines = []
    if cal_m["exceeded"]:
        risk_lines.append(f"- **能量预警**：今日已超标 {abs(cal_m['remaining'])} kcal，{meal_slot}建议以清蒸/水煮低脂搭配为主。")
    else:
        risk_lines.append(f"- **能量余额**：剩余 **{cal_m['remaining']} kcal**（已摄入 {cal_m['consumed']} / {cal_m['target']} kcal）。")
    if sod_m["exceeded"]:
        risk_lines.append(f"- **控钠预警**：今日钠已超限 {abs(sod_m['remaining'])} mg，{meal_slot}务必免酱料、不喝汤汁。")
    else:
        risk_lines.append(f"- **钠余额**：剩余 **{sod_m['remaining']} mg**（上限 {sod_m['target']} mg）。")
    if pur_m["exceeded"]:
        risk_lines.append(f"- **嘌呤预警**：今日嘌呤已超限 {abs(pur_m['remaining'])} mg，{meal_slot}避开海鲜、内脏及浓肉汤。")
    else:
        risk_lines.append(f"- **嘌呤余额**：剩余 **{pur_m['remaining']} mg**（上限 {pur_m['target']} mg）。")

    pick_lines = []
    matched_codes: List[str] = []
    for role_label, item in picks:
        matched_codes.append(item.food_code)
        cal_v = f"{round(item.calories_per_100g)} kcal" if item.calories_per_100g is not None else "未知"
        pro_v = f"{_round1(item.protein_per_100g)}g 蛋白" if item.protein_per_100g is not None else ""
        sod_v = f"{_round1(item.sodium_per_100g)}mg 钠" if item.sodium_per_100g is not None else ""
        pur_v = f"{_round1(item.purine_per_100g)}mg 嘌呤" if item.purine_per_100g is not None else "嘌呤未检出/较低"
        detail = " · ".join(part for part in (cal_v, pro_v, sod_v, pur_v) if part)
        pick_lines.append(f"- **{role_label} · {item.name_zh}**（每 100g）：{detail}")

    if not pick_lines:
        pick_lines.append("- 当前按清淡少油少盐原则搭配：全谷物主食 100–150g + 鸡蛋/低脂乳制品 1 份 + 绿叶蔬菜 200g。")

    principle_notes = []
    if is_gout:
        principle_notes.append("高尿酸/痛风：优先蛋奶、浅色蔬菜与足量饮水，避开沙丁鱼、动物内脏与酒精。")
    if is_htn:
        principle_notes.append("高血压：烹调少盐控酱油，避开咸鸭蛋、加工香肠等隐形高钠食物。")
    if is_dm:
        principle_notes.append("血糖管理：先吃蔬菜与蛋白，再吃粗细搭配主食，减缓餐后血糖波动。")
    if not principle_notes:
        principle_notes.append("通用原则：清蒸水煮少油盐，优先原型食材，保证蔬菜与优质蛋白占比。")

    markdown = "\n".join(
        [
            f"### 今日代谢风险复盘与{meal_slot}安全配餐（档案：{cond_summary}）",
            "",
            "**1. 实时风险与余额评估**",
            *risk_lines,
            "",
            f"**2. {meal_slot}安全食材库推荐**",
            *pick_lines,
            "",
            "**3. 执行原则**",
            *[f"- {note}" for note in principle_notes],
        ]
    )

    return {
        "user_prompt": f"帮我复盘今天的代谢余额和饮食风险，{meal_slot}怎么吃？",
        "markdown": markdown,
        "chart": dashboard["chart"],
        "knowledge": _tool_knowledge_payload(
            matched_food_codes=matched_codes,
            sources=[
                "《中国食物成分表标准版（第6版）》",
                "PRISM 慢病约束与个人代谢目标引擎",
            ],
        ),
        "agent_steps": [
            _agent_step("check_clinical_guardrail", "慢病与过敏档案核验", cond_summary),
            _agent_step("get_today_metabolic_dashboard", "今日代谢余额计算", f"余 {cal_m['remaining']} kcal"),
            _agent_step("plan_next_meal_and_risks", "安全食材库智能配餐", f"筛出 {len(safe_foods)} 项安全食材"),
        ],
    }


async def _run_single_food_lookup(db: AsyncSession, food_or_name: Any) -> Optional[Dict[str, Any]]:
    food = food_or_name if isinstance(food_or_name, FoodItem) else await _find_best_food_by_token(db, str(food_or_name or ""))
    if food is None:
        return None

    source = food.nutrition_source or "PRISM 核心规则食物库"
    cal = f"{food.calories_per_100g} 千卡" if food.calories_per_100g is not None else "未知"
    pro = f"{food.protein_per_100g} g" if food.protein_per_100g is not None else "未知"
    carb = f"{food.carbs_per_100g} g" if food.carbs_per_100g is not None else "未知"
    fat = f"{food.fat_per_100g} g" if food.fat_per_100g is not None else "未知"
    fib = f"{food.fiber_per_100g} g" if food.fiber_per_100g is not None else "未知"
    sod = f"{food.sodium_per_100g} mg" if food.sodium_per_100g is not None else "未知"
    pur = f"{food.purine_per_100g} mg" if food.purine_per_100g is not None else "未知"

    markdown = "\n".join(
        [
            f"### {food.name_zh}（每 100 克可食部）",
            "",
            "| 营养指标 | 实测含量 |",
            "| --- | --- |",
            f"| 能量 | **{cal}** |",
            f"| 蛋白质 | {pro} |",
            f"| 碳水化合物 | {carb} |",
            f"| 脂肪 | {fat} |",
            f"| 膳食纤维 | {fib} |",
            f"| 钠 | {sod} |",
            f"| 嘌呤 | {pur} |",
            "",
            f"数据来源：{source}",
        ]
    )
    return {
        "user_prompt": f"查询{food.name_zh}营养成分",
        "markdown": markdown,
        "chart": None,
        "knowledge": _tool_knowledge_payload(
            matched_food_codes=[food.food_code],
            sources=[source],
        ),
        "agent_steps": [
            _agent_step("lookup_food_nutrition", "158 项权威食物成分检索", food.name_zh)
        ],
    }


async def execute_agent_tool_call(
    db: AsyncSession,
    *,
    user: User,
    conditions: Sequence[HealthCondition],
    tool_name: str,
    arguments: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Execute a function tool selected autonomously by the Agent."""
    args = arguments or {}
    if tool_name == "get_today_metabolic_dashboard":
        return await _run_today_metabolic(db, user, conditions)
    if tool_name == "get_7d_metabolic_trend":
        return await _run_trend_7d(db, user, conditions)
    if tool_name == "get_macro_and_fiber_ratio":
        return await _run_macro_ratio(db, user)
    if tool_name == "compare_foods":
        food_names = [v for v in (args.get("food_a"), args.get("food_b")) if v]
        return await _run_food_compare(db, {"food_names": food_names, "food_codes": args.get("food_codes")})
    if tool_name == "get_food_risk_ranking":
        return await _run_risk_ranking(db, {"metric": args.get("metric") or "purine"})
    if tool_name == "plan_next_meal_and_risks":
        return await _run_next_meal_plan(db, user, conditions, args)
    if tool_name == "lookup_food_nutrition":
        return await _run_single_food_lookup(db, args.get("food_name") or "")
    return None


async def run_chat_visualization_tool(
    db: AsyncSession,
    *,
    user: User,
    conditions: Sequence[HealthCondition],
    tool_id: str,
    params: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Execute one of the built-in interactive chart tools against live DB data."""
    if tool_id not in TOOL_IDS:
        raise ValueError(f"未知图表工具: {tool_id}")
    payload_params = params or {}
    if tool_id == "today_metabolic":
        return await _run_today_metabolic(db, user, conditions)
    if tool_id == "trend_7d":
        return await _run_trend_7d(db, user, conditions)
    if tool_id == "macro_ratio":
        return await _run_macro_ratio(db, user)
    if tool_id == "food_compare":
        return await _run_food_compare(db, payload_params)
    if tool_id == "next_meal_plan":
        return await _run_next_meal_plan(db, user, conditions, payload_params)
    return await _run_risk_ranking(db, payload_params)


def _match_longest_non_overlapping_foods(all_foods: Sequence[FoodItem], query: str) -> List[FoodItem]:
    norm_query = normalize_food_text(query)
    if not norm_query:
        return []

    spans: List[tuple[int, int, int, FoodItem]] = []
    for food in all_foods:
        candidates = [food.name_zh, *(food.aliases_json or [])]
        for cand in candidates:
            norm_cand = normalize_food_text(cand)
            if not norm_cand:
                continue
            start = norm_query.find(norm_cand)
            if start >= 0:
                spans.append((len(norm_cand), start, start + len(norm_cand), food))

    spans.sort(key=lambda item: (-item[0], item[1]))
    chosen: List[FoodItem] = []
    chosen_codes: set[str] = set()
    occupied: List[tuple[int, int]] = []
    for _length, start, end, food in spans:
        if food.food_code in chosen_codes:
            continue
        if any(not (end <= s or start >= e) for s, e in occupied):
            continue
        occupied.append((start, end))
        chosen_codes.add(food.food_code)
        chosen.append(food)
    return chosen


async def detect_local_chart_or_food_intent(
    db: AsyncSession,
    *,
    user: User,
    conditions: Sequence[HealthCondition],
    query: str,
    allow_food_card_fallback: bool,
) -> Optional[Dict[str, Any]]:
    """Detect diet-management tool intents and select the right Agent tool."""
    text = (query or "").strip()
    if not text:
        return None
    norm = normalize_food_text(text)

    all_foods = list(
        (await db.execute(select(FoodItem).where(FoodItem.is_enabled.is_(True)))).scalars().all()
    )
    matched_foods = _match_longest_non_overlapping_foods(all_foods, text)

    # 1. Food comparison between >= 2 matched foods -> 5-axis radar + bars
    compare_kw = any(k in norm for k in ("对比", "比较", "pk", "vs", "哪个更", "区别", "差异", "选哪个", "还是", "好还是", "谁更"))
    if compare_kw and len(matched_foods) >= 2:
        return await _run_food_compare(
            db, {"food_codes": [matched_foods[0].food_code, matched_foods[1].food_code]}
        )

    # 2. 7-day trend chart
    if any(k in norm for k in ("7天", "七天", "近一周", "本周", "这周", "趋势图", "变化曲线", "趋势", "波动")):
        return await _run_trend_7d(db, user, conditions)

    # 3. Macro ratio / energy breakdown chart
    if any(k in norm for k in ("供能比", "营养素比例", "三大营养素", "宏量", "纤维达标", "营养结构", "碳水蛋白脂肪", "吃得均衡")):
        return await _run_macro_ratio(db, user)

    # 4. Food risk ranking chart
    if any(
        k in norm
        for k in (
            "红黑榜",
            "排行榜",
            "榜单",
            "高嘌呤排行",
            "高钠排行",
            "高蛋白排行",
            "高纤维排行",
            "哪些食物高嘌呤",
            "什么高嘌呤",
            "哪些食物高钠",
            "什么高钠",
            "高蛋白食物",
            "高纤维食物",
            "补蛋白吃什么",
            "补纤维吃什么",
        )
    ):
        metric = "purine"
        if "高钠" in norm:
            metric = "sodium"
        elif "高蛋白" in norm or "蛋白" in norm:
            metric = "protein"
        elif "高纤维" in norm or "膳食纤维" in norm or "纤维" in norm:
            metric = "fiber"
        return await _run_risk_ranking(db, {"metric": metric})

    # 5. Today metabolic review / risk & next meal plan
    if any(
        k in norm
        for k in (
            "今日代谢",
            "代谢仪表盘",
            "代谢体检",
            "额度图",
            "今天摄入",
            "今天吃了多少",
            "还剩多少额度",
            "今日余额",
            "代谢余额",
            "今日复盘",
            "今日风险",
        )
    ):
        if any(k in norm for k in ("风险", "复盘", "下一餐", "怎么吃", "建议", "原则", "搭配")):
            return await _run_next_meal_plan(db, user, conditions, {"meal_slot": "下一餐"})
        return await _run_today_metabolic(db, user, conditions)

    # 6. Offline / no-cloud fallback: meal planning & single food lookup
    if allow_food_card_fallback and all_foods:
        if any(
            k in norm
            for k in (
                "下一餐",
                "晚餐",
                "晚饭",
                "午餐",
                "午饭",
                "早餐",
                "早饭",
                "三餐",
                "怎么搭配",
                "吃什么",
                "推荐吃",
            )
        ):
            slot = "下一餐"
            for candidate in ("早餐", "午餐", "晚餐", "加餐"):
                if candidate in norm or candidate.replace("餐", "饭") in norm:
                    slot = candidate
                    break
            return await _run_next_meal_plan(db, user, conditions, {"meal_slot": slot})

        if len(matched_foods) == 1:
            return await _run_single_food_lookup(db, matched_foods[0])

    return None
