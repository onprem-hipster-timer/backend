"""
MCP 도구 인자의 공통

- input_schema: 인자 모델에서 tools/list에 내는 inputSchema를 만든다
- openapi_schema: 앱의 OpenAPI 문서에 있는 REST 인자·본문의 스키마를 inputSchema의 속성으로 만든다
- closed, unknown_keys: 속성이 있는 객체 스키마에 모르는 키를 막고(additionalProperties: false), 인자에서 그 키를 찾는다
- ReadArgs, PageArgs: 조회·목록 도구가 받는 인자. 도구를 앱에 맞출 때 GET 경로의 도구에 붙인다. REST 요청에 넣지 않는다
- BodyInput: 본문 인자 중 MCP가 해석해 REST 본문의 필드를 채우는 부분
"""
from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict, Field, StrictBool

from app.core.base_model import CustomModel

# 목록 도구 한 번의 응답에 담는 최대 개수. 응답 크기를 클라이언트의 컨텍스트에 맞게 묶는다
PAGE_LIMIT_DEFAULT = 50
PAGE_LIMIT_MAX = 200


def _inline(node: Any, defs: dict, prefix: str, *, keywords: bool = True) -> Any:
    """$ref를 defs의 스키마로 풀어 넣고(그 스키마의 설명은 뺀다) title을 뺀다"""
    if isinstance(node, list):
        return [_inline(item, defs, prefix) for item in node]
    if not isinstance(node, dict):
        return node
    if keywords and "$ref" in node:
        target = {k: v for k, v in defs[node["$ref"].removeprefix(prefix)].items() if k != "description"}
        node = {**target, **{k: v for k, v in node.items() if k != "$ref"}}
    result = {}
    for key, value in node.items():
        if keywords and key == "title":
            continue
        # properties 아래의 키는 속성 이름이다 (이름이 title인 속성도 있다)
        result[key] = _inline(value, defs, prefix, keywords=not (keywords and key == "properties"))
    return result


def input_schema(model: type[BaseModel]) -> dict:
    """인자 모델의 JSON Schema. $ref를 풀어 넣고 모델 이름(title)과 DTO 설명을 뺀다

    2025-11-25까지의 클라이언트는 inputSchema의 type·properties·required만 읽는다. 속성의 설명(Field(description=...))은 남긴다
    """
    schema = model.model_json_schema()
    defs = schema.pop("$defs", {})
    schema.pop("description", None)
    return _inline(schema, defs, "#/$defs/")


def openapi_schema(schema: dict, openapi: dict) -> dict:
    """OpenAPI 문서에 있는 REST 인자·본문의 스키마. $ref를 components.schemas로 풀어 넣고 title과 맨 위의 설명을 뺀다

    맨 위의 설명은 REST의 것이라 도구 인자의 설명(tools.py)으로 바꾼다. 본문 DTO 속성의 설명은 남긴다
    """
    defs = openapi.get("components", {}).get("schemas", {})
    return _inline({k: v for k, v in schema.items() if k != "description"}, defs, "#/components/schemas/")


# 스키마 안의 스키마를 담는 키워드
_SUBSCHEMA_LISTS = ("anyOf", "oneOf", "allOf")


def closed(schema: dict) -> dict:
    """schema와 그 안에서 속성(properties)이 있는 모든 객체 스키마에 additionalProperties: false를 붙인다"""
    if "properties" in schema:
        schema["additionalProperties"] = False
        for item in schema["properties"].values():
            closed(item)
    if isinstance(schema.get("items"), dict):
        closed(schema["items"])
    for keyword in _SUBSCHEMA_LISTS:
        for item in schema.get(keyword, []):
            closed(item)
    return schema


def unknown_keys(value: Any, schema: dict, loc: tuple = ()) -> list[tuple]:
    """value에서 schema가 additionalProperties: false로 막은 키의 위치. 타입은 보지 않는다"""
    found = []
    if isinstance(value, dict) and "properties" in schema:
        for key, item in value.items():
            if key in schema["properties"]:
                found += unknown_keys(item, schema["properties"][key], (*loc, key))
            elif schema.get("additionalProperties") is False:
                found.append((*loc, key))
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        for index, item in enumerate(value):
            found += unknown_keys(item, schema["items"], (*loc, index))
    for keyword in _SUBSCHEMA_LISTS:
        for item in schema.get(keyword, []):
            found += unknown_keys(value, item, loc)
    return found


class ReadArgs(CustomModel):
    """읽기 도구가 받는 인자. full이면 결과를 줄이지 않고 REST 응답 그대로 낸다 (app/mcp/common/result.py)"""
    full: StrictBool = Field(
        False,
        description=(
            "Return every field as the REST API does, including created_at, updated_at and fields without a value. "
            "Use it only when the user asks for something the default result leaves out, for example when an item "
            "was created or last changed. Default false."
        ),
    )


class PageArgs(ReadArgs):
    limit: int = Field(PAGE_LIMIT_DEFAULT, ge=1, le=PAGE_LIMIT_MAX, description="Maximum number of items to return.")
    offset: int = Field(0, ge=0, description="Number of items to skip. Use next_offset from the previous result.")


class BodyInput(CustomModel):
    """본문 인자 중 MCP가 해석하는 부분 (McpTool.body_input)

    본문 전체로 검증한다. 모르는 필드(REST의 필드)는 무시하고, REST의 필드를 읽으려면 그 이름의 필드를 둔다.
    검증 context의 timezone은 도구의 timezone 인자다.
    MCP_FIELDS는 REST에 없는 필드라 REST 본문에서 뺀다. fill()은 REST 본문에 채울 필드(JSON 값)를 돌려주고,
    FILLS는 fill()이 채울 수 있는 필드라 inputSchema에서 필수가 아니다. 그 밖의 필드의 검증은 REST 경로가 한다
    """
    model_config = ConfigDict(extra="ignore")

    MCP_FIELDS: ClassVar[tuple[str, ...]] = ()
    FILLS: ClassVar[tuple[str, ...]] = ()

    def fill(self, timezone: str | None) -> dict[str, Any]:
        raise NotImplementedError


# 여러 도구가 함께 받는 인자의 설명
TIMEZONE_DESCRIPTION = "Timezone for the times in the result, e.g. UTC, +09:00, Asia/Seoul. UTC when omitted."
SCOPE_DESCRIPTION = "mine: the user's own items. shared: items other users shared with the user. all: both."
