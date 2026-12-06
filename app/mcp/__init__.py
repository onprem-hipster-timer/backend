"""
MCP 서버 (/mcp)

- schema/dto.py: 도구 정의(McpTool)와 도구 인자 DTO
- tools.py: 도구 목록과 실행. 도구는 맞춘 REST 경로를 backend 안에서 부른다
- server.py: /mcp 경로와 보호 리소스 메타데이터. 기능 꺼짐·메서드·Origin·인증·scope를 본 뒤,
  MCP SDK의 앱이 MCP 프로토콜을 처리한다

문서: docs/guides/mcp.ko.md
"""
