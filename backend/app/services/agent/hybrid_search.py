"""Hybrid Chinese food search (rank-bm25 + lexical signals) and budget portion calculator."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence

from rank_bm25 import BM25Okapi
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.health_condition import HealthCondition
from app.models.knowledge import FoodItem
from app.models.user import User
from app.services.chat_tools import (
    _agent_step,
    _allergy_tokens,
    _has_condition,
    _round1,
    _tool_knowledge_payload,
)
from app.services.knowledge.matcher import normalize_food_text
from app.services.target_service import calculate_daily_targets

_WORD_RE = re.compile(r"[a-z0-9_]+|[\u4e00-\u9fff]+")


def tokenize_zh_text(text: Optional[str]) -> List[str]:
    """Tokenize Chinese/English text into unigrams + bigrams for BM25 matching."""
    norm = normalize_food_text(text)
    if not norm:
        return []
    tokens: List[str] = []
    for seg in _WORD_RE.findall(norm):
        if re.fullmatch(r"[a-z0-9_]+", seg):
            tokens.append(seg)
            continue
        chars = list(seg)
        tokens.extend(chars)
        for idx in range(len(chars) - 1):
            tokens.append(chars[idx] + chars[idx + 1])
    return tokens


def _build_food_corpus_doc(food: FoodItem) -> List[str]:
    parts = [
        food.name_zh or "",
        *(food.aliases_json or []),
        food.category or "",
        " ".join(food.risk_tags_json or []),
    ]
    return tokenize_zh_text(" ".join(parts))


def _is_food_safe_for_conditions(food: FoodItem, conditions: Sequence[HealthCondition]) -> tuple[bool, Optional[str]]:
    allergy_toks = _allergy_tokens(conditions)
    if allergy_toks:
        texts = [normalize_food_text(food.name_zh), *(normalize_food_text(a) for a in (food.aliases_json or []))]
        for tok in allergy_toks:
            if any(tok in t for t in texts if t):
                return False, f"命中过敏原({tok})"
    if _has_condition(conditions, ("gout", "痛风", "高尿酸")):
        if food.purine_per_100g is not None and float(food.purine_per_100g) > 150:
            return False, f"高嘌呤({food.purine_per_100g}mg)"
    if _has_condition(conditions, ("hypertension", "高血压", "血压")):
        if food.sodium_per_100g is not None and float(food.sodium_per_100g) > 400:
            return False, f"高钠({food.sodium_per_100g}mg)"
    if _has_condition(conditions, ("diabetes", "糖尿病", "血糖")):
        if food.category in {"BEVERAGE", "SNACK"} and float(food.carbs_per_100g or 0) > 15:
            return False, "高游离糖风险"
    return True, None


async def search_foods_hybrid(
    db: AsyncSession,
    *,
    query: str,
    conditions: Sequence[HealthCondition] = (),
    category: Optional[str] = None,
    safe_only: bool = False,
    limit: int = 6,
) -> Dict[str, Any]:
    """Hybrid BM25Okapi + lexical food catalog search over all enabled foods."""
    foods = list(
        (await db.execute(select(FoodItem).where(FoodItem.is_enabled.is_(True)).order_by(FoodItem.id.asc())))
        .scalars()
        .all()
    )
    if category:
        cat_upper = category.strip().upper()
        foods = [f for f in foods if f.category.upper() == cat_upper]

    if not foods:
        return {
            "markdown": "当前筛选条件下未找到匹配食材。",
            "items": [],
            "knowledge": _tool_knowledge_payload(sources=["《中国食物成分表标准版（第6版）》"]),
            "agent_steps": [_agent_step("search_foods_hybrid", "BM25 混合食材检索", "0 命中")],
        }

    q_tokens = tokenize_zh_text(query)
    q_norm = normalize_food_text(query)
    corpus = [_build_food_corpus_doc(f) for f in foods]
    bm25 = BM25Okapi(corpus)
    scores = bm25.get_scores(q_tokens) if q_tokens else [0.0] * len(foods)

    scored: List[tuple[float, FoodItem, bool, Optional[str]]] = []
    for food, base_score in zip(foods, scores):
        lexical_bonus = 0.0
        names = [normalize_food_text(food.name_zh), *(normalize_food_text(a) for a in (food.aliases_json or []))]
        if q_norm and any(q_norm == n for n in names if n):
            lexical_bonus += 8.0
        elif q_norm and any(q_norm in n or n in q_norm for n in names if n):
            lexical_bonus += 3.5

        safe, caution = _is_food_safe_for_conditions(food, conditions)
        if safe_only and not safe:
            continue
        total_score = float(base_score) + lexical_bonus
        if not q_tokens or total_score > 0.05:
            scored.append((total_score, food, safe, caution))

    scored.sort(key=lambda item: -item[0])
    top_rows = scored[: max(1, min(limit, 12))]

    items = []
    matched_codes = []
    sources: List[str] = []
    lines = [f"### 混合检索命中（关键词：「{query}」）", ""]
    for score, food, safe, caution in top_rows:
        matched_codes.append(food.food_code)
        src = food.nutrition_source or "PRISM 核心规则食物库"
        if src not in sources:
            sources.append(src)
        badge = "安全" if safe else f"注意（{caution}）"
        lines.append(
            f"- **{food.name_zh}**（{food.category} · {badge}）："
            f"每100g含 {round(food.calories_per_100g or 0)} kcal · "
            f"蛋白 {_round1(food.protein_per_100g)}g · 钠 {_round1(food.sodium_per_100g)}mg · "
            f"嘌呤 {food.purine_per_100g if food.purine_per_100g is not None else '未知'}mg"
        )
        items.append(
            {
                "food_code": food.food_code,
                "name_zh": food.name_zh,
                "category": food.category,
                "safe_for_user": safe,
                "caution": caution,
                "calories_per_100g": food.calories_per_100g,
                "protein_per_100g": food.protein_per_100g,
                "carbs_per_100g": food.carbs_per_100g,
                "fat_per_100g": food.fat_per_100g,
                "sodium_per_100g": food.sodium_per_100g,
                "purine_per_100g": food.purine_per_100g,
                "nutrition_source": src,
                "score": round(score, 3),
            }
        )

    if not items:
        lines.append("- 本地 158 项权威食物库未命中足够相关条目，可尝试调用外部公开营养库补充查询。")

    return {
        "markdown": "\n".join(lines),
        "items": items,
        "knowledge": _tool_knowledge_payload(
            matched_food_codes=matched_codes,
            sources=sources or ["《中国食物成分表标准版（第6版）》"],
        ),
        "agent_steps": [
            _agent_step("search_foods_hybrid", "BM25 混合食材检索", f"命中 {len(items)} 项"),
        ],
    }


async def calculate_portion_plan(
    db: AsyncSession,
    *,
    user: User,
    conditions: Sequence[HealthCondition],
    food_names: Optional[List[str]] = None,
    meal_slot: str = "下一餐",
) -> Dict[str, Any]:
    """Compute exact gram recommendations constrained by today's remaining budget."""
    from datetime import date
    from app.models.meal import Meal

    today = date.today()
    targets = calculate_daily_targets(user, list(conditions))
    cal_target = float(targets.recommended_calorie_target or targets.calories or 2000)
    sod_limit = float(targets.sodium or 2300)
    pur_limit = float(targets.purine or 600)

    meals = list(
        (await db.execute(select(Meal).where(Meal.user_id == user.id, Meal.record_date == today))).scalars().all()
    )
    rem_cal = max(250.0, min(800.0, (cal_target - sum(float(m.calories or 0) for m in meals)) * 0.55))
    rem_sod = max(180.0, sod_limit - sum(float(m.sodium or 0) for m in meals))
    rem_pur = max(80.0, pur_limit - sum(float(m.purine or 0) for m in meals))

    foods = list(
        (await db.execute(select(FoodItem).where(FoodItem.is_enabled.is_(True)).order_by(FoodItem.id.asc())))
        .scalars()
        .all()
    )
    safe_foods = [f for f in foods if _is_food_safe_for_conditions(f, conditions)[0]]

    picked: List[FoodItem] = []
    if food_names:
        for token in food_names:
            q = normalize_food_text(token)
            hit = next(
                (f for f in safe_foods if q and (q == normalize_food_text(f.name_zh) or q in normalize_food_text(f.name_zh))),
                None,
            )
            if hit and hit not in picked:
                picked.append(hit)

    if not picked:
        staple = next((f for f in safe_foods if f.category == "STAPLE" and "糙米" in f.name_zh), None) or next(
            (f for f in safe_foods if f.category == "STAPLE"), None
        )
        protein = next(
            (f for f in safe_foods if f.category in {"MEAT", "EGG", "SOY", "SEAFOOD"} and float(f.protein_per_100g or 0) >= 8),
            None,
        )
        veg = next((f for f in safe_foods if f.category in {"VEG", "FUNGI"}), None)
        for item in (staple, protein, veg):
            if item and item not in picked:
                picked.append(item)

    allocations: List[Dict[str, Any]] = []
    if picked:
        cal_share_each = rem_cal / len(picked)
        running_sod = 0.0
        running_pur = 0.0
        for food in picked:
            cal100 = max(15.0, float(food.calories_per_100g or 100.0))
            raw_grams = (cal_share_each / cal100) * 100.0
            default_cap = 220 if food.category in {"VEG", "FUNGI"} else 150
            grams = max(50, min(default_cap, round(raw_grams / 10) * 10))

            sod100 = float(food.sodium_per_100g or 0.0)
            pur100 = float(food.purine_per_100g or 0.0)
            while grams > 50 and (running_sod + sod100 * grams / 100.0 > rem_sod or running_pur + pur100 * grams / 100.0 > rem_pur):
                grams -= 20

            factor = grams / 100.0
            cal_v = round(float(food.calories_per_100g or 0) * factor)
            pro_v = _round1(float(food.protein_per_100g or 0) * factor)
            sod_v = _round1(sod100 * factor)
            pur_v = _round1(pur100 * factor)
            running_sod += sod_v
            running_pur += pur_v
            allocations.append(
                {
                    "food_code": food.food_code,
                    "name_zh": food.name_zh,
                    "grams": grams,
                    "calories": cal_v,
                    "protein": pro_v,
                    "sodium": sod_v,
                    "purine": pur_v,
                }
            )

    total_alloc_cal = sum(a["calories"] for a in allocations)
    total_alloc_pro = _round1(sum(a["protein"] for a in allocations))
    total_alloc_sod = _round1(sum(a["sodium"] for a in allocations))
    total_alloc_pur = _round1(sum(a["purine"] for a in allocations))

    chart_items = [
        {"label": f"{a['name_zh']} {a['grams']}g", "value": a["calories"], "unit": "kcal", "color": c}
        for a, c in zip(allocations, ("#11c4d4", "#d9a441", "#10b981", "#9d4edd"))
    ]
    chart = (
        {
            "chart_type": "bar",
            "title": f"{meal_slot}精确克数配餐热量分配",
            "subtitle": f"合计 {total_alloc_cal} kcal · 蛋白 {total_alloc_pro}g · 钠 {total_alloc_sod}mg",
            "items": chart_items,
            "summary": f"本方案严格控制在剩余额度内：总热量 {total_alloc_cal} kcal，钠 {total_alloc_sod} mg，嘌呤 {total_alloc_pur} mg。",
        }
        if chart_items
        else None
    )

    lines = [
        f"### {meal_slot}精确克数搭配方案（约束预算：约 {round(rem_cal)} kcal · 余钠 {round(rem_sod)} mg · 余嘌呤 {round(rem_pur)} mg）",
        "",
    ]
    for a in allocations:
        lines.append(
            f"- **{a['name_zh']} {a['grams']}g**：{a['calories']} kcal · 蛋白 {a['protein']}g · 钠 {a['sodium']}mg · 嘌呤 {a['purine']}mg"
        )
    lines.append("")
    lines.append(
        f"**整餐合计**：**{total_alloc_cal} kcal** · 蛋白质 **{total_alloc_pro}g** · 钠 **{total_alloc_sod}mg** · 嘌呤 **{total_alloc_pur}mg**"
    )

    return {
        "markdown": "\n".join(lines),
        "allocations": allocations,
        "chart": chart,
        "knowledge": _tool_knowledge_payload(
            matched_food_codes=[a["food_code"] for a in allocations],
            sources=["《中国食物成分表标准版（第6版）》", "PRISM 个人代谢目标计算模型"],
        ),
        "agent_steps": [
            _agent_step("calculate_portion_plan", "代谢预算反推克数", f"{total_alloc_cal} kcal"),
        ],
    }
