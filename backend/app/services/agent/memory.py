"""Cross-session user dietary memory management."""

from __future__ import annotations

from typing import List, Optional, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.agent import MemoryCategory, UserMemory

CATEGORY_LABELS = {
    MemoryCategory.PREFERENCE.value: "饮食偏好",
    MemoryCategory.DISLIKE.value: "忌口/不吃",
    MemoryCategory.HABIT.value: "饮食习惯",
    MemoryCategory.GOAL.value: "健康目标",
    MemoryCategory.CLINICAL_NOTE.value: "慢病备注",
}


async def list_active_memories(
    db: AsyncSession,
    user_id: int,
    *,
    limit: int = 12,
) -> List[UserMemory]:
    result = await db.execute(
        select(UserMemory)
        .where(UserMemory.user_id == user_id, UserMemory.is_active.is_(True))
        .order_by(UserMemory.updated_at.desc(), UserMemory.id.desc())
        .limit(limit)
    )
    return list(result.scalars().all())


async def upsert_user_memory(
    db: AsyncSession,
    user_id: int,
    *,
    category: MemoryCategory | str,
    memory_key: str,
    content: str,
    source_session_id: Optional[int] = None,
    confidence: float = 0.9,
) -> UserMemory:
    cat = category if isinstance(category, MemoryCategory) else MemoryCategory(str(category).upper())
    norm_key = "_".join(str(memory_key).strip().lower().split())[:120] or f"mem_{abs(hash(content)) % 100000}"

    existing = (
        await db.execute(
            select(UserMemory).where(
                UserMemory.user_id == user_id,
                UserMemory.memory_key == norm_key,
            )
        )
    ).scalar_one_or_none()

    if existing is not None:
        existing.category = cat
        existing.content = content.strip()
        existing.confidence = float(confidence)
        existing.is_active = True
        if source_session_id is not None:
            existing.source_session_id = source_session_id
        await db.flush()
        await db.refresh(existing)
        return existing

    item = UserMemory(
        user_id=user_id,
        category=cat,
        memory_key=norm_key,
        content=content.strip(),
        confidence=float(confidence),
        source_session_id=source_session_id,
        is_active=True,
    )
    db.add(item)
    await db.flush()
    await db.refresh(item)
    return item


async def delete_user_memory(db: AsyncSession, user_id: int, memory_id: int) -> bool:
    item = (
        await db.execute(
            select(UserMemory).where(UserMemory.id == memory_id, UserMemory.user_id == user_id)
        )
    ).scalar_one_or_none()
    if item is None:
        return False
    await db.delete(item)
    await db.flush()
    return True


def format_memories_for_prompt(memories: Sequence[UserMemory]) -> str:
    if not memories:
        return ""
    lines = []
    for item in memories:
        cat_val = item.category.value if hasattr(item.category, "value") else str(item.category)
        label = CATEGORY_LABELS.get(cat_val, cat_val)
        lines.append(f"- [{label}] {item.content}")
    return "\n".join(lines)
