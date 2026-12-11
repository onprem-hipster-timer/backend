"""
MCP 도구의 결과 모양 (output, tool_result, tool_error)

REST 응답을 도구의 결과로 바꾼다. 결과를 나누고 줄이는 일은 여기 한 곳에서 한다. REST 응답은 바뀌지 않는다

- 목록 도구(PageArgs를 받는 도구)는 REST의 목록을 limit·offset으로 나눈다. 겉(items, total, next_offset)은 늘 같다
- 결과(목록이면 항목마다)에 도구의 extend(도메인의 규칙)로 더한 뒤, 도구의 shape(도메인의 규칙)와 compact로 줄인다
- compact는 안쪽 객체까지 값이 null인 키, 늘 빼는 키(DROPPED), is_shared가 false인 객체(사용자 자신의 것)의
  owner_id·is_shared를 뺀다
- 읽기 도구의 full이 true면 줄이지 않는다. 목록은 나누고, extend로 더하기만 한다
- 오류는 status_code와 detail이고, 계정 상태 오류에는 사용자에게 전할 hint가 붙는다 (hint.py)

테스트: tests/mcp/test_results.py, tests/mcp/test_account_hints.py, tests/mcp/test_meeting.py
"""
import json
from typing import Any

from mcp_types import CallToolResult, TextContent

from app.mcp.common.bind import BoundTool
from app.mcp.common.dto import PageArgs, ReadArgs
from app.mcp.common.hint import account_hint

# 도구 결과에서 늘 빼는 키 (읽기 도구의 full: true면 남는다)
DROPPED = ("created_at", "updated_at")


def compact(value: Any) -> Any:
    """null인 키, DROPPED의 키, 자기 것(is_shared false)의 owner_id·is_shared를 뺀 값"""
    if isinstance(value, list):
        return [compact(item) for item in value]
    if not isinstance(value, dict):
        return value
    own = value.get("is_shared") is False
    return {
        key: compact(item) for key, item in value.items()
        if item is not None and key not in DROPPED and not (own and key in ("owner_id", "is_shared"))
    }


def page(items: list, args: PageArgs) -> dict:
    """REST의 목록을 limit·offset으로 나눈다. next_offset은 마지막 부분이면 null이다"""
    end = args.offset + args.limit
    return {
        "items": items[args.offset:end],
        "total": len(items),
        "next_offset": end if end < len(items) else None,
    }


def output(entry: BoundTool, data: Any, args: ReadArgs | None) -> Any:
    """REST 응답 data로 만든 entry의 결과. args는 entry의 local 인자다 (쓰기 도구는 None)"""
    def shaped(value: Any) -> Any:
        if entry.tool.extend:
            value = entry.tool.extend(value)
        if args is not None and args.full:
            return value
        return compact(entry.tool.shape(value) if entry.tool.shape else value)

    if isinstance(args, PageArgs):
        result = page(data, args)
        return {**result, "items": [shaped(item) for item in result["items"]]}
    return shaped(data)


def tool_result(data: Any) -> CallToolResult:
    """도구의 결과"""
    return CallToolResult(
        content=[TextContent(text=json.dumps(data, ensure_ascii=False))],
        structured_content=data,
    )


def tool_error(status_code: int, detail: Any) -> CallToolResult:
    """도구의 오류 (isError)"""
    data = {"status_code": status_code, "detail": detail}
    hint = account_hint(status_code, detail)
    if hint:
        data["hint"] = hint
    return CallToolResult(content=[TextContent(text=json.dumps(data, ensure_ascii=False))], is_error=True)
