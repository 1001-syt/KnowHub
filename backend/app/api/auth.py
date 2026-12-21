from typing import Annotated

from app.api.protection import TTL, issue_csrf, reserve, transport
from app.db.connection import db
from app.db.models import LoginToken, User
from app.domain.accounts import Account, Password, passwords
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi_users import BaseUserManager, IntegerIDMixin
from fastapi_users.authentication.strategy.db import DatabaseStrategy
from fastapi_users_db_sqlalchemy import SQLAlchemyUserDatabase
from fastapi_users_db_sqlalchemy.access_token import SQLAlchemyAccessTokenDatabase
from pydantic import BaseModel, Field, TypeAdapter, ValidationError
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

account_adapter = TypeAdapter(Account)
router = APIRouter(prefix="/api/auth")
Session = Annotated[AsyncSession, Depends(db)]
router.get("/csrf")(issue_csrf)


class Manager(IntegerIDMixin, BaseUserManager[User, int]):
    pass


class Login(BaseModel):
    account: str = Field(max_length=320)
    password: str = Field(max_length=128)


def strategy(s):
    return DatabaseStrategy(SQLAlchemyAccessTokenDatabase(s, LoginToken), lifetime_seconds=TTL)


async def current(request: Request, s: Session):
    manager = Manager(SQLAlchemyUserDatabase(s, User))
    user = await strategy(s).read_token(request.cookies.get(transport().cookie_name), manager)
    if not user or not user.is_active:
        raise HTTPException(401)
    return user


Current = Annotated[User, Depends(current)]


@router.post("/login")
async def login(request: Request, fields: Login, s: Session):
    try:
        account = account_adapter.validate_python(fields.account)
    except ValidationError:
        raise HTTPException(401) from None
    counter = await reserve(s, account, request.client.host if request.client else "unknown")
    user = await s.scalar(select(User).where(User.email == account).with_for_update())
    if not user:
        await run_in_threadpool(passwords.hash, fields.password)
        raise HTTPException(401)
    ok, updated = await run_in_threadpool(
        passwords.verify_and_update, fields.password, user.hashed_password
    )
    if not ok or not user.is_active:
        raise HTTPException(401)
    if updated:
        user.hashed_password = updated
    await s.delete(counter)
    token = await strategy(s).write_token(user)
    return await transport().get_login_response(token)


@router.get("/me")
async def me(user: Current):
    return {
        "id": user.id,
        "account": user.email,
        "must_change": user.must_change,
        "admin": user.is_superuser,
    }


@router.post("/logout")
async def logout(request: Request, user: Current, s: Session):
    await strategy(s).destroy_token(request.cookies[transport().cookie_name], user)
    return await transport().get_logout_response()


async def ready(user: Current):
    if user.must_change:
        raise HTTPException(403)
    return user


Ready = Annotated[User, Depends(ready)]


class Change(BaseModel):
    old_password: str = Field(max_length=128)
    new_password: Password


@router.post("/password")
async def change(fields: Change, user: Current, s: Session):
    await s.refresh(user, with_for_update=True)
    if not user.is_active or fields.old_password == fields.new_password:
        raise HTTPException(403)
    valid, _ = await run_in_threadpool(
        passwords.verify_and_update, fields.old_password, user.hashed_password
    )
    if not valid:
        raise HTTPException(403)
    user.hashed_password = await run_in_threadpool(passwords.hash, fields.new_password)
    user.must_change = False
    await s.execute(delete(LoginToken).where(LoginToken.user_id == user.id))
    token = await strategy(s).write_token(user)
    return await transport().get_login_response(token)
