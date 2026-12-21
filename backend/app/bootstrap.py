import asyncio
from getpass import getpass

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.db.connection import database_url
from app.db.models import User
from app.domain.accounts import Credentials, passwords


async def bootstrap(s: AsyncSession, account: str, password: str) -> bool:
    fields = Credentials(account=account, password=password)
    if await s.scalar(select(User.id).limit(1)) is not None:
        return False
    # Different names still compete for the same primary key.
    s.add(
        User(
            id=1,
            email=fields.account,
            hashed_password=passwords.hash(fields.password),
            is_superuser=True,
        )
    )
    try:
        await s.commit()
    except IntegrityError:
        await s.rollback()
        return False
    return True


async def main():
    engine = create_async_engine(database_url(), hide_parameters=True)
    try:
        async with AsyncSession(engine) as s:
            if not await bootstrap(s, input("Account: "), getpass("Temporary password: ")):
                raise SystemExit("Already initialized")
    except ValueError:
        raise SystemExit("Invalid account or password length") from None
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
