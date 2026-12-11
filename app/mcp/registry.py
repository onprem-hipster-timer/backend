"""
MCP 도구 목록 (일정·할 일·미팅·태그·공개 범위)

도구는 에이전트에 맞춘 정의(이름, 설명, 인자 설명, 결과 모양)와 그 도구가 부르는 REST 경로의 함수다.
HTTP 메서드와 경로는 앱에 붙은 그 함수의 경로에서 읽는다 (app/mcp/common/bind.py).
도메인별 도구는 app/mcp/<도메인>/tools.py에, 정의·실행·결과 모양은 app/mcp/common/에 있다.

GET 경로의 도구는 읽기 도구다. 읽기 세션을 받고(app/db/session.py) 도구 목록의 readOnlyHint가 true다.
그 밖의 도구는 쓰기 도구이고, /mcp가 도구를 실행하기 전에 읽기 scope와 도구의 scope(McpTool.scope, 없으면 쓰기 scope)를
확인한다 (app/mcp/server.py)

테스트: tests/mcp/
"""
from app.mcp.common.tool import McpTool
from app.mcp.meeting.tools import MEETING_TOOLS
from app.mcp.schedule.tools import SCHEDULE_TOOLS
from app.mcp.tag.tools import TAG_TOOLS
from app.mcp.todo.tools import TODO_TOOLS
from app.mcp.visibility.tools import VISIBILITY_TOOLS

# 도구 목록. tools/list는 이 순서로 낸다
TOOLS: dict[str, McpTool] = {entry.name: entry for entry in (
    *SCHEDULE_TOOLS, *TODO_TOOLS, *MEETING_TOOLS, *TAG_TOOLS, *VISIBILITY_TOOLS,
)}
