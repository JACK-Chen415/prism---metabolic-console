"""Unified Read/Write Tool Registry and HITL action lifecycle for Diet Management Agent."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Callable, Coroutine, Dict, List, Optional, Sequence
import uuid

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.agent import AgentPendingAction, MemoryCategory, PendingActionStatus
from app.models.health_condition import ConditionStatus, ConditionType, HealthCondition, TrendType
from app.models.meal import FoodCategory, Meal, MealSource, MealType
from app.models.user import User
from app.schemas.intake import IntakeConfirmItem, IntakeConfirmRequest, IntakeParseStatus, IntakeSource, TextParseRequest
from app.services.agent.hybrid_search import calculate_portion_plan, search_foods_hybrid
from app.services.agent.memory import format_memories_for_prompt, list_active_memories, upsert_user_memory
from app.services.agent.protocol import PendingActionView, ToolAccessLevel
from app.services.chat_tools import (
    _agent_step,
    _run_food_compare,
    _run_macro_ratio,
    _run_next_meal_plan,
    _run_risk_ranking,
    _run_single_food_lookup,
    _run_today_metabolic,
    _run_trend_7d,
)
from app.services.intake import IntakeService
from app.services.mcp.client import external_food_lookup, mcp_client_bridge


class RegisteredTool:
    def __init__(
        self,
        *,
        name: str,
        label: str,
        description: str,
        access_level: ToolAccessLevel,
        parameters: Dict[str, Any],
    ) -> None:
        self.name = name
        self.label = label
        self.description = description
        self.access_level = access_level
        self.parameters = parameters

    def to_openai_schema(self) -> Dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


READ_TOOLS: List[RegisteredTool] = [
    RegisteredTool(
        name="get_today_metabolic_dashboard",
        label="今日代谢余额核算",
        description="获取用户今日已摄入与剩余热量、钠、嘌呤预算，并生成今日代谢仪表盘图表。",
        access_level=ToolAccessLevel.READ,
        parameters={"type": "object", "properties": {}},
    ),
    RegisteredTool(
        name="get_7d_metabolic_trend",
        label="近 7 天趋势统计",
        description="统计近7天热量、钠、嘌呤摄入时序，生成可切换指标的趋势折线图。",
        access_level=ToolAccessLevel.READ,
        parameters={"type": "object", "properties": {}},
    ),
    RegisteredTool(
        name="get_macro_and_fiber_ratio",
        label="三大营养素供能比",
        description="按 DRIs 评估今日碳水、蛋白质、脂肪供能比与膳食纤维达成情况，并生成环形图。",
        access_level=ToolAccessLevel.READ,
        parameters={"type": "object", "properties": {}},
    ),
    RegisteredTool(
        name="compare_foods",
        label="权威食材 5 维对比",
        description="对比本地158项权威库中两种食物每100g的热量、蛋白、脂肪、钠、嘌呤并生成5维雷达图。",
        access_level=ToolAccessLevel.READ,
        parameters={
            "type": "object",
            "properties": {
                "food_a": {"type": "string", "description": "第一种食物中文名称"},
                "food_b": {"type": "string", "description": "第二种食物中文名称"},
            },
            "required": ["food_a", "food_b"],
        },
    ),
    RegisteredTool(
        name="get_food_risk_ranking",
        label="权威食物红黑榜",
        description="生成本地食物库的高嘌呤预警、高钠警惕、高蛋白优选或高纤维Top8排行榜。",
        access_level=ToolAccessLevel.READ,
        parameters={
            "type": "object",
            "properties": {
                "metric": {"type": "string", "enum": ["purine", "sodium", "protein", "fiber"]}
            },
        },
    ),
    RegisteredTool(
        name="plan_next_meal_and_risks",
        label="风险复盘与安全配餐",
        description="结合用户慢病/过敏档案与今日代谢剩余额度，评估饮食风险并从安全食材库生成下一餐建议与仪表盘图。",
        access_level=ToolAccessLevel.READ,
        parameters={
            "type": "object",
            "properties": {"meal_slot": {"type": "string", "description": "目标餐次，如 午餐/晚餐/加餐"}},
        },
    ),
    RegisteredTool(
        name="lookup_food_nutrition",
        label="权威成分精确查询",
        description="精确查询本地158项食物库单个食物每100g营养成分与出处。",
        access_level=ToolAccessLevel.READ,
        parameters={
            "type": "object",
            "properties": {"food_name": {"type": "string", "description": "食物名称"}},
            "required": ["food_name"],
        },
    ),
    RegisteredTool(
        name="search_foods_hybrid",
        label="BM25 混合食材检索",
        description="使用中文BM25与词法混合检索搜索本地158项权威库，支持别名、口语或按慢病安全过滤。",
        access_level=ToolAccessLevel.READ,
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "检索关键词"},
                "category": {"type": "string", "description": "可选分类编码，如 VEG/MEAT/SEAFOOD/STAPLE"},
                "safe_only": {"type": "boolean", "description": "是否仅返回符合当前用户慢病/过敏安全的食材"},
            },
            "required": ["query"],
        },
    ),
    RegisteredTool(
        name="calculate_portion_plan",
        label="代谢预算克数计算",
        description="按用户今日剩余热量、钠、嘌呤额度反推具体食物的精确克数搭配方案，并附带热量分布柱状图。",
        access_level=ToolAccessLevel.READ,
        parameters={
            "type": "object",
            "properties": {
                "food_names": {"type": "array", "items": {"type": "string"}, "description": "想吃的食材列表"},
                "meal_slot": {"type": "string", "description": "餐次名称，如 晚餐"},
            },
        },
    ),
    RegisteredTool(
        name="get_user_memories",
        label="读取长期饮食偏好",
        description="读取用户跨会话保存的饮食忌口、口味偏好与健康目标记忆。",
        access_level=ToolAccessLevel.READ,
        parameters={"type": "object", "properties": {}},
    ),
    RegisteredTool(
        name="external_food_lookup",
        label="外部公开营养库检索",
        description="仅当本地158项权威库未查到品牌食品或新奇食材时，从外部公开营养库补充检索每100g标签成分。",
        access_level=ToolAccessLevel.READ,
        parameters={
            "type": "object",
            "properties": {"query": {"type": "string", "description": "食品/品牌关键词"}},
            "required": ["query"],
        },
    ),
]

WRITE_CONFIRM_TOOLS: List[RegisteredTool] = [
    RegisteredTool(
        name="draft_text_intake",
        label="文本记餐草稿",
        description="将用户描述的已吃喝餐食解析为待确认饮食草稿（需要用户在卡片确认后才写入饮食日志）。",
        access_level=ToolAccessLevel.WRITE_CONFIRM,
        parameters={
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "用户描述的餐食原文"},
                "continue_previous_draft": {"type": "boolean"},
            },
            "required": ["text"],
        },
    ),
    RegisteredTool(
        name="propose_meal_modification",
        label="饮食记录改删建议",
        description="修改今日某笔饮食的份量或删除误记的餐食记录（需用户点击确认卡执行）。",
        access_level=ToolAccessLevel.WRITE_CONFIRM,
        parameters={
            "type": "object",
            "properties": {
                "operation": {"type": "string", "enum": ["delete", "scale_portion"], "description": "delete 删除，scale_portion 调整倍率"},
                "meal_name": {"type": "string", "description": "目标餐食名称关键字"},
                "scale": {"type": "number", "description": "若为 scale_portion，新的倍数如 0.5 或 2"},
            },
            "required": ["operation", "meal_name"],
        },
    ),
    RegisteredTool(
        name="propose_condition_update",
        label="健康档案变更建议",
        description="将用户提到的新慢性病或食物过敏原加入健康档案（需用户点击确认卡执行）。",
        access_level=ToolAccessLevel.WRITE_CONFIRM,
        parameters={
            "type": "object",
            "properties": {
                "condition_type": {"type": "string", "enum": ["CHRONIC", "ALLERGY"]},
                "condition_code": {"type": "string", "description": "英文/拼音标识码，如 gout/hypertension/coriander"},
                "title": {"type": "string", "description": "中文显示标题，如 痛风 / 香菜过敏"},
            },
            "required": ["condition_type", "title"],
        },
    ),
    RegisteredTool(
        name="propose_body_target_update",
        label="身体参数更新建议",
        description="更新用户的身高(cm)、体重(kg)或年龄(岁)并重算每日代谢目标（需用户点击确认卡执行）。",
        access_level=ToolAccessLevel.WRITE_CONFIRM,
        parameters={
            "type": "object",
            "properties": {
                "height": {"type": "number"},
                "weight": {"type": "number"},
                "age": {"type": "integer"},
            },
        },
    ),
    RegisteredTool(
        name="propose_save_memory",
        label="长期偏好记忆建议",
        description="当用户明确表达长期忌口、饮食习惯或减脂增肌目标（如'记住我不吃香菜'、'我减脂期晚餐少碳水'）时，生成跨会话记忆保存确认卡。",
        access_level=ToolAccessLevel.WRITE_CONFIRM,
        parameters={
            "type": "object",
            "properties": {
                "category": {"type": "string", "enum": ["PREFERENCE", "DISLIKE", "HABIT", "GOAL", "CLINICAL_NOTE"]},
                "memory_key": {"type": "string", "description": "简短稳定英文键，如 dislike_coriander"},
                "content": {"type": "string", "description": "清晰中文记忆内容"},
            },
            "required": ["category", "content"],
        },
    ),
]


class AgentToolRegistry:
    """Central registry separating READ analytics tools from HITL WRITE_CONFIRM tools."""

    def __init__(self) -> None:
        self._tools: Dict[str, RegisteredTool] = {
            t.name: t for t in (*READ_TOOLS, *WRITE_CONFIRM_TOOLS)
        }
        self._intake_service = IntakeService()

    def get_tool(self, name: str) -> Optional[RegisteredTool]:
        return self._tools.get(name)

    def list_tools(self) -> List[RegisteredTool]:
        return list(self._tools.values())

    async def get_openai_tool_schemas(self, include_mcp: bool = True) -> List[Dict[str, Any]]:
        schemas = [t.to_openai_schema() for t in self._tools.values()]
        if include_mcp:
            for ext in await mcp_client_bridge.list_external_tools():
                schemas.append(
                    {
                        "type": "function",
                        "function": {
                            "name": ext["name"],
                            "description": ext["description"],
                            "parameters": ext["inputSchema"],
                        },
                    }
                )
        return schemas

    async def execute_read_tool(
        self,
        db: AsyncSession,
        *,
        user: User,
        conditions: Sequence[HealthCondition],
        tool_name: str,
        arguments: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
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
        if tool_name == "search_foods_hybrid":
            return await search_foods_hybrid(
                db,
                query=str(args.get("query") or ""),
                conditions=conditions,
                category=args.get("category"),
                safe_only=bool(args.get("safe_only", False)),
            )
        if tool_name == "calculate_portion_plan":
            return await calculate_portion_plan(
                db,
                user=user,
                conditions=conditions,
                food_names=args.get("food_names") if isinstance(args.get("food_names"), list) else None,
                meal_slot=str(args.get("meal_slot") or "下一餐"),
            )
        if tool_name == "get_user_memories":
            memories = await list_active_memories(db, user.id)
            formatted = format_memories_for_prompt(memories)
            return {
                "markdown": formatted or "当前用户暂无保存的长期饮食偏好记忆。",
                "items": [
                    {
                        "id": m.id,
                        "category": m.category.value if hasattr(m.category, "value") else str(m.category),
                        "memory_key": m.memory_key,
                        "content": m.content,
                    }
                    for m in memories
                ],
                "agent_steps": [_agent_step("get_user_memories", "读取长期饮食偏好", f"{len(memories)} 条")],
            }
        if tool_name == "external_food_lookup":
            return await external_food_lookup(str(args.get("query") or ""))
        if tool_name.startswith("mcp__"):
            parts = tool_name.split("__", 2)
            if len(parts) == 3:
                out = await mcp_client_bridge.call_external_tool(
                    server_name=parts[1], remote_name=parts[2], arguments=args
                )
                return {
                    "markdown": out.get("text") or "外部 MCP 工具执行完成。",
                    "agent_steps": [_agent_step(tool_name, f"外部 MCP: {parts[2]}", parts[1])],
                }
        return None

    async def stage_write_action(
        self,
        db: AsyncSession,
        *,
        user: User,
        conditions: Sequence[HealthCondition],
        session_id: Optional[int],
        tool_name: str,
        arguments: Dict[str, Any],
        user_query: str = "",
        previous_clarification_context: Optional[str] = None,
        intake_service: Any = None,
    ) -> Dict[str, Any]:
        """Stage a WRITE_CONFIRM tool as a pending HITL card without mutating user tables yet."""
        if tool_name == "draft_text_intake":
            text = (user_query or str(arguments.get("text") or "")).strip()
            intake_svc = intake_service or self._intake_service
            draft = await intake_svc.parse_text(
                db,
                user=user,
                conditions=list(conditions),
                data=TextParseRequest(text=text, context_text=previous_clarification_context),
                intent_confirmed=True,
            )
            if draft.status == IntakeParseStatus.NEEDS_CLARIFICATION:
                if previous_clarification_context:
                    draft.raw_input_text = f"{previous_clarification_context}\n{text}"[:2000]
                return {
                    "markdown": draft.follow_up_prompt or "请补充这餐具体吃了什么和大致分量。",
                    "intake_draft": draft.model_dump(mode="json"),
                    "pending_action": None,
                    "agent_steps": [_agent_step("draft_text_intake", "文本记餐追问澄清")],
                }
            if draft.status == IntakeParseStatus.READY and draft.candidates:
                action = AgentPendingAction(
                    id=str(uuid.uuid4()),
                    user_id=user.id,
                    session_id=session_id,
                    tool_name=tool_name,
                    title="确认写入饮食日志",
                    summary="、".join(f"{c.food_name}（{c.amount_text}）" for c in draft.candidates),
                    payload_json={
                        "source": draft.source.value,
                        "raw_input_text": draft.raw_input_text,
                        "record_date": draft.record_date.isoformat(),
                        "candidates": [c.model_dump(mode="json") for c in draft.candidates],
                    },
                    status=PendingActionStatus.PENDING,
                )
                db.add(action)
                await db.flush()
                return {
                    "markdown": "已为你解析好饮食记录草稿，请核对下方卡片或确认框后写入日志。",
                    "intake_draft": draft.model_dump(mode="json"),
                    "pending_action": PendingActionView(
                        action_id=action.id,
                        tool_name=action.tool_name,
                        title=action.title,
                        summary=action.summary,
                        payload=action.payload_json,
                        status=action.status.value,
                    ).model_dump(mode="json"),
                    "agent_steps": [_agent_step("draft_text_intake", "生成饮食记餐待确认卡", f"{len(draft.candidates)} 项")],
                }
            return {
                "markdown": draft.refusal_reason or "这段描述暂无法识别为具体食物记录，你可以告诉我具体吃了什么及份量。",
                "intake_draft": None,
                "pending_action": None,
                "agent_steps": [_agent_step("draft_text_intake", "文本记餐解析未命中")],
            }

        action_id = str(uuid.uuid4())
        payload = dict(arguments or {})
        if tool_name == "propose_save_memory":
            category = str(payload.get("category") or "PREFERENCE").upper()
            content = str(payload.get("content") or user_query).strip()
            memory_key = str(payload.get("memory_key") or f"{category.lower()}_{abs(hash(content)) % 100000}")
            title = "确认记住长期饮食偏好"
            summary = f"[{category}] {content}"
            payload = {"category": category, "memory_key": memory_key, "content": content}
        elif tool_name == "propose_condition_update":
            ctype = str(payload.get("condition_type") or "CHRONIC").upper()
            c_title = str(payload.get("title") or "").strip() or "健康状况"
            c_code = str(payload.get("condition_code") or c_title.lower()).strip()
            title = "确认添加健康档案标签"
            summary = f"{'过敏原' if ctype == 'ALLERGY' else '慢病'}：{c_title}"
            payload = {"condition_type": ctype, "condition_code": c_code, "title": c_title}
        elif tool_name == "propose_body_target_update":
            parts = []
            if payload.get("height") is not None:
                parts.append(f"身高 {payload['height']} cm")
            if payload.get("weight") is not None:
                parts.append(f"体重 {payload['weight']} kg")
            if payload.get("age") is not None:
                parts.append(f"年龄 {payload['age']} 岁")
            title = "确认更新身体参数与代谢目标"
            summary = "、".join(parts) or "更新个人身体参数"
        elif tool_name == "propose_meal_modification":
            op = str(payload.get("operation") or "delete")
            meal_name = str(payload.get("meal_name") or "").strip()
            today = date.today()
            matched = (
                await db.execute(
                    select(Meal)
                    .where(Meal.user_id == user.id, Meal.record_date == today)
                    .order_by(Meal.id.desc())
                )
            ).scalars().all()
            target_meal = next((m for m in matched if meal_name and meal_name in m.name), matched[0] if matched else None)
            if target_meal is None:
                return {
                    "markdown": f"今天暂未找到包含「{meal_name}」的饮食记录，无法发起修改。",
                    "pending_action": None,
                    "agent_steps": [_agent_step("propose_meal_modification", "查找待改饮食记录", "未命中")],
                }
            title = "确认删除饮食记录" if op == "delete" else "确认调整饮食份量"
            summary = f"{target_meal.name}（{target_meal.portion} · {round(target_meal.calories)} kcal）"
            payload = {
                "operation": op,
                "meal_id": target_meal.id,
                "meal_name": target_meal.name,
                "scale": float(payload.get("scale") or 1.0),
            }
        else:
            raise ValueError(f"Unsupported HITL write tool: {tool_name}")

        action = AgentPendingAction(
            id=action_id,
            user_id=user.id,
            session_id=session_id,
            tool_name=tool_name,
            title=title,
            summary=summary,
            payload_json=payload,
            status=PendingActionStatus.PENDING,
        )
        db.add(action)
        await db.flush()
        return {
            "markdown": f"已为你准备好操作确认卡：**{title}**（{summary}）。请点击下方按钮确认后生效。",
            "pending_action": PendingActionView(
                action_id=action.id,
                tool_name=action.tool_name,
                title=action.title,
                summary=action.summary,
                payload=action.payload_json,
                status=action.status.value,
            ).model_dump(mode="json"),
            "agent_steps": [_agent_step(tool_name, f"生成确认卡：{title}", summary)],
        }

    async def commit_pending_action(
        self,
        db: AsyncSession,
        *,
        user: User,
        action: AgentPendingAction,
        intake_service: Any = None,
        already_claimed: bool = False,
    ) -> Dict[str, Any]:
        if not already_claimed:
            if action.status != PendingActionStatus.PENDING:
                raise ValueError("该待确认操作已关闭或取消。")
            now = datetime.now(timezone.utc)
            claimed = await db.execute(
                update(AgentPendingAction)
                .where(
                    AgentPendingAction.id == action.id,
                    AgentPendingAction.user_id == user.id,
                    AgentPendingAction.status == PendingActionStatus.PENDING,
                )
                .values(status=PendingActionStatus.CONFIRMED, resolved_at=now)
                .execution_options(synchronize_session=False)
            )
            if claimed.rowcount != 1:
                raise ValueError("该待确认操作已被其他请求处理。")
            action.status = PendingActionStatus.CONFIRMED
            action.resolved_at = now

        payload = action.payload_json or {}
        result: Dict[str, Any] = {}

        if action.tool_name == "propose_save_memory":
            mem = await upsert_user_memory(
                db,
                user.id,
                category=str(payload.get("category") or "PREFERENCE"),
                memory_key=str(payload.get("memory_key") or f"pref_{action.id[:8]}"),
                content=str(payload.get("content") or action.summary),
                source_session_id=action.session_id,
            )
            result = {"memory_id": mem.id, "content": mem.content, "message": f"已记住偏好：{mem.content}"}
        elif action.tool_name == "propose_condition_update":
            c_code = str(payload.get("condition_code") or payload.get("title") or "custom").strip()
            existing = (
                await db.execute(
                    select(HealthCondition).where(
                        HealthCondition.user_id == user.id,
                        HealthCondition.condition_code == c_code,
                    )
                )
            ).scalar_one_or_none()
            if existing is None:
                ctype = ConditionType.ALLERGY if payload.get("condition_type") == "ALLERGY" else ConditionType.CHRONIC
                cond = HealthCondition(
                    user_id=user.id,
                    condition_type=ctype,
                    condition_code=c_code,
                    title=str(payload.get("title") or c_code),
                    status=ConditionStatus.ACTIVE,
                    trend=TrendType.STABLE,
                )
                db.add(cond)
                await db.flush()
                result = {"condition_id": cond.id, "title": cond.title, "message": f"已添加档案标签：{cond.title}"}
            else:
                result = {"condition_id": existing.id, "title": existing.title, "message": f"档案中已存在：{existing.title}"}
        elif action.tool_name == "propose_body_target_update":
            if payload.get("height") is not None:
                user.height = float(payload["height"])
            if payload.get("weight") is not None:
                user.weight = float(payload["weight"])
            if payload.get("age") is not None:
                user.age = int(payload["age"])
            await db.flush()
            result = {"message": "身体参数已更新，每日代谢目标已实时重算。"}
        elif action.tool_name == "propose_meal_modification":
            meal = (
                await db.execute(
                    select(Meal).where(Meal.id == int(payload["meal_id"]), Meal.user_id == user.id)
                )
            ).scalar_one_or_none()
            if meal is None:
                raise ValueError("目标饮食记录不存在或已删除。")
            if payload.get("operation") == "delete":
                name = meal.name
                await db.delete(meal)
                await db.flush()
                result = {"deleted_meal_id": int(payload["meal_id"]), "message": f"已删除饮食记录：{name}"}
            else:
                scale = max(0.25, min(4.0, float(payload.get("scale") or 1.0)))
                meal.calories = round(float(meal.calories or 0) * scale, 1)
                meal.sodium = round(float(meal.sodium or 0) * scale, 1)
                meal.purine = round(float(meal.purine or 0) * scale, 1)
                if meal.protein is not None:
                    meal.protein = round(float(meal.protein) * scale, 1)
                if meal.carbs is not None:
                    meal.carbs = round(float(meal.carbs) * scale, 1)
                if meal.fat is not None:
                    meal.fat = round(float(meal.fat) * scale, 1)
                meal.portion = f"{meal.portion}×{scale:g}"
                await db.flush()
                result = {"meal_id": meal.id, "message": f"已调整「{meal.name}」份量为 {meal.portion}"}
        elif action.tool_name == "draft_text_intake":
            conditions = list(
                (await db.execute(select(HealthCondition).where(HealthCondition.user_id == user.id))).scalars().all()
            )
            candidates = [IntakeConfirmItem.model_validate(c) for c in (payload.get("candidates") or [])]
            confirm_req = IntakeConfirmRequest(
                source=IntakeSource(payload.get("source") or IntakeSource.TEXT.value),
                raw_input_text=payload.get("raw_input_text"),
                record_date=date.fromisoformat(payload.get("record_date") or date.today().isoformat()),
                candidates=candidates,
            )
            intake_svc = intake_service or self._intake_service
            res = await intake_svc.confirm(
                db, user=user, conditions=conditions, data=confirm_req
            )
            result = {"meal_ids": res.meal_ids, "message": f"已确认写入 {len(res.meal_ids)} 笔饮食记录。"}
        else:
            raise ValueError(f"Unsupported action commit: {action.tool_name}")

        action.status = PendingActionStatus.CONFIRMED
        action.result_json = result
        if action.resolved_at is None:
            action.resolved_at = datetime.now(timezone.utc)
        await db.flush()
        return result


agent_tool_registry = AgentToolRegistry()
