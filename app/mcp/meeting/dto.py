"""
MCP 미팅 도구의 본문 DTO. 본문 인자 중 MCP가 해석하는 부분이다 (app/mcp/common/dto.py BodyInput)
"""
from datetime import date
from typing import Any

from pydantic import model_validator

from app.mcp.common.dto import BodyInput
from app.mcp.meeting.service import FILLED_FIELDS, mode_defaults
from app.models.meeting import MeetingMode


class MeetingModeInput(BodyInput):
    """본문의 mode가 daily·weekly면 그 방식의 기본값을 채운다 (mode_defaults). 필드는 REST 본문의 것을 읽기만 한다"""
    FILLS = ("start_time", "end_time", "end_date")

    mode: MeetingMode | None = None
    start_date: date | None = None

    @model_validator(mode="before")
    @classmethod
    def reject_filled_fields(cls, data: Any) -> Any:
        """방식이 채우는 필드를 함께 주면 거절한다"""
        if not isinstance(data, dict):
            return data
        try:
            mode = MeetingMode(data.get("mode"))
        except ValueError:
            return data  # mode가 없거나 틀리면 필드 검증이 판정한다
        given = [field for field in FILLED_FIELDS.get(mode, ()) if field in data]
        if given:
            raise ValueError(f"{', '.join(given)} must not be given with mode {data['mode']}: they are set by the mode")
        return data

    @model_validator(mode="after")
    def require_start_date_for_weekly(self):
        """weekly의 종료일은 start_date로 정한다"""
        if self.mode == MeetingMode.WEEKLY and self.start_date is None:
            raise ValueError("start_date is required with mode weekly")
        return self

    def fill(self, timezone: str | None) -> dict[str, Any]:
        if self.mode is None:
            return {}
        return mode_defaults(self.mode, self.start_date).model_dump(mode="json", exclude_unset=True)
