"""
MCP 도구를 앱에 맞추기 (bind, BoundTool)

도구의 REST 경로 함수가 앱에 붙은 HTTP 메서드와 경로를 찾고, 앱의 OpenAPI 문서로 tools/list에 내는 도구 정의를 만든다.
앱마다 한 번 한다 (app/mcp/server.py)

- 인자의 타입·기본값·필수 여부와 본문 스키마는 앱의 경로로 만든 OpenAPI 문서의 그 경로에서 가져온다.
  tools.py에 적은 인자 이름이 그 경로의 인자와 다르면 실패한다
- 경로 자리의 인자는 UUID이거나 문자열 enum이어야 한다. 그 밖의 경로 자리가 있는 REST 경로는 도구로 내지 않는다.
  enum 자리의 값 목록은 BoundTool.path_enums에 두고 inputSchema의 enum도 그 값이다 (call.py가 확인한다).
  McpTool.path_enums에 적은 인자는 그 값만 받는다. 적은 값이 비었거나 그 enum에 없으면 실패한다
- inputSchema는 모르는 인자를 받지 않는다(맨 위와 본문 인자 안의 속성이 있는 객체에 additionalProperties: false)
- 읽기 도구(GET 경로)는 full을, 그중 목록을 답하는 경로의 도구는 limit·offset도 받는다 (ReadArgs, PageArgs).
  REST 요청에 넣지 않는 인자이고, REST 경로의 인자와 이름이 겹치면 실패한다
- body_input(BodyInput)의 MCP 전용 필드를 본문 스키마에 더하고, 채워 주는 필드는 필수에서 뺀다

테스트: tests/mcp/test_server.py
"""
import string
from collections.abc import Sequence

from fastapi.routing import APIRoute, iter_route_contexts
from mcp_types import Tool, ToolAnnotations
from pydantic import ConfigDict
from starlette.routing import BaseRoute

import app.core.config as app_config
from app.core.base_model import CustomModel
from app.mcp.common.dto import PageArgs, ReadArgs, closed, input_schema, openapi_schema
from app.mcp.common.tool import McpTool


class BoundTool(CustomModel):
    """앱에 맞춘 도구 (bind). 앱의 경로에서 읽은 REST 메서드·경로, REST 요청에 넣지 않는 인자의 모델(local),
    tools/list에 내는 도구 정의다. path_enums는 enum인 경로 자리의 인자와 그 값이고, 그 밖의 경로 자리는 UUID다"""
    model_config = ConfigDict(frozen=True)

    tool: McpTool
    method: str
    path: str
    local: type[ReadArgs] | None
    definition: Tool
    path_enums: dict[str, tuple[str, ...]] = {}

    @property
    def writes(self) -> bool:
        """GET이 아닌 경로의 도구는 쓰기 도구다"""
        return self.method != "GET"

    @property
    def scope(self) -> str | None:
        """읽기 scope에 더해 요구하는 scope. 도구가 정한 설정(McpTool.scope)의 값, 없으면 쓰기 도구는 쓰기 scope, 읽기 도구는 None.
        부를 때의 설정을 읽는다"""
        settings = app_config.settings
        if self.tool.scope:
            return getattr(settings, self.tool.scope)
        return settings.MCP_WRITE_SCOPE if self.writes else None

    @property
    def path_arguments(self) -> list[str]:
        """path의 {이름} 자리에 들어가는 인자"""
        return [field for _, field, _, _ in string.Formatter().parse(self.path) if field]


def bind(tool: McpTool, routes: Sequence[BaseRoute], openapi: dict) -> BoundTool:
    """routes(앱의 경로)에서 tool의 route가 붙은 메서드·경로를 찾고 openapi(앱의 OpenAPI 문서)로 도구 정의를 만든다

    route가 한 번, 메서드 하나로 붙어 있지 않거나, 경로 자리가 UUID도 문자열 enum도 아니거나, arguments가 그 경로의
    인자와 다르면 ValueError
    """
    mounted = [
        (method, context.path_format) for context in iter_route_contexts(routes)
        if isinstance(context.original_route, APIRoute) and context.original_route.endpoint is tool.route
        for method in context.methods
    ]
    if len(mounted) != 1:
        raise ValueError(f"{tool.name}: {tool.route.__qualname__} must be mounted once with one method: {mounted}")
    method, path = mounted[0]
    operation = openapi["paths"].get(path, {}).get(method.lower())
    if operation is None:
        raise ValueError(f"{tool.name}: {method} {path} is not in the OpenAPI document")
    path_enums = _path_enums(tool, openapi, operation, method, path)
    local = _local_args(method, operation)
    writes = method != "GET"
    definition = Tool(
        name=tool.name,
        title=tool.title,
        description=tool.description,
        input_schema=_input_schema(tool, openapi, operation, method, path, local, path_enums),
        annotations=ToolAnnotations(
            title=tool.title,
            read_only_hint=not writes,
            destructive_hint=writes and tool.destructive,
            idempotent_hint=tool.idempotent if writes else None,
            open_world_hint=tool.open_world,
        ),
    )
    return BoundTool(
        tool=tool, method=method, path=path, local=local, definition=definition, path_enums=path_enums,
    )


def _path_enums(tool: McpTool, openapi: dict, operation: dict, method: str, path: str) -> dict[str, tuple[str, ...]]:
    """openapi의 method·path 경로(operation)에서 enum인 경로 자리의 인자와 그 값. 경로 자리가 UUID도 문자열 enum도
    아니면 ValueError"""
    enums, invalid = {}, []
    for parameter in operation.get("parameters", []):
        if parameter["in"] != "path":
            continue
        schema = openapi_schema(parameter["schema"], openapi)
        values = schema.get("enum")
        if (schema.get("type"), schema.get("format")) == ("string", "uuid"):
            continue
        if schema.get("type") == "string" and values and all(isinstance(value, str) for value in values):
            enums[parameter["name"]] = tuple(values)
        else:
            invalid.append(parameter["name"])
    if invalid:
        raise ValueError(f"{tool.name}: path parameters {invalid} of {method} {path} are not UUIDs or string enums")
    for name, allowed in tool.path_enums.items():
        if not allowed or not set(allowed) <= set(enums.get(name, ())):
            raise ValueError(f"{tool.name}: path_enums {name} {allowed} are not values of the enum of {method} {path}")
        enums[name] = tuple(value for value in enums[name] if value in allowed)
    return enums


def _local_args(method: str, operation: dict) -> type[ReadArgs] | None:
    """REST 요청에 넣지 않는 인자의 모델. GET 경로의 도구(읽기 도구)는 full을, 그중 목록을 답하는 경로의 도구는
    limit·offset도 받는다. 쓰기 도구는 없다"""
    if method != "GET":
        return None
    response = operation.get("responses", {}).get("200", {}).get("content", {}).get("application/json", {})
    return PageArgs if response.get("schema", {}).get("type") == "array" else ReadArgs


def _input_schema(
        tool: McpTool, openapi: dict, operation: dict, method: str, path: str, local_args: type[ReadArgs] | None,
        path_enums: dict[str, tuple[str, ...]],
) -> dict:
    """openapi의 method·path 경로(operation)와 local_args로 만든 inputSchema. enum인 경로 자리의 값은 path_enums다.
    tool의 arguments가 그 경로의 인자와 다르면 ValueError"""
    parameters = {p["name"]: p for p in operation.get("parameters", []) if p["in"] in ("path", "query")}
    request_body = operation.get("requestBody")
    expected = {*parameters, *([tool.body] if tool.body else [])}
    local = local_args.model_fields if local_args else {}
    if (request_body is None) != (tool.body is None) or set(tool.arguments) != expected or set(local) & expected:
        raise ValueError(
            f"{tool.name}: arguments {sorted(tool.arguments)} (body {tool.body!r}, local {sorted(local)}) "
            f"do not match {method} {path}: parameters {sorted(parameters)}, "
            f"request body {request_body is not None}"
        )

    schema = closed(input_schema(local_args)) if local_args else {"type": "object", "properties": {}}
    required = schema.pop("required", [])
    for name, description in tool.arguments.items():
        if name == tool.body:
            source, is_required = request_body["content"]["application/json"], request_body.get("required", False)
        else:
            source, is_required = parameters[name], parameters[name].get("required", False)
        schema["properties"][name] = openapi_schema(source["schema"], openapi)
        if name in path_enums:
            schema["properties"][name]["enum"] = list(path_enums[name])
        if name == tool.body:
            closed(schema["properties"][name])
            body_schema = schema["properties"][name]
            if tool.body_input:
                added = input_schema(tool.body_input)["properties"]
                body_schema["properties"].update(
                    {field: closed(added[field]) for field in tool.body_input.MCP_FIELDS}
                )
            fills = tool.body_input.FILLS if tool.body_input else ()
            body_required = [field for field in body_schema.get("required", []) if field not in fills]
            if body_required:
                body_schema["required"] = body_required
            else:
                body_schema.pop("required", None)
        if description is not None:
            schema["properties"][name]["description"] = description
        if is_required:
            required.append(name)
    if required:
        schema["required"] = required
    schema["additionalProperties"] = False
    return schema
