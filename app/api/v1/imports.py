"""Authenticated endpoints for pasted travel guides and booking messages."""

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.api.dependencies import get_current_user
from app.models.user import User
from app.services.imports import parse_booking_confirmation, parse_travel_guide

router = APIRouter(tags=["旅行资料导入"])


class GuideImportRequest(BaseModel):
    text: str = Field(min_length=1, max_length=12000)
    destination: str | None = Field(default=None, max_length=80)


class BookingImportRequest(BaseModel):
    text: str = Field(min_length=1, max_length=8000)


@router.post("/import/guide")
async def import_guide(data: GuideImportRequest, _user: User = Depends(get_current_user)):
    return await parse_travel_guide(data.text, data.destination)


@router.post("/import/booking")
async def import_booking(data: BookingImportRequest, _user: User = Depends(get_current_user)):
    return await parse_booking_confirmation(data.text)
