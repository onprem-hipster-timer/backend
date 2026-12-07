"""
MCP 일정 도구의 본문 DTO. 본문 인자 중 MCP가 해석하는 부분이다 (app/mcp/common/dto.py BodyInput)
"""
from datetime import date
from typing import Any

from pydantic import Field, ValidationInfo, field_validator, model_validator

from app.core.base_model import CustomModel
from app.domain.dateutil.service import parse_timezone
from app.mcp.common.dto import BodyInput
from app.mcp.schedule.service import all_day_range

_ALL_DAY_DESCRIPTION = (
    "Make an all-day schedule: the server sets start_time to 00:00 of start_date and end_time to 23:59 of end_date "
    "in the timezone argument, which is then required. Do not give start_time or end_time with it."
)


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


class AllDayInput(BodyInput):
    """일정 본문의 all_day. 주면 start_time·end_time을 채운다 (all_day_range)"""
    MCP_FIELDS = ("all_day",)
    FILLS = ("start_time", "end_time")

    all_day: AllDay | None = Field(None, description=_ALL_DAY_DESCRIPTION)

    @model_validator(mode="before")
    @classmethod
    def reject_times_with_all_day(cls, data: Any) -> Any:
        """all_day가 채우는 시각을 함께 주면 거절한다"""
        if isinstance(data, dict) and data.get("all_day") is not None and ("start_time" in data or "end_time" in data):
            raise ValueError("give either all_day or start_time and end_time")
        return data

    @model_validator(mode="after")
    def require_timezone(self, info: ValidationInfo):
        """all_day의 날짜는 도구의 timezone 인자로 시각이 된다"""
        if self.all_day is not None and not (info.context or {}).get("timezone"):
            raise ValueError("timezone is required with all_day")
        return self

    def fill(self, timezone: str | None) -> dict[str, Any]:
        """:raises InvalidTimezoneError: timezone이 틀렸다 (REST와 같은 400)"""
        if self.all_day is None:
            return {}
        times = all_day_range(self.all_day.start_date, self.all_day.end_date, parse_timezone(timezone))
        return times.model_dump(mode="json", exclude_unset=True)
