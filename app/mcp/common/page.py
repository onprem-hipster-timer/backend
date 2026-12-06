"""
목록 도구의 결과 모양. REST의 목록을 limit·offset으로 나눠 준다
"""
from app.mcp.common.dto import PageArgs


def page(items: list, args: PageArgs) -> dict:
    """REST의 목록을 limit·offset으로 나눈다"""
    end = args.offset + args.limit
    return {
        "items": items[args.offset:end],
        "total": len(items),
        "next_offset": end if end < len(items) else None,
    }


# REST 요청에 넣지 않는 목록 도구의 인자 (McpTool.local)
PAGE_ARGUMENTS = frozenset(PageArgs.model_fields)
