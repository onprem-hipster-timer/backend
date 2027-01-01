"""
Push Domain Exceptions
"""
from app.core.error_handlers import DomainException


class PushDisabledError(DomainException):
    """VAPID 설정이 없어 푸시가 꺼져 있음"""
    status_code = 404
    detail = "Push notifications are not enabled"


class PushSubscriptionNotFoundError(DomainException):
    """그 endpoint의 내 구독이 없음"""
    status_code = 404
    detail = "Push subscription not found"
