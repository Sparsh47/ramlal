"""Appearance, layout and saved filters for the signed-in workspace."""

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy import update

from api.auth import Database, current_user
from lib.models import User

router = APIRouter(prefix="/api")
FilterText = Annotated[str, StringConstraints(pattern=r"^[^\x00]*$", max_length=500)]


class SettingsModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Filters(SettingsModel):
    query: FilterText = ""
    remote: bool = False
    minScore: float = Field(default=0, ge=0, le=10)
    status: FilterText = ""
    boards: list[FilterText] = Field(default_factory=list, max_length=100)
    visa: Literal["", "yes", "no", "unknown"] = ""
    pay: Literal["", "listed", "minimum"] = ""
    currency: Literal["USD", "INR", "GBP", "EUR", "CAD", "AUD"] = "USD"
    period: Literal["year", "month", "hour"] = "year"
    amount: str = Field(default="", pattern=r"^\d{0,10}$")
    employment: Literal["", "full", "part", "intern", "contract"] = ""
    fresh: bool = False
    recentMatches: bool = False
    days: int = Field(default=0, ge=0, le=36500)
    location: FilterText = ""
    from_date: str = Field(default="", alias="from")
    to: str = ""

    @model_validator(mode="before")
    @classmethod
    def upgrade(cls, data):
        if isinstance(data, dict) and "experience" in data:
            data = {k: v for k, v in data.items() if k != "experience"}
        return data

    @model_validator(mode="after")
    def validate_dates(self):
        if self.pay == "minimum" and (not self.amount or int(self.amount) <= 0):
            raise ValueError("Enter a minimum salary.")
        for day in (self.from_date, self.to):
            if day and date.fromisoformat(day).isoformat() != day:
                raise ValueError("Use YYYY-MM-DD")
        if self.from_date and self.to and self.from_date > self.to:
            raise ValueError("Start date must come before end date")
        return self


class Preset(SettingsModel):
    name: str = Field(
        min_length=1, max_length=100, pattern=r"^[^\x00]*[^\s\x00][^\x00]*$"
    )
    filters: Filters


class Settings(SettingsModel):
    theme: Literal["light", "dark", "slate", "indigo", "forest"] = "light"
    accent: str = Field(default="", pattern=r"^(#[a-fA-F0-9]{6})?$")
    density: Literal["comfortable", "compact", "spacious"] = "comfortable"
    salary: bool = True
    breakdown: bool = True
    metadata: bool = True
    dismissed: bool = False
    sort: Literal["match", "recent", "company"] = "match"
    presets: list[Preset] = Field(default_factory=list, max_length=100)


@router.put("/settings")
def replace_settings(
    values: Settings, user: Annotated[User, Depends(current_user)], db: Database
):
    settings = values.model_dump(by_alias=True)
    db.execute(update(User).where(User.id == user.id).values(settings=settings))
    db.commit()
    return settings
