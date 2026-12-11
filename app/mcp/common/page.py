"""
목록 도구의 나눠 주기. REST의 목록을 limit·offset으로 나눈다 (BoundTool.output이 쓴다)
"""
from app.mcp.common.dto import PageArgs


def page(items: list, args: PageArgs) -> dict:
    """REST의 목록을 limit·offset으로 나눈다. next_offset은 마지막 부분이면 null이다"""
    end = args.offset + args.limit
    return {
        "items": items[args.offset:end],
        "total": len(items),
        "next_offset": end if end < len(items) else None,
    }
