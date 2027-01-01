"""
다른 서버가 부르는 내부 엔드포인트의 토큰 확인

Authorization: Bearer <JWT>를 회원 토큰과 같은 발급자·서명 키로 검증한다 (app/core/auth/client.py).
토큰이 없거나 서명·발급자·만료가 맞지 않으면 401, aud나 sub가 맞지 않으면 403.

테스트: tests/domain/guest/test_kratos_hook_token.py, tests/domain/notification/test_dispatch_endpoint.py
"""
from collections.abc import Collection

from fastapi import HTTPException, status

from app.core.auth.audience import ANY_AUDIENCE
from app.core.auth.client import oidc_client, token_audiences


async def verify_service_token(authorization: str | None, audience: str, subjects: Collection[str]) -> None:
    """서명·발급자·만료는 verify_token이 보고(401), aud에 audience가 있는지와 sub가 subjects에 있는지는 여기서 본다(403)"""
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    claims = await oidc_client.verify_token(token, ANY_AUDIENCE)
    if audience not in token_audiences(claims) or claims.get("sub") not in subjects:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN)
