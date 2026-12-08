"""MCP Client Bridge (official `mcp` SDK) and allowlisted external food nutrition lookup."""

from __future__ import annotations

import json
import logging
from pathlib import Path
import time
from typing import Any, Dict, List, Optional

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from app.services.chat_tools import _agent_step, _round1, _tool_knowledge_payload

logger = logging.getLogger(__name__)

_DEFAULT_SERVERS_CONFIG = Path(__file__).resolve().parents[3] / ".runtime" / "mcp_servers.json"
_ALLOWED_EXTERNAL_HOSTS = {"world.openfoodfacts.org"}
_CACHE_TTL_SECONDS = 3600


class MCPClientBridge:
    """Connects to optional configured external stdio MCP servers via official MCP SDK."""

    def __init__(self, config_path: Optional[Path] = None) -> None:
        self.config_path = config_path or _DEFAULT_SERVERS_CONFIG
        self._tool_cache: Optional[List[Dict[str, Any]]] = None

    def load_server_configs(self) -> Dict[str, Dict[str, Any]]:
        if not self.config_path.exists():
            return {}
        try:
            payload = json.loads(self.config_path.read_text(encoding="utf-8"))
            servers = payload.get("mcpServers") if isinstance(payload, dict) else {}
            return servers if isinstance(servers, dict) else {}
        except Exception:
            logger.warning("Failed to parse mcp_servers.json", exc_info=True)
            return {}

    async def list_external_tools(self) -> List[Dict[str, Any]]:
        if self._tool_cache is not None:
            return self._tool_cache
        servers = self.load_server_configs()
        discovered: List[Dict[str, Any]] = []
        for server_name, cfg in servers.items():
            cmd = cfg.get("command")
            if not cmd:
                continue
            params = StdioServerParameters(
                command=str(cmd),
                args=[str(a) for a in (cfg.get("args") or [])],
                env=cfg.get("env") if isinstance(cfg.get("env"), dict) else None,
            )
            try:
                async with stdio_client(params) as (read_stream, write_stream):
                    async with ClientSession(read_stream, write_stream) as session:
                        await session.initialize()
                        tools_resp = await session.list_tools()
                        for tool in getattr(tools_resp, "tools", []) or []:
                            discovered.append(
                                {
                                    "server_name": server_name,
                                    "name": f"mcp__{server_name}__{tool.name}",
                                    "remote_name": tool.name,
                                    "description": tool.description or f"External MCP tool ({server_name})",
                                    "inputSchema": getattr(tool, "inputSchema", None)
                                    or {"type": "object", "properties": {}},
                                }
                            )
            except Exception:
                logger.warning("Failed to list tools from MCP server %s", server_name, exc_info=True)
        self._tool_cache = discovered
        return discovered

    async def call_external_tool(
        self,
        *,
        server_name: str,
        remote_name: str,
        arguments: Dict[str, Any],
    ) -> Dict[str, Any]:
        servers = self.load_server_configs()
        cfg = servers.get(server_name)
        if not cfg or not cfg.get("command"):
            raise ValueError(f"MCP server '{server_name}' is not configured")
        params = StdioServerParameters(
            command=str(cfg["command"]),
            args=[str(a) for a in (cfg.get("args") or [])],
            env=cfg.get("env") if isinstance(cfg.get("env"), dict) else None,
        )
        async with stdio_client(params) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                result = await session.call_tool(remote_name, arguments=arguments)
                texts = [
                    getattr(part, "text", str(part))
                    for part in (getattr(result, "content", None) or [])
                ]
                return {"text": "\n".join(texts)}


mcp_client_bridge = MCPClientBridge()

_EXTERNAL_FOOD_CACHE: Dict[str, tuple[float, Dict[str, Any]]] = {}


async def external_food_lookup(query: str) -> Dict[str, Any]:
    """Fallback adapter querying Open Food Facts under strict host allowlist when local 158 foods miss."""
    clean_query = (query or "").strip()
    if not clean_query:
        return {
            "markdown": "请提供需要查询的食品名称或品牌关键词。",
            "items": [],
            "knowledge": _tool_knowledge_payload(sources=["外部公开营养库 (Open Food Facts)"]),
            "agent_steps": [_agent_step("external_food_lookup", "外部营养库补充查询", "空关键词")],
        }

    cached = _EXTERNAL_FOOD_CACHE.get(clean_query.lower())
    if cached and (time.monotonic() - cached[0]) < _CACHE_TTL_SECONDS:
        return cached[1]

    url = "https://world.openfoodfacts.org/cgi/search.pl"
    host = "world.openfoodfacts.org"
    if host not in _ALLOWED_EXTERNAL_HOSTS:
        raise RuntimeError("External host not allowlisted")

    items: List[Dict[str, Any]] = []
    error_note: Optional[str] = None
    try:
        async with httpx.AsyncClient(timeout=6.0, follow_redirects=False) as client:
            resp = await client.get(
                url,
                params={
                    "search_terms": clean_query,
                    "search_simple": 1,
                    "action": "process",
                    "json": 1,
                    "page_size": 5,
                    "fields": "product_name,product_name_zh,brands,nutriments",
                },
            )
            resp.raise_for_status()
            payload = resp.json()
            for prod in (payload.get("products") or [])[:4]:
                nutr = prod.get("nutriments") or {}
                name = prod.get("product_name_zh") or prod.get("product_name") or clean_query
                kcal = nutr.get("energy-kcal_100g")
                protein = nutr.get("proteins_100g")
                carbs = nutr.get("carbohydrates_100g")
                fat = nutr.get("fat_100g")
                sodium_g = nutr.get("sodium_100g")
                sodium_mg = round(float(sodium_g) * 1000, 1) if sodium_g is not None else None
                if kcal is None and protein is None and fat is None:
                    continue
                items.append(
                    {
                        "name": str(name).strip(),
                        "brands": prod.get("brands") or "",
                        "calories_per_100g": _round1(kcal) if kcal is not None else None,
                        "protein_per_100g": _round1(protein) if protein is not None else None,
                        "carbs_per_100g": _round1(carbs) if carbs is not None else None,
                        "fat_per_100g": _round1(fat) if fat is not None else None,
                        "sodium_per_100g": sodium_mg,
                    }
                )
    except Exception as exc:
        error_note = f"外部公开库暂时不可达（{exc.__class__.__name__}），请以本地 158 项权威食物库为准。"

    if items:
        lines = [f"### 外部公开营养库补充检索（Open Food Facts · 「{clean_query}」）", ""]
        for it in items:
            brand = f"（{it['brands']}）" if it["brands"] else ""
            lines.append(
                f"- **{it['name']}**{brand}：每100g 热量 {it['calories_per_100g'] if it['calories_per_100g'] is not None else '未知'} kcal"
                f" · 蛋白 {it['protein_per_100g'] if it['protein_per_100g'] is not None else '未知'}g"
                f" · 钠 {it['sodium_per_100g'] if it['sodium_per_100g'] is not None else '未知'}mg"
            )
        lines.append("")
        lines.append("> 注：以上为外部公开众包营养库补充数据，具体钠/嘌呤请优先以包装营养标签及本地权威库为准。")
        md = "\n".join(lines)
    else:
        md = error_note or f"在 Open Food Facts 公开库中也未检索到「{clean_query}」的完整每 100g 营养标签数据。"

    result = {
        "markdown": md,
        "items": items,
        "knowledge": _tool_knowledge_payload(sources=["Open Food Facts 外部公开营养库（补充参考）"]),
        "agent_steps": [
            _agent_step("external_food_lookup", "外部公开营养库补充检索", f"命中 {len(items)} 条"),
        ],
    }
    if items:
        _EXTERNAL_FOOD_CACHE[clean_query.lower()] = (time.monotonic(), result)
    return result
