"""
MCP 도구의 정의 (McpTool)

도구는 에이전트에 보이는 이름·설명·인자 설명과, 그 도구가 부르는 REST 경로의 함수다. 도메인의 tools.py가 적는다.
앱에 맞추기는 bind.py, 실행은 call.py, 결과 모양은 result.py가 한다
"""
from collections.abc import Callable
from typing import Any, Literal

from pydantic import ConfigDict

from app.core.base_model import CustomModel
from app.mcp.common.dto import BodyInput


class McpTool(CustomModel):
    """도구 하나

    route는 부르는 REST 경로의 함수(app/api/v1)다. HTTP 메서드와 경로는 앱에 붙은 그 함수의 경로에서 읽는다 (bind.py).
    arguments는 도구가 받는 REST 인자의 이름과 설명(None이면 설명 없음)이고, 이름은 그 경로의 경로·쿼리 인자와
    body 인자를 빠짐없이 담는다. 인자의 타입·기본값·필수 여부와 본문 스키마는 앱의 OpenAPI 문서에서 가져온다.
    path의 {이름} 자리에는 같은 이름의 인자가, body 인자는 요청 본문에, 그 밖의 인자는 쿼리에 들어간다.
    shape는 도구 결과(목록이면 항목 하나)를 줄이는 도메인의 규칙이다 (result.py가 쓴다).
    extend는 도구 결과(목록이면 항목 하나)에 더하는 도메인의 규칙이다. full이어도 쓴다 (result.py가 쓴다).
    body_input은 본문 인자 중 MCP가 해석해 REST 본문의 필드를 채우는 DTO다 (BodyInput).
    scope는 쓰기 scope 대신 요구하는 scope의 설정 이름이다 (MCP_WRITE_SCOPE나 MCP_VISIBILITY_SCOPE). 값은 부를 때 설정에서 읽는다 (bind.py).
    open_world는 다른 사람에게 보이는 내용을 바꿀 수 있는 도구에서 True다 (openWorldHint).
    path_enums는 enum인 경로 자리 인자가 받는 값을 그 enum 값의 일부로 줄인다 (bind.py). REST 경로는 그대로다
    """
    model_config = ConfigDict(frozen=True)

    name: str
    title: str
    description: str
    arguments: dict[str, str | None]
    route: Callable[..., Any]
    body: str | None = None
    shape: Callable[[dict], dict] | None = None
    extend: Callable[[dict], dict] | None = None
    body_input: type[BodyInput] | None = None
    destructive: bool = False
    idempotent: bool = False
    open_world: bool = False
    scope: Literal["MCP_WRITE_SCOPE", "MCP_VISIBILITY_SCOPE"] | None = None
    path_enums: dict[str, tuple[str, ...]] = {}
