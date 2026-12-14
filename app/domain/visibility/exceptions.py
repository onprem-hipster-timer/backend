"""
Visibility Domain Exceptions

접근권한 관련 도메인 예외
"""
from app.core.error_handlers import DomainException


class VisibilityNotFoundError(DomainException):
    """접근권한 설정을 찾을 수 없음"""
    status_code = 404
    detail = "Visibility setting not found"


class InvalidVisibilityLevelError(DomainException):
    """잘못된 접근권한 레벨"""
    status_code = 400
    detail = "Invalid visibility level"


class CannotShareWithNonFriendError(DomainException):
    """친구가 아닌 사용자와 공유 불가"""
    status_code = 400
    detail = "Cannot share with non-friend users in SELECTED_FRIENDS mode"


class VisibilityListNotForLevelError(DomainException):
    """변경 후 레벨이 쓰지 않는 허용 목록을 바꾸려 함"""
    status_code = 422
    detail = "This allow list is not used by the visibility level"
