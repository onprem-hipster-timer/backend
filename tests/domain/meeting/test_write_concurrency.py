"""PostgreSQL에서 같은 미팅·참여자를 쓰는 요청이 겹칠 때

가능 시간 저장(replace_time_slots)과 회원 참여자 빼기(remove_participant)는 참여자 행을, 미팅 삭제(delete_meeting)는
미팅 행을 잠그고 다시 확인한 뒤 쓴다.

- 같은 참여자의 저장 둘이 겹치면 나중 저장이 앞의 저장을 기다렸다가 통째로 바꾼다. 두 답이 섞이지 않는다
- 참여자 빼기가 진행 중이면 저장은 기다렸다가 MeetingParticipantNotFoundError이고 가능 시간은 남지 않는다
- 같은 참여자를 두 번 빼면 나중 것은 기다렸다가 MeetingParticipantNotFoundError다
- 같은 미팅을 두 번 지우면 나중 것은 기다렸다가 MeetingNotFoundError다
- 이미 지워진 행을 지우려 하지 않는다 (SQLAlchemy의 SAWarning을 오류로 본다)

SQLite는 행을 잠그지 않으므로 TEST_DATABASE_URL이 PostgreSQL일 때만 돈다. 한쪽 트랜잭션을 커밋 전에 멈춰 두고
다른 쪽을 시작한다. 게스트의 저장과 가져오기가 겹칠 때는 tests/domain/guest/test_meeting_guest_import_concurrency.py
"""
import os
import threading
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import date, time as dtime

import pytest
from sqlalchemy import create_engine, text
from sqlmodel import Session, select

from app.domain.meeting.exceptions import MeetingNotFoundError, MeetingParticipantNotFoundError
from app.domain.meeting.schema.dto import MeetingCreate, ParticipantCreate, TimeSlotCreate
from app.domain.meeting.service import MeetingService
from app.domain.visibility.enums import ResourceType, VisibilityLevel
from app.domain.visibility.service import VisibilityService
from app.models.meeting import Meeting, MeetingParticipant, MeetingTimeSlot
from app.models.visibility import ResourceVisibility

_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "")
_IS_POSTGRESQL = _DATABASE_URL.startswith("postgresql")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not _IS_POSTGRESQL, reason="requires PostgreSQL via TEST_DATABASE_URL for row locks"),
    pytest.mark.filterwarnings("error::sqlalchemy.exc.SAWarning"),
]

# 멈춘 트랜잭션 뒤에서 다른 쪽이 끝나지 않는지 지켜보는 시간과, 어떤 기다림이든 넘지 않는 시간
HOLD_SECONDS = 1
BOUND_SECONDS = 30

STORED = [TimeSlotCreate(start_time="2024-02-05T09:00:00Z", end_time="2024-02-05T10:00:00Z")]
FIRST = [
    TimeSlotCreate(start_time="2024-02-06T09:00:00Z", end_time="2024-02-06T10:00:00Z"),
    TimeSlotCreate(start_time="2024-02-07T09:00:00Z", end_time="2024-02-07T10:00:00Z"),
]
SECOND = [TimeSlotCreate(start_time="2024-02-08T09:00:00Z", end_time="2024-02-08T11:00:00Z", kind="unavailable")]


@pytest.fixture
def released():
    """멈춘 트랜잭션을 놓는 신호. 테스트가 중간에 실패해도 끝에서 놓는다"""
    event = threading.Event()
    yield event
    event.set()


@pytest.fixture
def participant(test_engine, test_user):
    """test_user의 미팅과 그 미팅의 자기 참여자(가능 시간 STORED). (meeting_id, participant_id)"""
    with Session(test_engine) as session:
        service = MeetingService(session, test_user)
        meeting = service.create_meeting(MeetingCreate(
            title="가능 시간 저장",
            start_date=date(2024, 2, 5),
            end_date=date(2024, 2, 9),
            timezone="UTC",
            mode="hourly",
            start_time=dtime(9),
            end_time=dtime(18),
        ))
        joined, _ = service.create_participant(meeting.id, ParticipantCreate(display_name="회원"))
        service.set_time_slots(meeting.id, joined.id, STORED)
        session.commit()
        return meeting.id, joined.id


def _commit(engine, user, action, held: threading.Event | None = None, released: threading.Event | None = None):
    """action(MeetingService)을 자기 세션으로 하고 커밋한다. held가 있으면 커밋 전에 알리고 released까지 멈춘다"""
    with Session(engine) as session:
        action(MeetingService(session, user))
        session.flush()
        if held is not None:
            held.set()
            released.wait(BOUND_SECONDS)
        session.commit()


def _lock_waiters() -> int:
    """이 DB에서 행 잠금을 기다리는 연결 수"""
    probe = create_engine(_DATABASE_URL)
    try:
        with probe.connect() as conn:
            return conn.execute(text(
                "SELECT count(*) FROM pg_stat_activity "
                "WHERE datname = current_database() AND wait_event_type = 'Lock'"
            )).scalar()
    finally:
        probe.dispose()


def _answer(slots) -> list[tuple]:
    """(시작, 끝, 종류) 목록. 저장된 슬롯과 TimeSlotCreate 모두 UTC naive다"""
    return sorted((s.start_time, s.end_time, s.kind) for s in slots)


def _slots(engine, participant_id) -> list[tuple]:
    with Session(engine) as session:
        return _answer(session.exec(
            select(MeetingTimeSlot).where(MeetingTimeSlot.participant_id == participant_id)
        ).all())


def _run_behind(engine, user, held_action, waiting_action, released):
    """held_action을 커밋 전에 멈춰 두고 waiting_action이 그 뒤에서 기다리는지 본 뒤 놓는다. 두 Future를 돌려준다"""
    held = threading.Event()
    pool = ThreadPoolExecutor(max_workers=2)
    try:
        first = pool.submit(_commit, engine, user, held_action, held, released)
        assert held.wait(BOUND_SECONDS)
        second = pool.submit(_commit, engine, user, waiting_action)
        done, _ = wait([second], timeout=HOLD_SECONDS)
        assert not done
        assert _lock_waiters() == 1
    finally:
        released.set()
        pool.shutdown(wait=True)
    return first, second


def test_second_save_waits_and_replaces_the_first(test_engine, test_user, participant, released):
    meeting_id, participant_id = participant

    first, second = _run_behind(
        test_engine, test_user,
        lambda service: service.set_time_slots(meeting_id, participant_id, FIRST),
        lambda service: service.set_time_slots(meeting_id, participant_id, SECOND),
        released,
    )

    first.result()
    second.result()
    assert _slots(test_engine, participant_id) == _answer(SECOND)


def test_save_waiting_behind_removal_of_its_participant_is_not_found(test_engine, test_user, participant, released):
    meeting_id, participant_id = participant

    first, second = _run_behind(
        test_engine, test_user,
        lambda service: service.remove_participant(meeting_id, participant_id),
        lambda service: service.set_time_slots(meeting_id, participant_id, SECOND),
        released,
    )

    first.result()
    with pytest.raises(MeetingParticipantNotFoundError):
        second.result()
    with Session(test_engine) as session:
        assert session.get(MeetingParticipant, participant_id) is None
    assert _slots(test_engine, participant_id) == []


def test_second_removal_waits_and_is_not_found(test_engine, test_user, participant, released):
    meeting_id, participant_id = participant

    first, second = _run_behind(
        test_engine, test_user,
        lambda service: service.remove_participant(meeting_id, participant_id),
        lambda service: service.remove_participant(meeting_id, participant_id),
        released,
    )

    first.result()
    with pytest.raises(MeetingParticipantNotFoundError):
        second.result()
    with Session(test_engine) as session:
        assert session.get(MeetingParticipant, participant_id) is None
    assert _slots(test_engine, participant_id) == []


def test_second_meeting_delete_waits_and_is_not_found(test_engine, test_user, participant, released):
    meeting_id, participant_id = participant
    with Session(test_engine) as session:
        VisibilityService(session, test_user).set_visibility(ResourceType.MEETING, meeting_id, VisibilityLevel.PUBLIC)
        session.commit()

    first, second = _run_behind(
        test_engine, test_user,
        lambda service: service.delete_meeting(meeting_id),
        lambda service: service.delete_meeting(meeting_id),
        released,
    )

    first.result()
    with pytest.raises(MeetingNotFoundError):
        second.result()
    with Session(test_engine) as session:
        assert session.get(Meeting, meeting_id) is None
        assert session.get(MeetingParticipant, participant_id) is None
        assert session.exec(select(ResourceVisibility).where(ResourceVisibility.resource_id == meeting_id)).all() == []
