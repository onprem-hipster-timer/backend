"""
게스트 서비스

- 접근 정책(check_access): 모든 게스트 확인이 이 함수를 쓴다.
  OPEN이면 허용, CLOSED면 거부하고 게스트를 남긴다, EXPIRED·MISSING이면 거부하고 게스트를 폐기한다
- 폐기(discard_guest, discard_resource_guests): 게스트 행·약관 동의 삭제와 GuestDiscarded 이벤트를 한 트랜잭션으로 커밋한 뒤
  Kratos identity를 지운다. identity 삭제가 실패해도 행이 없으므로 접근은 닫힌다
  (로그인 훅은 행이 없는 게스트 identity를 거부한다). 실패는 로그로 남긴다
- 정리(discard_stale_guests): 게스트가 있는 리소스마다 호스트 상태를 읽어 EXPIRED·MISSING이면 discard_resource_guests로
  폐기한다. 하루 한 번 실행(POST /internal/accounts/purge, app/api/internal.py)이 부른다.
  GUEST_ENABLED와 상관없이 폐기한다. 한 리소스의 실패는 로그로 남기고 다음 리소스로 넘어간다
- 가져오기(import_guest): 게스트 행을 잠근 한 트랜잭션에서 리소스가 게스트의 것을 넘겨받고(merge 콜백) 게스트 행·약관 동의를
  지운 뒤 커밋하고, Kratos identity를 지운다. CLOSED 리소스의 게스트도 가져온다. 잠금을 기다리지 못하면 되돌리고 409
- 이름 찾기(lookup)와 생성(create). 게스트 이름(정규형)은 guest.name에 두고, 리소스 안에서 겹치지 않는 것은
  UNIQUE (resource_type, resource_id, name)이 보장한다. 로그인 식별자(handle)는 "<게스트 행 id>@guest.invalid"
- 약관 동의는 회원과 같은 consent 테이블에 게스트의 identity id로 둔다 (app/domain/consent). 생성은 동의를 기록하지 않고,
  게스트는 로그인한 뒤 동의 상태를 읽고(read_consent) 동의한다(record_consent). 동의는 게스트 행을 잠그고(FOR NO KEY UPDATE)
  행이 있을 때만 기록한다. 폐기의 게스트 행 삭제는 이 잠금이 풀린 뒤 동의를 함께 지우므로 폐기된 게스트의 동의는 남지 않는다
- Kratos 로그인 훅·설정 훅 판정(login_allowed, settings_change_allowed). 회원 로그인은 판정하지 않는다.
  이름 변경은 설정 훅이 guest.name을 바꾼다. 훅이 허용한 뒤 Kratos가 이름 저장에 실패하면 다음 이름 변경까지
  guest.name(찾기·중복 기준)과 Kratos trait name(토큰의 name)이 다르다

DB는 요청 세션이 아니라 자기 세션으로 쓰고 바로 커밋한다. 거부 응답과 함께 폐기가 rollback되지 않게 한다.
DB 작업은 동기 함수로 두고 스레드풀에서 부른다(run_in_threadpool). 풀이 비어 연결을 기다려도 이벤트 루프는 막히지 않는다.
Kratos 호출 동안 트랜잭션을 열어 두지 않는다.

테스트: tests/domain/guest/
"""
import logging
from contextlib import contextmanager
from typing import Callable, Iterator, TypeVar
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlmodel import Session
from starlette.concurrency import run_in_threadpool

import app.core.config as app_config
from app.core import kratos_admin
from app.crud import guest as crud
from app.db.session import _session_manager
from app.domain.consent import service as consent_service
from app.domain.consent.schema.dto import ConsentCreate
from app.domain.guest.events import GuestDiscarded, GuestRenamed
from app.domain.guest.exceptions import (
    GuestAccessDeniedError,
    GuestEntryRefusedError,
    GuestImportConflictError,
    GuestLimitReachedError,
    GuestNameTakenError,
    GuestNotFoundError,
    GuestServiceUnavailableError,
)
from app.domain.guest.host import GuestHostStatus, host_status
from app.domain.guest.model import Guest
from app.domain.guest.schema.dto import (
    GuestConsentRead,
    GuestCreate,
    GuestLookup,
    GuestLookupRead,
    GuestRead,
    normalize_guest_name,
)
from app.models.visibility import ResourceType
from app.shared.events import EventOrigin
from app.shared.uow import clear_events, collect_event, flush_and_dispatch_events

logger = logging.getLogger(__name__)

T = TypeVar("T")

# 게스트 로그인 식별자(handle) "<게스트 행 id>@<이 도메인>"의 도메인. 예약된 TLD라 메일이 가지 않는다.
# handle은 Kratos require_verified_address를 통과하도록 인증된 주소로 만들고, 게스트에게 보여 주지 않는다
GUEST_HANDLE_DOMAIN = "guest.invalid"

# 한 리소스의 게스트 수 상한. 생성 전에 세므로 동시에 만들면 동시 요청 수만큼 넘을 수 있다
MAX_GUESTS_PER_RESOURCE = 100


def guest_handle(guest_id: UUID) -> str:
    return f"{guest_id}@{GUEST_HANDLE_DOMAIN}"


@contextmanager
def _transaction() -> Iterator[Session]:
    """자기 세션. 블록이 끝나면 커밋하고, 예외면 rollback하고 이벤트 큐를 비운다"""
    with _session_manager.get_session() as session:
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            clear_events(session)
            raise


def _read_status(resource_type: ResourceType, resource_id: UUID) -> GuestHostStatus:
    with _session_manager.get_session() as session:
        return host_status(session, resource_type, resource_id)


def _read_guest(identity_id: str) -> Guest | None:
    with _session_manager.get_session() as session:
        return crud.get_guest_by_identity(session, identity_id)


def _read_named_guest(resource_type: ResourceType, resource_id: UUID, name: str) -> Guest | None:
    with _session_manager.get_session() as session:
        return crud.get_guest_by_name(session, resource_type, resource_id, name)


def _count_guests(resource_type: ResourceType, resource_id: UUID) -> int:
    with _session_manager.get_session() as session:
        return crud.count_resource_guests(session, resource_type, resource_id)


def is_guest_schema(schema_id: str | None) -> bool:
    return schema_id is not None and schema_id == app_config.settings.KRATOS_GUEST_SCHEMA_ID


def _delete_with_event(session: Session, guest: Guest) -> None:
    event = GuestDiscarded(
        owner_id=guest.identity_id,
        origin=EventOrigin.GUEST,
        guest_id=guest.id,
        resource_type=guest.resource_type,
        resource_id=guest.resource_id,
    )
    crud.delete_guest(session, guest)
    collect_event(session, event)
    # 이벤트 하나씩 처리한다 (한 drain 루프의 이벤트 수 상한 MAX_DISPATCH_DEPTH)
    flush_and_dispatch_events(session)


async def _delete_identity(identity_id: str) -> None:
    if not await kratos_admin.delete_identity(identity_id):
        logger.warning("게스트 Kratos identity 삭제 실패 (게스트 행은 지웠다): identity_id=%s", identity_id)


# ============ 접근 정책과 폐기 ============

async def _checked_status(guest: Guest) -> GuestHostStatus:
    """게스트 리소스의 호스트 상태. EXPIRED·MISSING이면 게스트를 폐기한다"""
    status = await run_in_threadpool(_read_status, guest.resource_type, guest.resource_id)
    if status in (GuestHostStatus.EXPIRED, GuestHostStatus.MISSING):
        await discard_guest(guest.identity_id)
    return status


async def check_access(guest: Guest) -> bool:
    """게스트가 지금 자기 리소스에 접근할 수 있는지. EXPIRED·MISSING이면 게스트를 폐기한다"""
    return await _checked_status(guest) == GuestHostStatus.OPEN


def _delete_guest_row(identity_id: str) -> bool:
    with _transaction() as session:
        guest = crud.get_guest_by_identity(session, identity_id)
        if guest is not None:
            _delete_with_event(session, guest)
        consent_service.delete_consents(session, [identity_id])
    return guest is not None


async def discard_guest(identity_id: str) -> bool:
    """게스트를 폐기한다. 게스트 행이 있었으면 True. 약관 동의와 Kratos identity는 행이 없어도 지운다"""
    deleted = await run_in_threadpool(_delete_guest_row, identity_id)
    await _delete_identity(identity_id)
    return deleted


def _delete_resource_guest_rows(resource_type: ResourceType, resource_id: UUID) -> list[str]:
    with _transaction() as session:
        guests = crud.list_resource_guests(session, resource_type, resource_id)
        identity_ids = [guest.identity_id for guest in guests]
        for guest in guests:
            _delete_with_event(session, guest)
        consent_service.delete_consents(session, identity_ids)
    return identity_ids


async def discard_resource_guests(resource_type: ResourceType, resource_id: UUID) -> int:
    """리소스의 게스트를 모두 폐기하고 그 수를 돌려준다. 리소스를 지운 뒤(커밋 뒤) 부른다"""
    identity_ids = await run_in_threadpool(_delete_resource_guest_rows, resource_type, resource_id)
    for identity_id in identity_ids:
        await _delete_identity(identity_id)
    return len(identity_ids)


def _read_guest_resources() -> list[tuple[ResourceType, UUID]]:
    with _session_manager.get_session() as session:
        return crud.list_guest_resources(session)


async def discard_stale_guests() -> int:
    """게스트가 있는 리소스 중 EXPIRED·MISSING인 리소스의 게스트를 모두 폐기하고 그 수를 돌려준다.
    한 리소스의 실패는 로그로 남기고 다음 리소스로 넘어간다"""
    discarded = 0
    for resource_type, resource_id in await run_in_threadpool(_read_guest_resources):
        try:
            status = await run_in_threadpool(_read_status, resource_type, resource_id)
            if status in (GuestHostStatus.EXPIRED, GuestHostStatus.MISSING):
                discarded += await discard_resource_guests(resource_type, resource_id)
        except Exception:
            logger.exception("게스트 정리 실패: resource_type=%s resource_id=%s", resource_type.value, resource_id)
    return discarded


async def authorize(identity_id: str, resource_type: ResourceType, resource_id: UUID) -> Guest:
    """게스트 identity가 이 리소스에 접근할 수 있으면 게스트 행, 아니면 GuestAccessDeniedError"""
    guest = await run_in_threadpool(_read_guest, identity_id)
    if guest is None or guest.resource_type != resource_type or guest.resource_id != resource_id:
        raise GuestAccessDeniedError()
    if not await check_access(guest):
        raise GuestAccessDeniedError()
    return guest


# ============ 가져오기 ============

# 가져오기 트랜잭션이 잠금을 기다리는 최대 시간 (PostgreSQL). 넘으면 아무것도 바꾸지 않고 GuestImportConflictError
IMPORT_LOCK_TIMEOUT = "5s"
_LOCK_NOT_AVAILABLE = "55P03"  # NOWAIT 잠금 실패와 lock_timeout의 SQLSTATE


def _sqlstate(error: OperationalError) -> str | None:
    return getattr(error.orig, "sqlstate", None) or getattr(error.orig, "pgcode", None)


def _import_rows(
        identity_id: str,
        resource_type: ResourceType,
        resource_id: UUID,
        merge: Callable[[Session, Guest], T],
) -> T:
    with _transaction() as session:
        if session.get_bind().dialect.name == "postgresql":
            session.execute(text(f"SET LOCAL lock_timeout = '{IMPORT_LOCK_TIMEOUT}'"))
        guest = crud.get_guest_by_identity(session, identity_id, for_update=True, key_share=False)
        if guest is None or guest.resource_type != resource_type or guest.resource_id != resource_id:
            raise GuestNotFoundError()
        result = merge(session, guest)
        _delete_with_event(session, guest)
        consent_service.delete_consents(session, [identity_id])
    return result


async def import_guest(
        identity_id: str,
        resource_type: ResourceType,
        resource_id: UUID,
        merge: Callable[[Session, Guest], T],
) -> T:
    """게스트가 리소스에 남긴 것을 리소스가 넘겨받게 하고(merge) 게스트를 폐기한다. merge의 결과를 돌려준다.

    - 게스트 행이 없거나 다른 리소스의 게스트면 GuestNotFoundError. 리소스가 EXPIRED·MISSING이면 접근 정책대로
      게스트를 폐기하고 GuestNotFoundError. CLOSED는 가져온다(게스트와 그 기록이 남아 있는 상태다)
    - 한 트랜잭션: 게스트 행을 잠그고(FOR UPDATE) 다시 확인한 뒤 merge(세션, 게스트 행), 게스트 행 삭제와
      GuestDiscarded, 약관 동의 삭제. 어디서든 실패하면 모두 되돌린다. 커밋한 뒤에 Kratos identity를 지운다
      (폐기와 같다. 실패는 로그만 남긴다)
    - merge가 잡으려는 잠금을 다른 트랜잭션이 쥐고 있거나(NOWAIT, lock_timeout) 다른 요청과 unique 제약에 걸리면
      되돌리고 GuestImportConflictError
    """
    guest = await run_in_threadpool(_read_guest, identity_id)
    if guest is None or guest.resource_type != resource_type or guest.resource_id != resource_id:
        raise GuestNotFoundError()
    if await _checked_status(guest) not in (GuestHostStatus.OPEN, GuestHostStatus.CLOSED):
        raise GuestNotFoundError()
    try:
        result = await run_in_threadpool(_import_rows, identity_id, resource_type, resource_id, merge)
    except IntegrityError:
        raise GuestImportConflictError() from None
    except OperationalError as e:
        if _sqlstate(e) != _LOCK_NOT_AVAILABLE:
            raise
        raise GuestImportConflictError() from None
    await _delete_identity(identity_id)
    return result


# ============ 이름 찾기와 생성 ============

async def _require_open(resource_type: ResourceType, resource_id: UUID) -> None:
    """리소스가 게스트를 받지 않으면 GuestEntryRefusedError. EXPIRED·MISSING이면 게스트를 모두 폐기한다"""
    status = await run_in_threadpool(_read_status, resource_type, resource_id)
    if status != GuestHostStatus.OPEN:
        if status in (GuestHostStatus.EXPIRED, GuestHostStatus.MISSING):
            await discard_resource_guests(resource_type, resource_id)
        raise GuestEntryRefusedError()


async def lookup(data: GuestLookup) -> GuestLookupRead:
    """리소스에서 이름이 data.name인 게스트의 로그인 식별자(handle). 없으면 handle이 None"""
    await _require_open(data.resource_type, data.resource_id)
    guest = await run_in_threadpool(_read_named_guest, data.resource_type, data.resource_id, data.name)
    return GuestLookupRead(handle=guest_handle(guest.id) if guest is not None else None)


def _insert_guest(guest: Guest) -> None:
    """게스트 행을 넣고 커밋한다. 리소스에 같은 이름이 이미 있으면 IntegrityError"""
    with _session_manager.get_session() as session:
        crud.create_guest(session, guest)
        session.commit()


async def create(data: GuestCreate) -> GuestRead:
    """새 게스트를 만들고 로그인 식별자(handle)를 돌려준다.

    리소스 확인 → 같은 이름 확인(있으면 GuestNameTakenError) → 게스트 수 확인(MAX_GUESTS_PER_RESOURCE명이면
    GuestLimitReachedError) → Kratos identity 생성 → 게스트 행 커밋. 약관 동의는 기록하지 않는다(로그인한 뒤 record_consent).
    Turnstile은 인터셉터가 먼저 확인한다 (app/middleware/guest_gate.py).
    행을 넣다가 같은 이름과 겹치면 만든 identity를 지우고 GuestNameTakenError.
    """
    await _require_open(data.resource_type, data.resource_id)
    if await run_in_threadpool(_read_named_guest, data.resource_type, data.resource_id, data.name) is not None:
        raise GuestNameTakenError()
    if await run_in_threadpool(_count_guests, data.resource_type, data.resource_id) >= MAX_GUESTS_PER_RESOURCE:
        raise GuestLimitReachedError()

    guest_id = uuid4()
    handle = guest_handle(guest_id)
    identity = await kratos_admin.create_identity(
        app_config.settings.KRATOS_GUEST_SCHEMA_ID,
        {"handle": handle, "name": data.name},
        data.password,
        verified_addresses=(handle,),
    )
    if identity is None:
        raise GuestServiceUnavailableError()
    guest = Guest.model_validate(data, update={"id": guest_id, "identity_id": identity["id"]})
    try:
        await run_in_threadpool(_insert_guest, guest)
    except IntegrityError:
        await _delete_identity(identity["id"])
        raise GuestNameTakenError()
    except BaseException:
        await _delete_identity(identity["id"])
        raise
    return GuestRead(
        guest_id=guest_id,
        handle=handle,
        resource_type=data.resource_type,
        resource_id=data.resource_id,
    )


def _name_taken_by_other(identity_id: str, name: object) -> bool:
    with _session_manager.get_session() as session:
        guest = crud.get_guest_by_identity(session, identity_id)
        if guest is None or not isinstance(name, str):
            return False
        try:
            name = normalize_guest_name(name)
        except ValueError:
            return False
        holder = crud.get_guest_by_name(session, guest.resource_type, guest.resource_id, name)
        return holder is not None and holder.id != guest.id


async def name_taken_by_other(identity_id: str, name: object) -> bool:
    """identity의 게스트 리소스에서 다른 게스트가 이미 name(정규형으로 비교)을 쓰는지 (/auth 프록시의 이름 변경).

    게스트 행이 없거나 이름이 문자열이 아니거나 정규형을 만들 수 없으면 False (설정 훅이 판정한다).
    """
    return await run_in_threadpool(_name_taken_by_other, identity_id, name)


# ============ 약관 동의 ============

def _read_consent_pending(identity_id: str) -> bool:
    with _session_manager.get_session() as session:
        return crud.get_guest_by_identity(session, identity_id) is not None and consent_service.consent_pending(
            session, identity_id
        )


async def consent_pending(identity_id: str) -> bool:
    """게스트 행이 있고 현재 약관 버전에 동의하지 않았으면 True. 행이 없는(폐기된) 게스트는 접근 확인이 거절한다"""
    return await run_in_threadpool(_read_consent_pending, identity_id)


def _read_consent(identity_id: str) -> GuestConsentRead:
    with _session_manager.get_session() as session:
        if crud.get_guest_by_identity(session, identity_id) is None:
            raise GuestAccessDeniedError()
        return GuestConsentRead(
            consent_version=consent_service.required_version(),
            consent_required=consent_service.consent_pending(session, identity_id),
            consent_notice=consent_service.notice(),
        )


async def read_consent(identity_id: str) -> GuestConsentRead:
    """게스트의 약관 동의 상태 (지금 동의해야 하는 버전, 동의했는지, 예고한 다음 약관). 게스트 행이 없으면 GuestAccessDeniedError"""
    return await run_in_threadpool(_read_consent, identity_id)


def _record_consent(identity_id: str, data: ConsentCreate) -> None:
    with _transaction() as session:
        if crud.get_guest_by_identity(session, identity_id, for_update=True) is None:
            raise GuestAccessDeniedError()
        consent_service.record_consent(session, identity_id, data)


async def record_consent(identity_id: str, data: ConsentCreate) -> None:
    """게스트의 약관 동의를 기록한다. 게스트 행이 없으면 GuestAccessDeniedError, 현재 버전이 아니면
    ConsentVersionMismatchError. 커밋할 때까지 게스트 행을 잠근다(폐기는 그동안 기다린다)"""
    await run_in_threadpool(_record_consent, identity_id, data)


# ============ Kratos 훅 판정 ============

async def login_allowed(identity_id: str, schema_id: str | None) -> bool:
    """게스트 로그인 허용 여부. 게스트 행이 있고 접근 정책이 허용해야 한다.

    회원 로그인은 Kratos의 require_verified_address가 정하므로 게스트가 아니면 허용한다.
    """
    if not is_guest_schema(schema_id):
        return True
    guest = await run_in_threadpool(_read_guest, identity_id)
    if guest is None:
        return False
    return await check_access(guest)


def _valid_name(name: object) -> bool:
    """이름 규칙에 맞고 이미 정규형일 때 True (훅은 Kratos가 저장할 값을 바꿀 수 없다)"""
    if not isinstance(name, str):
        return False
    try:
        return normalize_guest_name(name) == name
    except ValueError:
        return False


def _rename_guest(guest_id: UUID, name: str) -> bool:
    """guest.name을 바꾸고 GuestRenamed를 발행해 커밋한다. 리소스의 다른 게스트가 그 이름이면 False"""
    try:
        with _transaction() as session:
            guest = session.get(Guest, guest_id)
            if guest is None:
                return False
            guest.name = name
            session.add(guest)
            session.flush()
            collect_event(session, GuestRenamed(
                owner_id=guest.identity_id,
                origin=EventOrigin.GUEST,
                guest_id=guest.id,
                resource_type=guest.resource_type,
                resource_id=guest.resource_id,
                name=name,
            ))
            flush_and_dispatch_events(session)
    except IntegrityError:
        return False
    return True


async def settings_change_allowed(method: str, identity_id: str, schema_id: str | None, traits: dict) -> bool:
    """설정 변경 허용 여부. 게스트는 로그인 식별자(handle)를 그대로 둔 이름 변경만 되고,
    같은 리소스의 다른 게스트가 쓰는 이름으로는 바꿀 수 없다. Kratos를 부르지 않는다"""
    if not is_guest_schema(schema_id):
        return True
    if method != "profile":
        return False
    guest = await run_in_threadpool(_read_guest, identity_id)
    if guest is None or not await check_access(guest):
        return False
    if traits.get("handle") != guest_handle(guest.id) or not _valid_name(traits.get("name")):
        return False
    if traits["name"] != guest.name:
        return await run_in_threadpool(_rename_guest, guest.id, traits["name"])
    return True
