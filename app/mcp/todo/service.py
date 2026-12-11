"""
MCP 할 일 도구의 계산 (결과 모양, McpTool.result)

- 할 일에 딸린 일정(schedules)은 id, start_time, end_time만 둔다. 제목과 설명은 할 일의 것과 같다
- 목록(list_todos)의 항목에는 created_at을 두지 않는다
- 그 밖에는 compact (app/mcp/common/service.py)

테스트: tests/mcp/test_results.py
"""
from typing import Any

from app.mcp.common.dto import PageArgs
from app.mcp.common.page import page
from app.mcp.common.service import compact

_SCHEDULE_KEYS = ("id", "start_time", "end_time")


def _slim(todo: dict) -> dict:
    schedules = [{key: schedule[key] for key in _SCHEDULE_KEYS} for schedule in todo.get("schedules", [])]
    return {**todo, "schedules": schedules}


def todo_result(data: dict, _: Any) -> dict:
    """할 일 하나 (조회·만들기·바꾸기)"""
    return compact(_slim(data))


def todo_page(items: list, args: PageArgs) -> dict:
    """할 일 목록"""
    return page([{k: v for k, v in _slim(todo).items() if k != "created_at"} for todo in items], args)
