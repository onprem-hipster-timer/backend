"""
MCP 도구의 공통 계산 (결과 모양, McpTool.result)

REST 응답에서 에이전트에 필요 없는 키를 뺀다. REST 응답은 바뀌지 않는다

- 값이 null인 키는 뺀다 (안쪽 객체까지)
- is_shared가 false인 객체(사용자 자신의 것)는 owner_id와 is_shared를 뺀다

테스트: tests/mcp/test_results.py
"""
from typing import Any


def compact(value: Any) -> Any:
    """null인 키와, 자기 것(is_shared false)의 owner_id·is_shared를 뺀 값"""
    if isinstance(value, list):
        return [compact(item) for item in value]
    if not isinstance(value, dict):
        return value
    own = value.get("is_shared") is False
    return {
        key: compact(item) for key, item in value.items()
        if item is not None and not (own and key in ("owner_id", "is_shared"))
    }
