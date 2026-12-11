"""
MCP 도구 결과를 줄이는 공통 규칙 (BoundTool.output이 쓴다)

REST 응답에서 에이전트에 필요 없는 키를 뺀다. REST 응답은 바뀌지 않는다

- compact: 안쪽 객체까지 값이 null인 키, 늘 빼는 키(DROPPED), is_shared가 false인 객체(사용자 자신의 것)의
  owner_id·is_shared를 뺀다

테스트: tests/mcp/test_results.py
"""
from typing import Any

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
