"""
Friend Service

친구 관계 비즈니스 로직
"""
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from app.core.auth import CurrentUser
from app.core.error_handlers import DomainException
from app.crud import friendship as crud
from app.crud import user_profile as profile_crud
from app.crud import visibility as visibility_crud
from app.domain.friend.events import FriendRequestSent, FriendshipAccepted
from app.domain.friend.exceptions import (
    FriendshipNotFoundError,
    FriendRequestAlreadyExistsError,
    AlreadyFriendsError,
    CannotFriendSelfError,
    FriendRequestNotPendingError,
    NotFriendRequestRecipientError,
    UserBlockedError,
    NotFriendsError,
)
from app.domain.friend.model import Friendship, FriendshipStatus
from app.domain.friend.schema.dto import FriendRead, PendingRequestRead
from app.shared.events import EventOrigin
from app.shared.uow import collect_event, flush_and_dispatch_events


class FriendService:
    """
    Friend Service - 친구 관계 비즈니스 로직

    기존 코드베이스 패턴을 따릅니다:
    - __init__(session, current_user) 패턴
    - CRUD 함수 직접 사용
    - 도메인 예외 발생
    """

    def __init__(self, session: Session, current_user: CurrentUser):
        self.session = session
        self.current_user = current_user
        self.owner_id = current_user.sub

    def send_friend_request(self, addressee_id: str) -> Friendship:
        """
        친구 요청 보내기

        비즈니스 로직:
        - 자기 자신에게 요청 불가
        - 이미 친구인 경우 불가
        - 이미 요청이 존재하는 경우 불가
        - 차단 관계인 경우 불가
        - 요청받은 사람에게 알림 (FriendRequestSent → app/domain/notification/event_handlers.py)

        :param addressee_id: 친구 요청 대상 사용자 ID
        :return: 생성된 친구 관계
        """
        # 자기 자신에게 요청 불가
        if self.owner_id == addressee_id:
            raise CannotFriendSelfError()

        # 기존 관계 확인
        existing = crud.get_friendship_between(self.session, self.owner_id, addressee_id)

        if existing:
            if existing.status == FriendshipStatus.ACCEPTED:
                raise AlreadyFriendsError()
            elif existing.status == FriendshipStatus.BLOCKED:
                raise UserBlockedError()
            elif existing.status == FriendshipStatus.PENDING:
                raise FriendRequestAlreadyExistsError()

        # 친구 요청 생성
        # IntegrityError는 race condition에서 발생할 수 있음 (양방향 유니크 제약)
        try:
            friendship = crud.create_friendship(
                self.session,
                requester_id=self.owner_id,
                addressee_id=addressee_id,
                status=FriendshipStatus.PENDING,
            )
        except IntegrityError:
            # 양방향 유니크 제약 위반 → 이미 요청이 존재
            self.session.rollback()
            raise FriendRequestAlreadyExistsError()

        collect_event(self.session, FriendRequestSent(
            owner_id=self.owner_id, origin=EventOrigin.FRIEND, friendship_id=friendship.id,
        ))
        flush_and_dispatch_events(self.session)
        return friendship

    def try_send_friend_request(self, addressee_id: str) -> Friendship | None:
        """
        best-effort 친구 요청 (이메일 경로용)

        계정 열거 방지를 위해 자기자신/중복/이미친구/차단 등 **모든 도메인 예외를
        흡수하고 None을 반환**한다. 존재 여부·거절 사유를 호출자에게 노출하지 않는다.
        (schedule.try_get_schedule_read 관례와 동일.)

        :param addressee_id: 친구 요청 대상 사용자 ID
        :return: 생성된 친구 관계, 또는 거절/실패 시 None
        """
        try:
            return self.send_friend_request(addressee_id)
        except DomainException:
            return None

    def accept_friend_request(self, friendship_id: UUID) -> Friendship:
        """
        친구 요청 수락

        비즈니스 로직:
        - 요청 수신자만 수락 가능
        - PENDING 상태인 요청만 수락 가능
        - 요청을 보낸 사람에게 알림 (FriendshipAccepted → app/domain/notification/event_handlers.py)

        :param friendship_id: 친구 관계 ID
        :return: 업데이트된 친구 관계
        """
        friendship = crud.get_friendship(self.session, friendship_id)
        # 휴면 계정이 보낸 요청은 목록에서처럼 없는 것으로 본다
        if not friendship or profile_crud.is_dormant(self.session, friendship.requester_id):
            raise FriendshipNotFoundError()

        # 수신자만 수락 가능
        if friendship.addressee_id != self.owner_id:
            raise NotFriendRequestRecipientError()

        # PENDING 상태만 수락 가능
        if friendship.status != FriendshipStatus.PENDING:
            raise FriendRequestNotPendingError()

        # 상태 업데이트
        friendship = crud.update_friendship_status(
            self.session,
            friendship,
            FriendshipStatus.ACCEPTED,
        )

        collect_event(self.session, FriendshipAccepted(
            owner_id=self.owner_id, origin=EventOrigin.FRIEND, friendship_id=friendship.id,
        ))
        flush_and_dispatch_events(self.session)
        return friendship

    def reject_friend_request(self, friendship_id: UUID) -> None:
        """
        친구 요청 거절 (삭제)

        비즈니스 로직:
        - 요청 수신자만 거절 가능
        - PENDING 상태인 요청만 거절 가능

        :param friendship_id: 친구 관계 ID
        """
        friendship = crud.get_friendship(self.session, friendship_id)
        if not friendship:
            raise FriendshipNotFoundError()

        # 수신자만 거절 가능
        if friendship.addressee_id != self.owner_id:
            raise NotFriendRequestRecipientError()

        # PENDING 상태만 거절 가능
        if friendship.status != FriendshipStatus.PENDING:
            raise FriendRequestNotPendingError()

        # 친구 요청 삭제
        crud.delete_friendship(self.session, friendship)

    def cancel_friend_request(self, friendship_id: UUID) -> None:
        """
        보낸 친구 요청 취소

        비즈니스 로직:
        - 요청 발신자만 취소 가능
        - PENDING 상태인 요청만 취소 가능

        :param friendship_id: 친구 관계 ID
        """
        friendship = crud.get_friendship(self.session, friendship_id)
        if not friendship:
            raise FriendshipNotFoundError()

        # 발신자만 취소 가능
        if friendship.requester_id != self.owner_id:
            raise NotFriendRequestRecipientError()

        # PENDING 상태만 취소 가능
        if friendship.status != FriendshipStatus.PENDING:
            raise FriendRequestNotPendingError()

        # 친구 요청 삭제
        crud.delete_friendship(self.session, friendship)

    def remove_friend(self, friendship_id: UUID) -> None:
        """
        친구 삭제 (양방향)
        
        비즈니스 로직:
        - 양방향 삭제 가능 (요청자/수신자 모두)
        - 친구 삭제 시 양쪽의 AllowList에서 상대방 제거
          (orphaned 데이터 방지 및 데이터 정합성 유지)

        :param friendship_id: 친구 관계 ID
        :raises FriendshipNotFoundError: 친구 관계를 찾을 수 없는 경우
        :raises NotFriendsError: 해당 친구 관계에 속하지 않는 경우
        """
        friendship = crud.get_friendship(self.session, friendship_id)
        if not friendship:
            raise FriendshipNotFoundError()

        # 양쪽 모두 삭제 가능
        if friendship.requester_id != self.owner_id and friendship.addressee_id != self.owner_id:
            raise NotFriendsError()

        # 상대방 ID 결정
        other_user_id = (
            friendship.addressee_id
            if friendship.requester_id == self.owner_id
            else friendship.requester_id
        )

        # AllowList에서 상대방 제거 (양방향)
        self._cleanup_allow_lists(other_user_id)

        # 친구 관계 삭제
        crud.delete_friendship(self.session, friendship)

    def block_user(self, target_user_id: str) -> Friendship:
        """
        사용자 차단

        비즈니스 로직:
        - 자기 자신 차단 불가
        - 기존 친구 관계가 있으면 차단으로 변경
        - 없으면 새로운 차단 관계 생성
        - 차단 시 양쪽의 AllowList에서 상대방 제거

        :param target_user_id: 차단할 사용자 ID
        :return: 차단 관계
        """
        if self.owner_id == target_user_id:
            raise CannotFriendSelfError()

        existing = crud.get_friendship_between(self.session, self.owner_id, target_user_id)

        if existing:
            if existing.status == FriendshipStatus.BLOCKED and existing.blocked_by == self.owner_id:
                # 이미 차단한 상태
                return existing

            # 기존 친구 관계가 있었다면 AllowList 정리
            if existing.status == FriendshipStatus.ACCEPTED:
                self._cleanup_allow_lists(target_user_id)

            # 상태를 차단으로 변경
            return crud.update_friendship_status(
                self.session,
                existing,
                FriendshipStatus.BLOCKED,
                blocked_by=self.owner_id,
            )
        else:
            # 새로운 차단 관계 생성
            friendship = crud.create_friendship(
                self.session,
                requester_id=self.owner_id,
                addressee_id=target_user_id,
                status=FriendshipStatus.BLOCKED,
            )
            friendship.blocked_by = self.owner_id
            self.session.flush()
            self.session.refresh(friendship)
            return friendship

    def _cleanup_allow_lists(self, other_user_id: str) -> None:
        """
        양쪽의 AllowList에서 상대방 제거 (내부 헬퍼 메서드)
        
        친구 삭제/차단 시 호출되어 orphaned 데이터를 정리합니다.
        
        :param other_user_id: 상대방 사용자 ID
        """
        # 내 리소스의 AllowList에서 상대방 제거
        visibility_crud.remove_user_from_all_allow_lists(
            self.session,
            owner_id=self.owner_id,
            user_id=other_user_id,
        )
        # 상대방 리소스의 AllowList에서 나 제거
        visibility_crud.remove_user_from_all_allow_lists(
            self.session,
            owner_id=other_user_id,
            user_id=self.owner_id,
        )

    def unblock_user(self, target_user_id: str) -> None:
        """
        사용자 차단 해제

        :param target_user_id: 차단 해제할 사용자 ID
        """
        existing = crud.get_friendship_between(self.session, self.owner_id, target_user_id)

        if not existing:
            raise FriendshipNotFoundError()

        if existing.status != FriendshipStatus.BLOCKED:
            raise FriendshipNotFoundError()

        if existing.blocked_by != self.owner_id:
            # 상대방이 차단한 경우 해제 불가
            raise UserBlockedError()

        # 차단 관계 삭제
        crud.delete_friendship(self.session, existing)

    def get_friends(self) -> list[FriendRead]:
        """
        친구 목록 조회 (휴면 계정 제외)

        :return: 친구 목록
        """
        friendships = self._without_dormant(crud.get_friends(self.session, self.owner_id))

        # 상대방 표시정보 배치 조회 (N+1 방지)
        friend_ids = [
            f.addressee_id if f.requester_id == self.owner_id else f.requester_id
            for f in friendships
        ]
        profiles = profile_crud.get_profiles_by_subs(self.session, friend_ids)

        friends = []
        for f in friendships:
            # 상대방 ID 결정
            friend_id = f.addressee_id if f.requester_id == self.owner_id else f.requester_id
            profile = profiles.get(friend_id)
            friends.append(FriendRead(
                user_id=friend_id,
                friendship_id=f.id,
                display_name=profile.display_name if profile else None,
                avatar_url=profile.avatar_url if profile else None,
                since=f.updated_at,  # 수락 시점
            ))

        return friends

    def get_friend_ids(self) -> list[str]:
        """
        친구 ID 목록만 조회 (휴면 계정 제외)

        :return: 친구 ID 목록
        """
        friend_ids = crud.get_friend_ids(self.session, self.owner_id)
        dormant = profile_crud.get_dormant_subs(self.session, friend_ids)
        return [friend_id for friend_id in friend_ids if friend_id not in dormant]

    def get_pending_requests_received(self) -> list[PendingRequestRead]:
        """
        받은 친구 요청 목록 조회 (휴면 계정이 보낸 요청 제외)

        :return: 대기 중인 친구 요청 목록
        """
        friendships = self._without_dormant(crud.get_pending_requests_received(self.session, self.owner_id))
        return self._to_pending_reads(friendships)

    def get_pending_requests_sent(self) -> list[PendingRequestRead]:
        """
        보낸 친구 요청 목록 조회 (휴면 계정에 보낸 요청 제외)

        :return: 대기 중인 친구 요청 목록
        """
        friendships = self._without_dormant(crud.get_pending_requests_sent(self.session, self.owner_id))
        return self._to_pending_reads(friendships)

    def _without_dormant(self, friendships: list[Friendship]) -> list[Friendship]:
        """상대가 휴면 계정인 관계를 뺀다"""
        def other(f: Friendship) -> str:
            return f.addressee_id if f.requester_id == self.owner_id else f.requester_id

        dormant = profile_crud.get_dormant_subs(self.session, [other(f) for f in friendships])
        return [f for f in friendships if other(f) not in dormant]

    def _to_pending_reads(self, friendships: list[Friendship]) -> list[PendingRequestRead]:
        """Friendship 목록을 PendingRequestRead로 변환 (요청자 표시정보 배치 조회)"""
        requester_ids = [f.requester_id for f in friendships]
        profiles = profile_crud.get_profiles_by_subs(self.session, requester_ids)
        reads = []
        for f in friendships:
            profile = profiles.get(f.requester_id)
            reads.append(PendingRequestRead(
                id=f.id,
                requester_id=f.requester_id,
                addressee_id=f.addressee_id,
                requester_display_name=profile.display_name if profile else None,
                requester_avatar_url=profile.avatar_url if profile else None,
                created_at=f.created_at,
            ))
        return reads

    def is_friend(self, other_user_id: str) -> bool:
        """
        특정 사용자와 친구인지 확인

        :param other_user_id: 확인할 사용자 ID
        :return: 친구 여부
        """
        return crud.is_friend(self.session, self.owner_id, other_user_id)

    def is_blocked_by(self, other_user_id: str) -> bool:
        """
        특정 사용자에게 차단당했는지 확인

        :param other_user_id: 확인할 사용자 ID
        :return: 차단 여부
        """
        return crud.is_blocked(self.session, other_user_id, self.owner_id)

    def has_blocked(self, other_user_id: str) -> bool:
        """
        특정 사용자를 차단했는지 확인

        :param other_user_id: 확인할 사용자 ID
        :return: 차단 여부
        """
        return crud.is_blocked(self.session, self.owner_id, other_user_id)
