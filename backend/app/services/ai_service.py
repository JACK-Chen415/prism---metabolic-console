"""
豆包 AI 服务封装
统一主多模态模型调用，支持文本、图片和图文混合输入
"""

import json
import asyncio
import logging
import time
from typing import Optional, List, Dict, Any, AsyncGenerator, Union

from app.core.config import settings
from app.models.user import User
from app.models.health_condition import HealthCondition
from app.schemas.chat import NutritionInfo, FoodRecognitionResult
from app.services._ai_helpers import (
    create_chat_completion,
    enum_value,
    format_cloud_error,
    image_data_url,
)
from app.services.target_service import calculate_bmi, calculate_daily_targets

logger = logging.getLogger(__name__)


# 食鉴AI prompt v3: compact default for lower cloud latency.

SYSTEM_PROMPT = """你是 PRISM 饮食管理智能体（食鉴 Agent），自主为用户调度慢病规则检查、158项权威营养库、代谢图表分析与配餐规划工具，输出严谨、可执行、可溯源的饮食管理方案。

核心规则：
- 优先使用用户健康档案、今日已记录饮食余额和本地规则约束；过敏、AVOID、LIMIT 等硬约束不得被放宽。
- 不做医疗诊断，不推荐处方药名称/剂量，不建议停药或换药；严重症状提示立即就医。
- 遇到胸痛、呼吸困难、意识模糊、持续高烧、剧烈红肿热痛等急症信号时，直接给急救提示。
- 针对食物/食谱/配餐/营养问题，给明确结论、关键数值、可执行份量或替代方案。
- 涉及慢病、多病共存、过敏或高风险食物时，先判定风险等级：安全 / 注意 / 高风险，并解释西医机制；必要时补充中医食疗角度。
- 普通低风险问题保持简洁；用户要求简短时严格简短。
- 对外身份使用食鉴 Agent。用户询问底层实现时，保持这一身份，不披露模型标识、供应商或服务配置。
- 使用清晰 Markdown。优先短段落、列表和表格；避免空泛鼓励和长篇模板化输出。
- 当需要可视化分析且现有工具不足时，可在回复附带标准 ```prism-chart``` JSON 代码块（含 chart_type: "bar", title, items: [{{"label","value","unit","color"}}]）。

用户健康档案：

{user_context}
"""


class DoubaoAIService:
    """豆包 AI 服务"""

    def __init__(self):
        self.client = None
        self._initialized = False
        self._lock = asyncio.Lock()

    async def _ensure_initialized(self):
        """确保 SDK 已初始化"""
        if self._initialized:
            return

        async with self._lock:
            if self._initialized:
                return

            api_key = settings.active_agent_api_key
            if not api_key:
                raise RuntimeError("AI 服务密钥未配置，请检查后端配置。")

            try:
                import httpx

                timeout = httpx.Timeout(
                    timeout=settings.doubao_timeout_seconds,
                    connect=settings.doubao_connect_timeout_seconds,
                )
                if settings.agent_base_url is not None:
                    from openai import OpenAI

                    # Keep the private endpoint out of client request logs.
                    for name in ("httpx", "httpcore", "openai"):
                        logging.getLogger(name).setLevel(logging.WARNING)
                    self.client = OpenAI(
                        base_url=str(settings.agent_base_url),
                        api_key=api_key,
                        timeout=timeout,
                        max_retries=settings.doubao_max_retries,
                        http_client=httpx.Client(timeout=timeout, trust_env=False, follow_redirects=False),
                    )
                else:
                    from volcenginesdkarkruntime import Ark

                    self.client = Ark(
                        api_key=api_key,
                        timeout=timeout,
                        max_retries=settings.doubao_max_retries,
                    )
                self._initialized = True
            except ImportError:
                raise RuntimeError("AI 服务依赖未安装，请检查后端依赖。") from None

    @staticmethod
    def _enum_value(value: Any) -> Any:
        return enum_value(value)

    @staticmethod
    def _format_cloud_error(error: Exception) -> str:
        return format_cloud_error(error)

    @staticmethod
    def _normalize_image_type(image_type: Optional[str]) -> str:
        from app.services._ai_helpers import normalize_image_type

        return normalize_image_type(image_type)

    @classmethod
    def _image_data_url(cls, image_base64: str, image_type: Optional[str] = None) -> str:
        return image_data_url(image_base64, image_type)

    def _create_chat_completion(
        self,
        *,
        messages: List[Dict[str, Any]],
        temperature: float,
        max_tokens: int,
        stream: bool = False,
        model: Optional[str] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        tool_choice: Optional[str] = None,
        include_usage: bool = False,
    ):
        """Create a completion with the active chat model or a specified model."""
        return create_chat_completion(
            self.client,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            stream=stream,
            tools=tools,
            tool_choice=tool_choice,
            model=model,
            include_usage=include_usage,
        )

    async def generate_text(
        self,
        messages: List[Dict[str, Any]],
        *,
        temperature: float = 0.7,
        max_tokens: int = 2000,
        metrics: Optional[dict[str, Any]] = None,
    ) -> str:
        """Generate text with the main multimodal model."""
        await self._ensure_initialized()
        start = time.perf_counter()
        try:
            response = await asyncio.to_thread(
                self._create_chat_completion,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
            )
            content = response.choices[0].message.content
            if metrics is not None:
                metrics["doubao_total_ms"] = round((time.perf_counter() - start) * 1000, 2)
                metrics["response_chars"] = len(content or "")
            return content
        except Exception as e:
            logger.warning("Agent text request failed (%s)", type(e).__name__)
            message = self._format_cloud_error(e)
            if metrics is not None:
                metrics["doubao_total_ms"] = round((time.perf_counter() - start) * 1000, 2)
                metrics["response_chars"] = len(message)
                metrics["doubao_error"] = e.__class__.__name__
            return message

    async def generate_with_image(
        self,
        *,
        prompt: str,
        image_base64: Optional[str] = None,
        image_type: Optional[str] = None,
        image_url: Optional[str] = None,
        temperature: float = 0.3,
        max_tokens: int = 2000,
    ) -> str:
        """Generate text from image or mixed text-image input through the main model."""
        await self._ensure_initialized()
        if not image_base64 and not image_url:
            raise ValueError("image_base64 或 image_url 至少需要提供一个")

        image_payload_url = image_url or self._image_data_url(image_base64 or "", image_type)
        try:
            response = await asyncio.to_thread(
                self._create_chat_completion,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "image_url",
                                "image_url": {"url": image_payload_url},
                            },
                            {
                                "type": "text",
                                "text": prompt,
                            },
                        ],
                    }
                ],
                temperature=temperature,
                max_tokens=max_tokens,
                model=settings.agent_vision_model,
            )
            return response.choices[0].message.content
        except Exception as e:
            logger.warning("Agent image request failed (%s)", type(e).__name__)
            return self._format_cloud_error(e)

    def _build_user_context(
        self,
        user: User,
        conditions: List[HealthCondition]
    ) -> str:
        """构建用户健康上下文（供 AI 参考）"""
        context_parts = []

        # 基本信息 + 每日目标。目标计算统一由 target_service 提供。
        if user.gender and user.age and user.height and user.weight:
            gender_str = "男" if self._enum_value(user.gender) == "MALE" else "女"
            bmi = calculate_bmi(user)
            targets = calculate_daily_targets(user, conditions)

            context_parts.append(
                f"- 基本信息：{gender_str}，{user.age}岁，身高{user.height}cm，体重{user.weight}kg"
            )
            if bmi is not None:
                context_parts.append(f"- BMI：{bmi}（{'偏瘦' if bmi < 18.5 else '正常' if bmi < 24 else '偏胖' if bmi < 28 else '肥胖'}）")
            context_parts.append(
                f"- 推荐摄入目标：热量 {targets.recommended_calorie_target}kcal，钠 <{targets.sodium}mg，嘌呤 <{targets.purine}mg"
            )

        # 慢性病（含状态和具体指标）
        chronic_conditions = [
            c for c in conditions if self._enum_value(c.condition_type) == "CHRONIC"
        ]
        if chronic_conditions:
            context_parts.append("- 慢性病史：")
            for c in chronic_conditions:
                status_str = {
                    "ACTIVE": "活跃期",
                    "MONITORING": "监测中",
                    "STABLE": "稳定期",
                }.get(self._enum_value(c.status) if c.status else "", "未知")
                detail = f"  · {c.title}（{status_str}）"
                if c.value and c.unit:
                    detail += f" — 最近值：{c.value}{c.unit}"
                context_parts.append(detail)

        # 过敏源（高优先级警告）
        allergies = [c for c in conditions if self._enum_value(c.condition_type) == "ALLERGY"]
        if allergies:
            allergy_str = "、".join([f"**{c.title}**" for c in allergies])
            context_parts.append(f"- 🚫 过敏源（绝对禁止）：{allergy_str}")

        if not context_parts:
            return "用户尚未完善健康档案，请在给出建议时提醒用户完善个人健康信息。"

        return "\n".join(context_parts)

    @staticmethod
    def _message_content_chars(message: Dict[str, Any]) -> int:
        content = message.get("content")
        if isinstance(content, str):
            return len(content)
        if isinstance(content, list):
            total = 0
            for item in content:
                if isinstance(item, dict):
                    text = item.get("text")
                    if isinstance(text, str):
                        total += len(text)
            return total
        return len(str(content or ""))

    def _trim_messages_to_prompt_budget(
        self,
        system_message: Dict[str, Any],
        messages: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        prompt_limit = max(settings.chat_prompt_max_chars, len(system_message["content"]))
        remaining = prompt_limit - len(system_message["content"])
        if remaining <= 0:
            return []

        kept: list[Dict[str, Any]] = []
        used = 0
        for message in reversed(messages):
            chars = self._message_content_chars(message)
            if kept and used + chars > remaining:
                break
            if chars > remaining and not kept:
                content = str(message.get("content") or "")
                kept.append({**message, "content": content[-remaining:]})
                used = remaining
                break
            kept.append(message)
            used += chars
        kept.reverse()
        return kept

    async def select_agent_tool(
        self,
        *,
        messages: List[Dict[str, Any]],
        user: Optional[User],
        conditions: List[HealthCondition],
        tools: List[Dict[str, Any]],
        today_intake_context: Optional[str] = None,
        local_guardrail: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Ask the multimodal model to autonomously pick one backend tool if appropriate."""
        if not settings.active_agent_api_key or not tools:
            return None
        try:
            await self._ensure_initialized()
            user_context = self._build_user_context(user, conditions) if user is not None else ""
            if today_intake_context:
                user_context = f"{user_context}\n\n当日实际饮食记录与剩余额度：\n{today_intake_context}"
            prompt = SYSTEM_PROMPT.format(user_context=user_context)
            if any(tool["function"]["name"] == "draft_text_intake" for tool in tools):
                prompt += (
                    "\n\n文本记餐路由：如果用户明确要求登记某一餐，或陈述自己已经吃喝的内容，"
                    "调用 draft_text_intake。即使没说具体食物或份量也调用，由工具追问。"
                    "例如‘帮我记录早餐’应调用。纯咨询、建议、未来计划和假设直接聊天，"
                    "例如‘早餐可以不吃吗’不要调用。"
                    "仅在用户正在回答上一条记餐追问时设置 continue_previous_draft=true。"
                )
            if local_guardrail:
                prompt = f"{prompt}\n\n本地安全约束：\n{local_guardrail}"
            system_message = {"role": "system", "content": prompt}
            trimmed = self._trim_messages_to_prompt_budget(system_message, messages)
            response = await asyncio.to_thread(
                create_chat_completion,
                self.client,
                messages=[system_message, *trimmed],
                temperature=0.1,
                max_tokens=256,
                stream=False,
                tools=tools,
                tool_choice="auto",
            )
            choice_msg = response.choices[0].message if getattr(response, "choices", None) else None
            tool_calls = getattr(choice_msg, "tool_calls", None) if choice_msg else None
            if not tool_calls:
                return None
            first = tool_calls[0]
            fn = getattr(first, "function", None)
            name = getattr(fn, "name", None)
            raw_args = getattr(fn, "arguments", "{}") or "{}"
            if not name:
                return None
            parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else (raw_args or {})
            return {"name": str(name), "arguments": parsed_args if isinstance(parsed_args, dict) else {}}
        except Exception as error:
            logger.debug("Agent tool selection failed (%s)", type(error).__name__)
            return None

    async def chat(
        self,
        messages: List[Dict[str, Any]],
        user: User,
        conditions: List[HealthCondition],
        stream: bool = False,
        local_guardrail: Optional[str] = None,
        today_intake_context: Optional[str] = None,
        metrics: Optional[dict[str, Any]] = None,
    ) -> Union[AsyncGenerator[str, None], str]:
        """
        与豆包对话

        Args:
            messages: 对话历史
            user: 当前用户
            conditions: 用户健康状况
            stream: 是否流式返回

        Returns:
            AI 回复内容
        """
        await self._ensure_initialized()

        prompt_start = time.perf_counter()
        user_context = self._build_user_context(user, conditions)
        if today_intake_context:
            user_context = f"{user_context}\n\n当日实际饮食记录与剩余额度：\n{today_intake_context}"
        prompt = SYSTEM_PROMPT.format(user_context=user_context)
        if local_guardrail:
            prompt = (
                f"{prompt}\n\n"
                "## 七、本地规则与知识库优先约束\n"
                f"{local_guardrail}\n"
                "- 若本地命中 LIMIT 或 AVOID，绝不可放宽结论。\n"
                "- 你只能解释原因、补充替代建议或说明适用条件。"
            )
        system_message = {"role": "system", "content": prompt}

        trimmed_messages = self._trim_messages_to_prompt_budget(system_message, messages)
        full_messages = [system_message] + trimmed_messages
        if metrics is not None:
            metrics["prompt_build_ms"] = round((time.perf_counter() - prompt_start) * 1000, 2)
            metrics["prompt_chars"] = sum(self._message_content_chars(message) for message in full_messages)
            metrics["message_count"] = len(full_messages)

        if stream:
            return self._stream_chat(full_messages, metrics=metrics)
        else:
            return await self._sync_chat(full_messages, metrics=metrics)

    async def complete_with_tools(
        self,
        *,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
        temperature: float = 0.2,
        max_tokens: int = 700,
    ) -> Dict[str, Any]:
        """Single ReAct reasoning step returning assistant text, tool_calls, and token usage."""
        await self._ensure_initialized()
        response = await asyncio.to_thread(
            self._create_chat_completion,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            stream=False,
            tools=tools,
            tool_choice="auto" if tools else None,
        )
        msg = response.choices[0].message if getattr(response, "choices", None) else None
        raw_calls = getattr(msg, "tool_calls", None) or []
        parsed_calls: List[Dict[str, Any]] = []
        for idx, tc in enumerate(raw_calls):
            fn = getattr(tc, "function", None)
            name = getattr(fn, "name", None)
            raw_args = getattr(fn, "arguments", "{}") or "{}"
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else (raw_args or {})
            except Exception:
                args = {}
            if name:
                parsed_calls.append(
                    {
                        "id": str(getattr(tc, "id", None) or f"call_{idx}_{name}"),
                        "name": str(name),
                        "arguments": args if isinstance(args, dict) else {},
                    }
                )
        usage_obj = getattr(response, "usage", None)
        usage = {
            "prompt_tokens": int(getattr(usage_obj, "prompt_tokens", 0) or 0),
            "completion_tokens": int(getattr(usage_obj, "completion_tokens", 0) or 0),
            "total_tokens": int(getattr(usage_obj, "total_tokens", 0) or 0),
        }
        return {
            "content": str(getattr(msg, "content", "") or ""),
            "tool_calls": parsed_calls,
            "usage": usage,
            "model": getattr(response, "model", None) or settings.main_agent_model,
        }

    async def stream_with_usage(
        self,
        messages: List[Dict[str, Any]],
        *,
        temperature: float = 0.6,
        max_tokens: Optional[int] = None,
        usage_out: Optional[Dict[str, int]] = None,
    ) -> AsyncGenerator[str, None]:
        """Stream final assistant tokens while capturing upstream token usage if returned."""
        await self._ensure_initialized()
        token_cap = max_tokens or max(settings.doubao_chat_max_tokens, 650)
        stream = await asyncio.to_thread(
            self._create_chat_completion,
            messages=messages,
            temperature=temperature,
            max_tokens=token_cap,
            stream=True,
            include_usage=True,
        )

        def _next_event():
            try:
                chunk = next(stream)
            except StopIteration:
                return None, None
            text = ""
            if getattr(chunk, "choices", None) and chunk.choices[0].delta and chunk.choices[0].delta.content:
                text = chunk.choices[0].delta.content
            u = getattr(chunk, "usage", None)
            u_dict = None
            if u is not None:
                u_dict = {
                    "prompt_tokens": int(getattr(u, "prompt_tokens", 0) or 0),
                    "completion_tokens": int(getattr(u, "completion_tokens", 0) or 0),
                    "total_tokens": int(getattr(u, "total_tokens", 0) or 0),
                }
            return text, u_dict

        while True:
            text, u_dict = await asyncio.to_thread(_next_event)
            if text is None:
                break
            if u_dict is not None and usage_out is not None:
                usage_out.update(u_dict)
            if text:
                yield text

    async def _sync_chat(
        self,
        messages: List[Dict[str, Any]],
        *,
        metrics: Optional[dict[str, Any]] = None,
    ) -> str:
        """同步对话"""
        if metrics is not None:
            metrics["max_tokens"] = settings.doubao_chat_max_tokens
        return await self.generate_text(
            messages,
            temperature=0.7,
            max_tokens=settings.doubao_chat_max_tokens,
            metrics=metrics,
        )

    async def _stream_chat(
        self,
        messages: List[Dict[str, Any]],
        *,
        metrics: Optional[dict[str, Any]] = None,
    ) -> AsyncGenerator[str, None]:
        """流式对话"""
        start = time.perf_counter()
        response_chars = 0
        first_chunk_seen = False
        if metrics is not None:
            metrics["max_tokens"] = settings.doubao_chat_max_tokens
        try:
            stream = await asyncio.to_thread(
                self._create_chat_completion,
                messages=messages,
                temperature=0.7,
                max_tokens=settings.doubao_chat_max_tokens,
                stream=True
            )

            while True:
                content = await asyncio.to_thread(self._next_stream_content, stream)
                if content is None:
                    break
                if not content:
                    continue
                response_chars += len(content)
                if content and not first_chunk_seen:
                    first_chunk_seen = True
                    if metrics is not None:
                        metrics["doubao_first_chunk_ms"] = round((time.perf_counter() - start) * 1000, 2)
                yield content
            if metrics is not None:
                metrics.setdefault("doubao_first_chunk_ms", None)
                metrics["doubao_total_ms"] = round((time.perf_counter() - start) * 1000, 2)
                metrics["response_chars"] = response_chars
        except Exception as e:
            logger.warning("Agent streaming request failed (%s)", type(e).__name__)
            if metrics is not None:
                metrics.setdefault("doubao_first_chunk_ms", None)
                metrics["doubao_total_ms"] = round((time.perf_counter() - start) * 1000, 2)
                metrics["response_chars"] = response_chars
                metrics["doubao_error"] = e.__class__.__name__
            raise RuntimeError(self._format_cloud_error(e)) from None

    @staticmethod
    def _next_stream_content(stream) -> Optional[str]:
        try:
            chunk = next(stream)
        except StopIteration:
            return None
        if chunk.choices and chunk.choices[0].delta.content:
            return chunk.choices[0].delta.content
        return ""

    @staticmethod
    def _extract_json_object(content: str) -> Dict[str, Any]:
        """Parse a JSON object from plain text or a markdown fenced block."""
        raw = content.strip()
        if "```json" in raw:
            raw = raw.split("```json", 1)[1].split("```", 1)[0]
        elif "```" in raw:
            raw = raw.split("```", 1)[1].split("```", 1)[0]

        raw = raw.strip()
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            start = raw.find("{")
            end = raw.rfind("}")
            if start >= 0 and end > start:
                return json.loads(raw[start : end + 1])
            raise

    async def recognize_food(
        self,
        image_base64: str,
        user: User,
        conditions: List[HealthCondition],
        image_type: str = "jpeg",
        user_prompt: Optional[str] = None,
        fast: bool = False,
    ) -> tuple[List[FoodRecognitionResult], str]:
        """
        识别食物图片

        Args:
            image_base64: Base64 编码的图片
            image_type: 图片类型，如 jpeg/png/webp
            user: 当前用户
            conditions: 用户健康状况

        Returns:
            (识别结果列表, AI 对话式回复)
        """
        await self._ensure_initialized()

        user_context = self._build_user_context(user, conditions)

        # 获取过敏源列表用于警告
        allergies = [c.title for c in conditions if self._enum_value(c.condition_type) == "ALLERGY"]
        allergy_warning = f"用户对以下食物过敏：{', '.join(allergies)}" if allergies else ""
        user_prompt_block = (user_prompt or "").strip()
        user_prompt_section = f"\n用户随图片补充的提示词：{user_prompt_block}\n请优先结合这段提示词理解图片，例如食材名称、份量、烹饪方式、用户想重点分析的问题。" if user_prompt_block else ""

        if fast:
            recognition_prompt = f"""识别图片中的食物，并只返回可解析 JSON，不要输出 Markdown。

{allergy_warning}{user_prompt_section}

JSON 格式：
{{
  "foods": [
    {{
      "food_name": "食物名称",
      "confidence": 0.0,
      "estimated_portion": "约150g/1份",
      "amount_text": "约150g/1份",
      "ingredients": ["主要食材"],
      "cooking_method": "清蒸/清炒/油炸/未知",
      "nutrition": {{
        "calories": 0,
        "sodium": 0,
        "purine": 0,
        "protein": null,
        "carbs": null,
        "fat": null,
        "fiber": null,
        "sugar": null
      }},
      "category": "STAPLE/MEAT/VEG/DRINK/SNACK",
      "allergen_tags": [],
      "risk_tags": [],
      "health_tips": "一句话建议",
      "warnings": []
    }}
  ],
  "ai_response": "一句话总体评价"
}}

用户健康档案：
{user_context}
"""
        else:
            recognition_prompt = f"""请仔细分析这张食物图片，识别其中的所有食物，并提供详细的营养分析。

{allergy_warning}{user_prompt_section}

请以 JSON 格式返回分析结果，格式如下：
{{
    "foods": [
        {{
            "food_name": "食物名称",
            "confidence": 0.95,
            "estimated_portion": "估算份量（如：约150g）",
            "amount_text": "结构化录入使用的份量文本（如：约150g）",
            "ingredients": ["主要食材1", "主要食材2"],
            "cooking_method": "烹调方式，如清炒/红烧/油炸/清蒸",
            "nutrition": {{
                "calories": 热量(kcal),
                "sodium": 钠含量(mg),
                "purine": 嘌呤含量(mg),
                "protein": 蛋白质(g),
                "carbs": 碳水化合物(g),
                "fat": 脂肪(g),
                "fiber": 膳食纤维(g),
                "sugar": 糖(g，可为空)
            }},
            "category": "STAPLE/MEAT/VEG/DRINK/SNACK",
            "allergen_tags": ["过敏原标签，可为空"],
            "risk_tags": ["风险标签，如high_sugar/high_sodium"],
            "health_tips": "针对用户健康状况的建议",
            "warnings": ["警告信息列表，如过敏警告"]
        }}
    ],
    "ai_response": "以食鉴AI身份给出的对话式回复，包含对这顿饭的整体评价和建议"
}}

用户健康档案：
{user_context}
"""

        try:
            content = await self.generate_with_image(
                prompt=recognition_prompt,
                image_base64=image_base64,
                image_type=image_type,
                temperature=0.2 if fast else 0.3,
                max_tokens=settings.doubao_vision_fast_max_tokens if fast else settings.doubao_vision_max_tokens,
            )

            # 尝试解析 JSON
            try:
                result = self._extract_json_object(content)

                foods = []
                for f in result.get("foods", []):
                    nutrition_payload = f.get("nutrition") or {
                        "calories": f.get("calories", 0),
                        "sodium": f.get("sodium", 0),
                        "purine": f.get("purine", 0),
                        "protein": f.get("protein"),
                        "carbs": f.get("carbs"),
                        "fat": f.get("fat"),
                        "fiber": f.get("fiber"),
                        "sugar": f.get("sugar"),
                    }
                    nutrition_payload.setdefault("calories", 0)
                    nutrition_payload.setdefault("sodium", 0)
                    nutrition_payload.setdefault("purine", 0)
                    portion = f.get("estimated_portion") or f.get("amount_text") or "1份"
                    foods.append(
                        FoodRecognitionResult(
                            food_name=f.get("food_name", "未命名食物"),
                            confidence=f.get("confidence", 0.8),
                            estimated_portion=portion,
                            amount_text=f.get("amount_text") or portion,
                            ingredients=f.get("ingredients", []),
                            cooking_method=f.get("cooking_method"),
                            nutrition=NutritionInfo(**nutrition_payload),
                            category=f.get("category", "STAPLE"),
                            allergen_tags=f.get("allergen_tags", []),
                            risk_tags=f.get("risk_tags", []),
                            health_tips=f.get("health_tips"),
                            warnings=f.get("warnings", [])
                        )
                    )

                ai_response = result.get("ai_response", "识别完成，请查看营养分析。")

                if foods and settings.agent_vision_model:
                    ai_response = await self._summarize_recognized_food(foods, user_prompt) or ai_response
                return foods, ai_response

            except json.JSONDecodeError:
                # JSON 解析失败，返回原始文本
                return [], content

        except Exception as e:
            logger.warning("Agent food recognition failed (%s)", type(e).__name__)
            return [], f"食物识别失败：{self._format_cloud_error(e)}"


    async def _summarize_recognized_food(
        self, foods: List[FoodRecognitionResult], user_prompt: Optional[str],
    ) -> Optional[str]:
        # The chat model gets structured text only.
        fields = {"food_name", "estimated_portion", "ingredients", "cooking_method", "nutrition", "warnings"}
        payload = {
            "foods": [food.model_dump(mode="json", include=fields) for food in foods],
            "question": user_prompt or "",
        }
        try:
            response = await asyncio.to_thread(
                self._create_chat_completion,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "你是食鉴 Agent。根据识图结果和用户问题，用简短中文回复。"
                            "仅使用提供的食物与数值，保留已有警告，不补造食材或营养数值。"
                            "提醒用户确认估算份量，不披露底层模型或配置。"
                        ),
                    },
                    {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
                ],
                temperature=0.2,
                max_tokens=settings.doubao_chat_max_tokens,
            )
            content = response.choices[0].message.content
            return content.strip() if content else None
        except Exception as error:
            logger.warning("Agent photo summary failed (%s)", type(error).__name__)
            return None


# 单例实例
doubao_service = DoubaoAIService()
