"""
MCP 할 일 도구의 결과를 줄이는 규칙 (McpTool.shape)

- 할 일에 딸린 일정(schedules)은 id, start_time, end_time만 둔다. 제목과 설명은 할 일의 것과 같다

테스트: tests/mcp/test_results.py
"""
_SCHEDULE_KEYS = ("id", "start_time", "end_time")


def slim_todo(todo: dict) -> dict:
    """할 일 하나 (조회·목록의 항목·만들기·바꾸기)"""
    schedules = [{key: schedule[key] for key in _SCHEDULE_KEYS} for schedule in todo.get("schedules", [])]
    return {**todo, "schedules": schedules}
