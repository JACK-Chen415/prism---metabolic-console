import asyncio
from types import SimpleNamespace

import pytest

from app.models.chat import ChatMessage, MessageRole
from app.models.knowledge import RecommendationLevel
from app.models.user import User
from app.core.config import Settings
from app.services import _ai_helpers, ai_service
from app.services.knowledge.severity import pick_strictest_recommendation_level
from app.services.ai_service import DoubaoAIService


def test_message_role_enum_uses_persisted_lowercase_values() -> None:
    enum_type = ChatMessage.__table__.c.role.type
    assert enum_type.enums == [member.value for member in MessageRole]


def test_format_cloud_error_connection_message_is_actionable(monkeypatch) -> None:
    monkeypatch.setattr(_ai_helpers, "settings", Settings(_env_file=None))
    message = DoubaoAIService._format_cloud_error(RuntimeError("Connection error., request_id: abc"))
    assert "AI 云端服务当前不可达" in message
    assert "request_id: abc" in message


def test_format_cloud_error_access_denied_message_is_actionable(monkeypatch) -> None:
    monkeypatch.setattr(_ai_helpers, "settings", Settings(_env_file=None))
    message = DoubaoAIService._format_cloud_error(
        RuntimeError("Error code: 403 - {'error': {'code': 'AccessDenied', 'type': 'Forbidden'}}")
    )
    assert "无访问权限" in message


def test_main_doubao_model_prefers_unified_multimodal_model() -> None:
    settings = Settings(_env_file=None, doubao_model="main-multimodal", doubao_endpoint_id="legacy-text")
    assert settings.main_doubao_model == "main-multimodal"


def test_main_doubao_model_keeps_legacy_text_endpoint_fallback() -> None:
    settings = Settings(_env_file=None, doubao_endpoint_id="legacy-main")
    assert settings.main_doubao_model == "legacy-main"


def test_agent_uses_custom_endpoint_and_model_as_a_pair(monkeypatch) -> None:
    import openai

    config = Settings(
        _env_file=None,
        ark_api_key="legacy-key",
        doubao_model="legacy-model",
        agent_api_key="test-agent-key",
        agent_base_url="https://example.invalid/v1",
        agent_model="test-vision-model",
    )
    constructor_args = {}
    completion_args = {}

    def create(**kwargs):
        completion_args.update(kwargs)

    def make_client(**kwargs):
        constructor_args.update(kwargs)
        return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))

    monkeypatch.setattr(openai, "OpenAI", make_client)
    monkeypatch.setattr(ai_service, "settings", config)
    monkeypatch.setattr(_ai_helpers, "settings", config)

    async def use_agent():
        service = DoubaoAIService()
        await service._ensure_initialized()
        service._create_chat_completion(messages=[], temperature=0.2, max_tokens=100)

    asyncio.run(use_agent())

    assert constructor_args["api_key"] == "test-agent-key"
    assert constructor_args["base_url"] == "https://example.invalid/v1"
    assert completion_args["model"] == "test-vision-model"


def test_food_recognition_hands_structured_results_to_chat_without_image(monkeypatch) -> None:
    import openai

    config = Settings(
        _env_file=None,
        agent_api_key="test-agent-key",
        agent_base_url="https://example.invalid/v1",
        agent_model="test-flash",
        agent_vision_model="test-vision",
        agent_chat_disable_thinking=True,
    )
    calls = []

    def create(**kwargs):
        calls.append(kwargs)
        content = (
            '{"foods":[{"food_name":"米饭","estimated_portion":"150g"}],"ai_response":"识图摘要"}'
            if kwargs["model"] == "test-vision" else "已识别米饭约150克，请确认份量。"
        )
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setattr(openai, "OpenAI", lambda **kwargs: client)
    monkeypatch.setattr(ai_service, "settings", config)
    monkeypatch.setattr(_ai_helpers, "settings", config)

    async def recognize():
        return await DoubaoAIService().recognize_food(
            image_base64="test-image-bytes", user=User(), conditions=[], fast=True,
        )

    foods, reply = asyncio.run(recognize())

    assert foods[0].estimated_portion == "150g"
    assert reply == "已识别米饭约150克，请确认份量。"
    vision, chat = calls
    assert vision["model"] == "test-vision"
    assert vision["messages"][0]["content"][0]["type"] == "image_url"
    assert "extra_body" not in vision
    assert chat["model"] == "test-flash"
    assert chat["extra_body"] == {"thinking": {"type": "disabled"}}
    assert "150g" in chat["messages"][-1]["content"]
    assert "test-image-bytes" not in str(chat["messages"])


def test_incomplete_agent_config_cannot_send_its_key_to_legacy_provider() -> None:
    with pytest.raises(ValueError, match="AGENT_BASE_URL"):
        Settings(_env_file=None, agent_api_key="test-agent-key")


def test_custom_endpoint_errors_do_not_expose_provider_details(monkeypatch) -> None:
    config = Settings(
        _env_file=None,
        agent_api_key="test-agent-key",
        agent_base_url="https://example.invalid/v1",
        agent_model="test-vision-model",
    )
    monkeypatch.setattr(_ai_helpers, "settings", config)
    message = DoubaoAIService._format_cloud_error(
        RuntimeError("403: test-agent-key at https://example.invalid/v1 (test-vision-model)")
    )
    assert message == "AI 服务认证失败，请检查后端配置。"


def test_image_data_url_uses_input_media_type() -> None:
    assert DoubaoAIService._image_data_url("abc", "png") == "data:image/png;base64,abc"


def test_agent_prompt_can_render_user_context_and_chart_syntax() -> None:
    prompt = ai_service.SYSTEM_PROMPT.format(user_context="合成档案")
    assert "合成档案" in prompt
    assert '{"label","value","unit","color"}' in prompt


def test_extract_json_object_accepts_markdown_fence() -> None:
    payload = DoubaoAIService._extract_json_object('```json\n{"foods": []}\n```')
    assert payload == {"foods": []}


def test_pick_strictest_recommendation_level_handles_empty_levels() -> None:
    assert pick_strictest_recommendation_level([]) is None
    assert pick_strictest_recommendation_level([SimpleNamespace(recommendation_level=None)]) is None


def test_pick_strictest_recommendation_level_uses_highest_severity() -> None:
    decisions = [
        SimpleNamespace(recommendation_level=RecommendationLevel.RECOMMEND),
        SimpleNamespace(recommendation_level=None),
        SimpleNamespace(recommendation_level=RecommendationLevel.LIMIT),
        SimpleNamespace(recommendation_level=RecommendationLevel.MODERATE),
    ]

    assert pick_strictest_recommendation_level(decisions) == RecommendationLevel.LIMIT
