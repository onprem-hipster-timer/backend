"""
MCP 도구의 공통 (모든 도메인이 쓴다)

- tool.py: 도구 정의(McpTool)와 실행(call_tool). 인자로 REST 요청을 만들어 앱에 넘기고, 응답을 도구의 결과로 바꾼다
  (BoundTool.output: 목록 나누기, 줄이기, full)
- page.py: 목록 도구의 나눠 주기 (limit·offset)
- service.py: 도구 결과를 줄이는 공통 규칙 (null인 키, created_at, 자기 것의 owner_id·is_shared)
- dto.py: inputSchema 만들기(인자 모델, 앱의 OpenAPI 문서)와 여러 도구가 함께 받는 인자
"""
