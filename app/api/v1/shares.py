"""Read-only public snapshots for travel plans."""

import secrets
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user
from app.models.base import get_db
from app.models.governance import TripShare
from app.models.user import User
from app.schemas.planning import TravelPlanDraft


router = APIRouter(prefix="/shares", tags=["行程分享"])


class ShareCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="ignore")

    title: str = Field(min_length=1, max_length=200)
    plan: dict[str, Any]
    conversation_id: str | None = Field(default=None, max_length=64)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_share(
    data: ShareCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Validate and snapshot the public fields of a complete plan."""
    try:
        plan = TravelPlanDraft.model_validate(data.plan).model_dump(mode="json")
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="行程数据无效") from exc

    share = TripShare(
        token=secrets.token_urlsafe(24),
        user_id=user.id,
        conversation_id=data.conversation_id,
        title=data.title,
        content=plan,
        created_at=datetime.now(timezone.utc),
    )
    db.add(share)
    await db.commit()
    await db.refresh(share)
    return {
        "token": share.token,
        "share_url": f"/ui/?share={share.token}",
        "created_at": share.created_at,
    }


@router.get("/{token}")
async def get_share(token: str, db: AsyncSession = Depends(get_db)):
    """Read a shared snapshot without requiring an account."""
    result = await db.execute(select(TripShare).where(TripShare.token == token))
    share = result.scalar_one_or_none()
    if share is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="分享链接不存在")
    return {
        "token": share.token,
        "title": share.title,
        "plan": share.content,
        "created_at": share.created_at,
    }


@router.delete("/{token}")
async def delete_share(
    token: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Delete a share owned by the authenticated user."""
    result = await db.execute(
        select(TripShare).where(TripShare.token == token, TripShare.user_id == user.id)
    )
    share = result.scalar_one_or_none()
    if share is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="分享链接不存在")
    await db.delete(share)
    await db.commit()
    return {"message": "分享链接已删除"}
