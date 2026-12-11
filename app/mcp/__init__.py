"""
MCP 서버 (/mcp)

- common/: 모든 도메인이 쓰는 도구의 정의(tool.py), 앱에 맞추기(bind.py), 실행(call.py), 결과 모양(result.py), 인자 공통(dto.py)
- schedule/, todo/: 도메인별 도구(tools.py). 도구는 맞춘 REST 경로를 backend 안에서 부르고, 인자의 스키마는 그 경로의 것이다
- registry.py: 도구 목록(TOOLS)
- server.py: /mcp 경로와 보호 리소스 메타데이터. 기능 꺼짐·메서드·Origin·인증·scope를 본 뒤,
  MCP SDK의 앱이 MCP 프로토콜을 처리한다

도메인을 더하려면 tools.py를 담은 폴더를 만들고, 그 도구 튜플을 registry.py의 TOOLS에 넣는다.

문서: docs/guides/mcp.ko.md
"""
