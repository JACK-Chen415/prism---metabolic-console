"""Run on a migrated, seeded MySQL course database with PRISM_TEST_MYSQL=1."""
import asyncio
import os
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError

from app.core.config import settings
from app.core.database import async_session_maker, engine
from app.main import app
from app.models.knowledge import CatalogCategory, DiseaseFoodRule, FoodItem
from app.models.user import User
from app.schemas.user import UserRegister
from app.seed.course_accounts import create_account


@pytest.mark.asyncio
@pytest.mark.skipif(os.getenv("PRISM_TEST_MYSQL") != "1", reason="opt-in MySQL integration test")
async def test_mysql_catalog_auth_meals_and_constraints(monkeypatch):
    assert settings.database_url.startswith("mysql+")
    suffix = uuid4().hex[:8]
    category = f"TEST_{suffix.upper()}"
    food = f"test-{suffix}"
    phones = ["139" + str((int(suffix, 16) + i) % 10**8).zfill(8) for i in range(2)]
    password = f"Prism-{suffix}"
    accounts = [UserRegister(phone=phone, password=password, nickname="课设测试") for phone in phones]
    created_phones = []
    day = "2026-12-05"
    try:
        async with async_session_maker() as session:
            assert (await session.scalar(text("SELECT VERSION()"))).startswith("8.4.")
            assert (await session.scalar(text("SELECT @@character_set_connection"))) == "utf8mb4"
            assert (await session.scalar(text("SELECT ENGINE FROM information_schema.TABLES WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'food_items'"))) == "InnoDB"
            referenced_food = await session.scalar(select(DiseaseFoodRule.food_code).limit(1))
            assert referenced_food is not None
            precision = await session.scalar(text(
                "SELECT DATETIME_PRECISION FROM information_schema.COLUMNS WHERE "
                "TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'meals' AND COLUMN_NAME = 'created_at'"
            ))
            assert precision == 6

        async with async_session_maker() as session:
            session.add(FoodItem(food_code=food, name_zh="非法测试", category=category))
            with pytest.raises(IntegrityError):
                await session.flush()
            await session.rollback()

        for idx, account in enumerate(accounts):
            await create_account(account, admin=idx == 0)
            created_phones.append(account.phone)

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test/api") as client:
            async def log_in(phone):
                response = await client.post("auth/login", json={"phone": phone, "password": password})
                assert response.status_code == 200, response.text
                return {"Authorization": "Bearer " + response.json()["tokens"]["access_token"]}

            bad = await client.post("auth/login", json={"phone": phones[0], "password": "wrong-password"})
            assert bad.status_code == 401
            admin, user = [await log_in(phone) for phone in phones]
            monkeypatch.setattr(settings, "enable_local_verification_codes", False)
            send = {"phone": phones[1], "purpose": "login"}
            assert (await client.post("auth/send-code", json=send)).status_code == 403
            monkeypatch.setattr(settings, "enable_local_verification_codes", True)
            assert (await client.post("auth/send-code", json=send)).status_code == 200
            assert (await client.post("auth/send-code", json={**send, "phone": phones[0]})).status_code == 403
            attempt = {"phone": phones[0], "code": "123456"}
            assert (await client.post("auth/login-code", json=attempt)).status_code == 403
            assert (await client.post("auth/reset-password", json={**attempt, "new_password": password})).status_code == 403
            profile = await client.put("auth/me", json={"nickname": "演示同学", "age": 22, "height": 175, "weight": 65, "gender": "MALE"}, headers=user)
            assert profile.status_code == 200, profile.text
            user = await log_in(phones[1])
            assert (await client.get("auth/me", headers=user)).json()["nickname"] == "演示同学"
            assert (await client.get("auth/daily-targets", headers=user)).json()["calories"] > 0

            payload = {"category_code": category, "name_zh": "自建水果"}
            assert (await client.post("knowledge/categories", json=payload, headers=user)).status_code == 403
            assert (await client.post("knowledge/categories", json=payload, headers=admin)).status_code == 201
            assert (await client.post("knowledge/categories", json=payload, headers=admin)).status_code == 409
            assert (await client.put(f"knowledge/categories/{category}", json={"name_zh": "自建果品"}, headers=admin)).status_code == 200

            food_data = {"food_code": food, "name_zh": "测试香梨", "category": category,
                         "aliases": ["试验梨"], "calories_per_100g": 40, "nutrition_source": "虚构验收数据"}
            assert (await client.post("knowledge/foods", json=food_data, headers=user)).status_code == 403
            invalid_food = {**food_data, "calories_per_100g": 1e100}
            assert (await client.post("knowledge/foods", json=invalid_food, headers=admin)).status_code == 422
            assert (await client.post("knowledge/foods", json=food_data, headers=admin)).status_code == 201
            assert (await client.post("knowledge/foods", json=food_data, headers=admin)).status_code == 409
            assert (await client.delete(f"knowledge/categories/{category}", headers=admin)).status_code == 409
            found = await client.get("knowledge/foods", params={"q": "试验梨", "category": category}, headers=user)
            assert [item["food_code"] for item in found.json()] == [food]
            detail = await client.get(f"knowledge/foods/{food}", headers=user)
            assert detail.json()["nutrition_source"] == "虚构验收数据"
            assert detail.json()["sodium_per_100g"] is None
            food_data["name_zh"] = "已修改香梨"
            assert (await client.put(f"knowledge/foods/{food}", json=food_data, headers=admin)).status_code == 200
            assert (await client.get(f"knowledge/foods/{food}", headers=user)).json()["name_zh"] == "已修改香梨"
            assert (await client.delete(f"knowledge/foods/{referenced_food}", headers=admin)).status_code == 409
            assert (await client.delete(f"knowledge/foods/{food}", headers=admin)).status_code == 204
            assert (await client.get(f"knowledge/foods/{food}", headers=user)).status_code == 404
            assert (await client.delete(f"knowledge/categories/{category}", headers=admin)).status_code == 204

            meal = {"client_id": str(uuid4()), "name": "测试米饭", "portion": "100克",
                    "record_date": day, "meal_type": "LUNCH", "category": "STAPLE", "calories": 116}
            saved = await client.post("meals", json=meal, headers=user)
            assert saved.status_code == 201, saved.text
            created = datetime.fromisoformat(saved.json()["created_at"].replace("Z", "+00:00"))
            assert created.utcoffset() == timezone.utc.utcoffset(None)
            meal_url = f"meals/{saved.json()['id']}"
            assert (await client.get(meal_url, headers=admin)).status_code == 403
            assert (await client.put(meal_url, json={"calories": 120}, headers=user)).status_code == 200
            assert (await client.get("meals/summary", params={"target_date": day}, headers=admin)).json()["meal_count"] == 0
            total = (await client.get("meals/summary", params={"target_date": day}, headers=user)).json()
            async with async_session_maker() as session:
                expected = await session.scalar(text(
                    "SELECT SUM(calories) FROM meals JOIN users ON users.id = meals.user_id "
                    "WHERE users.phone=:phone AND meals.record_date=:day"
                ), {"phone": phones[1], "day": day})
            assert total["total_calories"] == expected == 120
            assert (await client.delete(meal_url, headers=user)).status_code == 200
            assert (await client.get("meals/summary", params={"target_date": day}, headers=user)).json()["meal_count"] == 0

            sync = {"meals": [meal, meal], "last_sync_at": "2030-01-01T00:00:00Z"}
            uploaded = (await client.post("meals/sync", json=sync, headers=user)).json()
            assert uploaded["synced_count"] == 1
            assert [item["client_id"] for item in uploaded["server_meals"]] == [meal["client_id"]]
            retry = (await client.post("meals/sync", json=sync, headers=user)).json()
            assert retry["synced_count"] == 0
            assert retry["conflicts"] == [meal["client_id"]]
            assert [item["client_id"] for item in retry["server_meals"]] == [meal["client_id"]]
            assert (await client.post("meals/sync", json=sync, headers=admin)).json()["synced_count"] == 1
            concurrent_meal = {**meal, "client_id": str(uuid4())}
            responses = await asyncio.gather(*[
                client.post("meals/sync", json={"meals": [concurrent_meal]}, headers=user)
                for _ in range(2)
            ])
            assert all(response.status_code == 200 for response in responses)
            assert sorted(response.json()["synced_count"] for response in responses) == [0, 1]
    finally:
        async with async_session_maker.begin() as session:
            await session.execute(delete(FoodItem).where(FoodItem.food_code == food))
            await session.execute(delete(CatalogCategory).where(CatalogCategory.category_code == category))
            await session.execute(delete(User).where(User.phone.in_(created_phones)))
        await engine.dispose()
