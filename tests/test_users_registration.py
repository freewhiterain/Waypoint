import pytest
from fastapi import HTTPException, Request
from sqlalchemy.exc import IntegrityError

from app.api.v1 import users
from app.schemas.user import UserRegister


@pytest.mark.asyncio
async def test_register_rolls_back_and_returns_bad_request_on_integrity_error(monkeypatch):
    class Result:
        def scalar_one_or_none(self):
            return None

    class Session:
        rolled_back = False

        async def execute(self, statement):
            return Result()

        def add(self, user):
            self.user = user

        async def commit(self):
            raise IntegrityError("INSERT", {}, Exception("duplicate key"))

        async def rollback(self):
            self.rolled_back = True

    monkeypatch.setattr(users, "hash_password", lambda password: "hashed")
    db = Session()
    request = UserRegister(username="traveler", email="traveler@example.com", password="secret")

    with pytest.raises(HTTPException) as exc_info:
        await users.register(request, Request({"type": "http"}), db=db)

    assert exc_info.value.status_code == 400
    assert exc_info.value.detail == "用户名或邮箱已被使用"
    assert db.rolled_back is True
