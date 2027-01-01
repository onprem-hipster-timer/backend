"""
푸시 경로의 의존성

- require_push_enabled: 푸시가 꺼져 있으면 404
- get_push_sender: 요청 동안 쓰는 PushSender
"""
from collections.abc import Generator

from fastapi import Depends

import app.core.config as app_config
from app.domain.push.exceptions import PushDisabledError
from app.webpush.sender import PushSender, create_push_sender


def require_push_enabled() -> None:
    if not app_config.settings.push_enabled:
        raise PushDisabledError()


def get_push_sender(_: None = Depends(require_push_enabled)) -> Generator[PushSender, None, None]:
    sender = create_push_sender()
    try:
        yield sender
    finally:
        sender.close()
