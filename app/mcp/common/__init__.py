"""
MCP 도구의 공통 (모든 도메인이 쓴다)

- tool.py: 도구의 정의 (McpTool). 도메인의 tools.py가 적는다
- bind.py: 도구를 앱에 맞추기 (bind, BoundTool). 앱의 경로와 OpenAPI 문서로 도구 정의를 만든다
- call.py: 도구의 실행 (call_tool). 인자로 REST 요청을 만들어 앱에 넘긴다
- result.py: 도구의 결과 모양 (목록 나누기, 줄이기, full, 오류)
- hint.py: 계정 상태 도구 오류의 hint
- dto.py: inputSchema 만들기(인자 모델, 앱의 OpenAPI 문서)와 여러 도구가 함께 받는 인자
"""
