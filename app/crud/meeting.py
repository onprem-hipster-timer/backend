"""
Meeting CRUD 함수

일정 조율 데이터 접근 레이어
"""
from typing import Optional
from uuid import UUID

from sqlalchemy import func
from sqlmodel import Session, select, or_

from app.crud.user_profile import dormant_subs
from app.domain.meeting.schema.dto import MeetingCreate, MeetingUpdate, ParticipantCreate, TimeSlotCreate
from app.models.meeting import Meeting, MeetingParticipant, MeetingTimeSlot


# ============================================================
# Meeting CRUD
# ============================================================

def create_meeting(
        session: Session,
        data: MeetingCreate,
        owner_id: str,
) -> Meeting:
    """일정 조율 생성"""
    meeting_data = data.model_dump(exclude={'visibility'})
    meeting_data['owner_id'] = owner_id
    meeting = Meeting.model_validate(meeting_data)
    session.add(meeting)
    session.flush()
    session.refresh(meeting)
    return meeting


def get_meeting(
        session: Session,
        meeting_id: UUID,
        owner_id: str,
        for_update: bool = False,
        key_share: bool = False,
) -> Optional[Meeting]:
    """ID로 일정 조율 조회 (owner_id 검증 포함)

    for_update=True면 트랜잭션 끝까지 행을 잠근다(FOR UPDATE, 지우지 않고 바꿀 때는 key_share=True로 FOR NO KEY UPDATE,
    SQLite에서는 무시). 다른 트랜잭션이 잡고 있으면 기다리고, 그동안 지워졌으면 None
    """
    statement = (
        select(Meeting)
        .where(Meeting.id == meeting_id)
        .where(Meeting.owner_id == owner_id)
    )
    if for_update:
        statement = statement.with_for_update(key_share=key_share).execution_options(populate_existing=True)
    return session.exec(statement).first()


def lock_meeting_for_share(
        session: Session,
        meeting_id: UUID,
) -> bool:
    """미팅 행을 트랜잭션 끝까지 잠그고(FOR KEY SHARE, SQLite에서는 무시) 아직 있으면 True.
    미팅 삭제가 잡고 있으면 기다리고, 그동안 지워졌으면 False. 미팅을 바꾸는 요청은 기다리지 않는다"""
    statement = select(Meeting.id).where(Meeting.id == meeting_id).with_for_update(read=True, key_share=True)
    return session.exec(statement).first() is not None


def get_meeting_by_id(
        session: Session,
        meeting_id: UUID,
) -> Optional[Meeting]:
    """ID로 일정 조율 조회 (소유자 검증 없음 - 접근 제어는 Service에서 처리)"""
    return session.get(Meeting, meeting_id)


def get_meetings(
        session: Session,
        owner_id: str,
) -> list[Meeting]:
    """소유자의 모든 일정 조율 조회"""
    statement = select(Meeting).where(Meeting.owner_id == owner_id)
    results = session.exec(statement)
    return results.all()


def update_meeting(
        session: Session,
        meeting: Meeting,
        data: MeetingUpdate,
) -> Meeting:
    """일정 조율 업데이트"""
    update_data = data.model_dump()
    meeting.apply_update(update_data)
    session.flush()
    session.refresh(meeting)
    return meeting


def delete_meeting(session: Session, meeting: Meeting) -> None:
    """일정 조율 삭제"""
    session.delete(meeting)
    session.flush()


# ============================================================
# MeetingParticipant CRUD
# ============================================================

def create_participant(
        session: Session,
        meeting_id: UUID,
        user_id: Optional[str],
        data: ParticipantCreate,
        guest_id: Optional[UUID] = None,
) -> MeetingParticipant:
    """참여자 생성 (회원은 user_id, 게스트는 guest_id)"""
    participant = MeetingParticipant.model_validate(
        data, update={"meeting_id": meeting_id, "user_id": user_id, "guest_id": guest_id}
    )
    session.add(participant)
    session.flush()
    session.refresh(participant)
    return participant


def get_participant(
        session: Session,
        meeting_id: UUID,
        participant_id: UUID,
) -> Optional[MeetingParticipant]:
    """참여자 조회"""
    statement = (
        select(MeetingParticipant)
        .where(MeetingParticipant.id == participant_id)
        .where(MeetingParticipant.meeting_id == meeting_id)
    )
    return session.exec(statement).first()


def _not_dormant_participant():
    """휴면 계정이 아닌 참여자 (로그인하지 않은 참여자 포함)"""
    return or_(
        MeetingParticipant.user_id.is_(None),
        MeetingParticipant.user_id.not_in(dormant_subs()),
    )


def get_participants(
        session: Session,
        meeting_id: UUID,
) -> list[MeetingParticipant]:
    """일정 조율의 모든 참여자 조회 (휴면 계정 제외)"""
    statement = (
        select(MeetingParticipant)
        .where(MeetingParticipant.meeting_id == meeting_id)
        .where(_not_dormant_participant())
        .order_by(MeetingParticipant.created_at)
    )
    results = session.exec(statement)
    return results.all()


def count_participants(
        session: Session,
        meeting_id: UUID,
) -> int:
    """일정 조율의 참여자 수 (휴면 계정 제외, get_participants와 같은 참여자)"""
    statement = (
        select(func.count())
        .select_from(MeetingParticipant)
        .where(MeetingParticipant.meeting_id == meeting_id)
        .where(_not_dormant_participant())
    )
    return session.exec(statement).one()


def _locked(statement, lock: bool):
    """lock=True면 읽은 행을 트랜잭션 끝까지 잠근다(FOR UPDATE NOWAIT, SQLite에서는 무시).
    다른 트랜잭션이 잡고 있으면 기다리지 않고 OperationalError(lock_not_available)"""
    return statement.with_for_update(nowait=True) if lock else statement


def get_participant_by_user_id(
        session: Session,
        meeting_id: UUID,
        user_id: str,
        lock: bool = False,
) -> Optional[MeetingParticipant]:
    """사용자 ID로 참여자 조회 (lock: _locked)"""
    statement = (
        select(MeetingParticipant)
        .where(MeetingParticipant.meeting_id == meeting_id)
        .where(MeetingParticipant.user_id == user_id)
    )
    return session.exec(_locked(statement, lock)).first()


def get_participant_by_guest_id(
        session: Session,
        guest_id: UUID,
        lock: bool = False,
) -> Optional[MeetingParticipant]:
    """게스트의 참여자 조회 (게스트마다 하나, lock: _locked)"""
    statement = select(MeetingParticipant).where(MeetingParticipant.guest_id == guest_id)
    return session.exec(_locked(statement, lock)).first()


def lock_participant(
        session: Session,
        participant_id: UUID,
        key_share: bool = True,
) -> bool:
    """참여자 행을 트랜잭션 끝까지 잠그고(FOR NO KEY UPDATE, 지울 때는 key_share=False로 FOR UPDATE,
    SQLite에서는 무시) 아직 있으면 True. 다른 트랜잭션이 잡고 있으면 기다리고, 그동안 지워졌으면 False"""
    statement = (
        select(MeetingParticipant.id)
        .where(MeetingParticipant.id == participant_id)
        .with_for_update(key_share=key_share)
    )
    return session.exec(statement).first() is not None


def delete_participant(session: Session, participant: MeetingParticipant) -> None:
    """참여자 삭제 (가능 시간은 DB의 ON DELETE CASCADE가 지운다)"""
    session.delete(participant)
    session.flush()


# ============================================================
# MeetingTimeSlot CRUD
# ============================================================

def create_time_slot(
        session: Session,
        participant_id: UUID,
        data: TimeSlotCreate,
) -> MeetingTimeSlot:
    """시간 슬롯 생성"""
    time_slot = MeetingTimeSlot.model_validate(data, update={"participant_id": participant_id})
    session.add(time_slot)
    session.flush()
    session.refresh(time_slot)
    return time_slot


def get_participant_time_slots(
        session: Session,
        participant_id: UUID,
        lock: bool = False,
) -> list[MeetingTimeSlot]:
    """참여자의 모든 시간 슬롯 조회 (lock: _locked)"""
    statement = (
        select(MeetingTimeSlot)
        .where(MeetingTimeSlot.participant_id == participant_id)
        .order_by(MeetingTimeSlot.start_time)
    )
    results = session.exec(_locked(statement, lock))
    return results.all()


def get_time_slots_by_meeting(
        session: Session,
        meeting_id: UUID,
) -> list[MeetingTimeSlot]:
    """미팅의 모든 참여자 시간 슬롯을 JOIN 한 번으로 조회 (휴면 계정 제외)"""
    statement = (
        select(MeetingTimeSlot)
        .join(MeetingParticipant, MeetingTimeSlot.participant_id == MeetingParticipant.id)
        .where(MeetingParticipant.meeting_id == meeting_id)
        .where(_not_dormant_participant())
        .order_by(MeetingTimeSlot.start_time)
    )
    results = session.exec(statement)
    return results.all()


def delete_participant_time_slots(
        session: Session,
        participant_id: UUID,
) -> int:
    """참여자의 모든 시간 슬롯 삭제"""
    statement = select(MeetingTimeSlot).where(
        MeetingTimeSlot.participant_id == participant_id
    )
    time_slots = list(session.exec(statement).all())
    count = len(time_slots)
    for slot in time_slots:
        session.delete(slot)
    session.flush()
    return count
