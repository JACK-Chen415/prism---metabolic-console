"""Create a local demonstration account using credentials supplied by the operator."""
import argparse
import asyncio
from getpass import getpass

from sqlalchemy import select

from app.core.database import async_session_maker, close_db
from app.core.security import get_password_hash
from app.models.user import User
from app.schemas.user import UserRegister


async def create_account(account: UserRegister, *, admin: bool) -> None:
    async with async_session_maker.begin() as session:
        user = await session.scalar(select(User).where(User.phone == account.phone))
        if user is not None:
            raise SystemExit("该手机号已存在，请使用另一个演示账号")
        session.add(User(
            phone=account.phone,
            password_hash=get_password_hash(account.password),
            nickname=account.nickname,
            is_admin=admin,
        ))


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phone", required=True)
    parser.add_argument("--nickname", required=True)
    parser.add_argument("--admin", action="store_true")
    args = parser.parse_args()
    try:
        account = UserRegister(phone=args.phone, password=getpass("演示账号密码："), nickname=args.nickname)
        await create_account(account, admin=args.admin)
    finally:
        await close_db()
    print("演示账号已创建")


if __name__ == "__main__":
    asyncio.run(main())
