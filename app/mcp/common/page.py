"""
목록 도구의 결과 모양. REST의 목록을 limit·offset으로 나눠 준다. 항목은 compact로 줄이고, 겉의 키는 그대로 둔다
"""
from app.mcp.common.dto import PageArgs
from app.mcp.common.service import compact


def page(items: list, args: PageArgs) -> dict:
    """REST의 목록을 limit·offset으로 나눈다. next_offset은 마지막 부분이면 null이다"""
    end = args.offset + args.limit
    return {
        "items": compact(items[args.offset:end]),
        "total": len(items),
        "next_offset": end if end < len(items) else None,
    }
