"""
MCP 일정 도구의 인자 DTO. REST 요청에 넣지 않는 인자(local)다
"""
from datetime import date

from pydantic import Field, field_validator

from app.core.base_model import CustomModel


class AllDay(CustomModel):
    """종일 일정의 날짜"""
    start_date: date = Field(description="First day (YYYY-MM-DD).")
    end_date: date | None = Field(None, description="Last day (YYYY-MM-DD). The start date when omitted.")

    @field_validator("end_date")
    @classmethod
    def validate_date_range(cls, v, info):
        start_date = info.data.get("start_date")
        if v is not None and start_date and v < start_date:
            raise ValueError("end_date must be >= start_date")
        return v

    @property
    def last_date(self) -> date:
        return self.end_date or self.start_date


class AllDayArgs(CustomModel):
    all_day: AllDay | None = Field(
        None,
        description=(
            "Make an all-day schedule: the server sets start_time to 00:00 of start_date and end_time to 23:59 of "
            "end_date in the timezone argument, which is then required. Do not give start_time or end_time with it."
        ),
    )
