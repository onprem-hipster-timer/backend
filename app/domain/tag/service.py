"""
Tag Domain Service

FastAPI Best Practices:
- Service는 비즈니스 로직을 담당
- CRUD 함수를 직접 사용 (Repository 패턴 제거)
- Domain Exception을 발생시켜 비즈니스 규칙 위반 표현
- ORM 모델 반환 (API 레이어에서 DTO 변환)
"""
from typing import List
from uuid import UUID

from sqlmodel import Session

from app.core.auth import CurrentUser
from app.crud import tag as crud
from app.domain.tag.exceptions import (
    TagGroupNotFoundError,
    TagNotFoundError,
    DuplicateTagNameError,
)
from app.domain.tag.model import TagGroup, Tag
from app.domain.tag.schema.dto import TagGroupCreate, TagGroupUpdate, TagCreate, TagUpdate


def _raise_group_not_found(group_id: UUID) -> None:
    """태그 그룹 없음 예외 발생 (상세 정보 포함)"""
    raise TagGroupNotFoundError(f"태그 그룹을 찾을 수 없습니다: {group_id}")


def _raise_tag_not_found(tag_id: UUID) -> None:
    """태그 없음 예외 발생 (상세 정보 포함)"""
    raise TagNotFoundError(f"태그를 찾을 수 없습니다: {tag_id}")


def _raise_duplicate_tag_name(group_id: UUID, tag_name: str) -> None:
    """태그 이름 중복 예외 발생 (상세 정보 포함)"""
    raise DuplicateTagNameError(f"그룹 내 태그 이름이 중복됩니다: {tag_name} (그룹: {group_id})")


class TagService:
    """
    태그 도메인 서비스
    
    CurrentUser를 받아서 사용자별 데이터 격리
    """

    def __init__(self, session: Session, current_user: CurrentUser):
        self.session = session
        self.current_user = current_user
        self.owner_id = current_user.sub

    # ============================================================
    # TagGroup CRUD
    # ============================================================

    def create_tag_group(self, data: TagGroupCreate) -> TagGroup:
        """태그 그룹 생성"""
        data_dict = data.model_dump()
        data_dict['owner_id'] = self.owner_id
        tag_group = TagGroup.model_validate(data_dict)
        return crud.create_tag_group(self.session, tag_group)

    def get_tag_group(self, group_id: UUID) -> TagGroup:
        """태그 그룹 조회"""
        tag_group = crud.get_tag_group(self.session, group_id, self.owner_id)
        if not tag_group:
            _raise_group_not_found(group_id)
        return tag_group

    def get_all_tag_groups(self) -> List[TagGroup]:
        """모든 태그 그룹 조회"""
        return crud.get_all_tag_groups(self.session, self.owner_id)

    def _lock_group(self, group_id: UUID, delete: bool = False) -> TagGroup:
        """그룹 행을 잠그고 읽는다(지울 때는 FOR UPDATE, 아니면 FOR NO KEY UPDATE). 그룹과 그 태그를 쓰는 요청은
        이 잠금에서 차례로 일어나고, 기다리는 동안 그룹이 지워졌으면 TagGroupNotFoundError"""
        tag_group = crud.get_tag_group(self.session, group_id, self.owner_id, for_update=True, key_share=not delete)
        if not tag_group:
            _raise_group_not_found(group_id)
        return tag_group

    def _get_tag_for_write(self, tag_id: UUID) -> Tag:
        """태그가 든 그룹 행 → 태그 행 순서로 잠그고 다시 읽는다. 기다리는 동안 태그가 지워졌으면 TagNotFoundError"""
        tag = crud.get_tag(self.session, tag_id, self.owner_id)
        if not tag or not crud.get_tag_group(self.session, tag.group_id, self.owner_id, for_update=True, key_share=True):
            _raise_tag_not_found(tag_id)
        tag = crud.get_tag(self.session, tag_id, self.owner_id, for_update=True)
        if not tag:
            _raise_tag_not_found(tag_id)
        return tag

    def update_tag_group(self, group_id: UUID, data: TagGroupUpdate) -> TagGroup:
        """태그 그룹 업데이트"""
        return crud.update_tag_group(self.session, self._lock_group(group_id), data)

    def delete_tag_group(self, group_id: UUID) -> None:
        """
        태그 그룹 삭제

        - 태그: CASCADE로 함께 삭제 (할 일·일정·타이머에서 그 태그 연결도 사라진다)
        - 할 일은 태그 그룹이 아니라 할 일 그룹에 속하므로 그대로 둔다
        """
        tag_group = self._lock_group(group_id, delete=True)

        crud.delete_tag_group(self.session, tag_group)

    # ============================================================
    # Tag CRUD
    # ============================================================

    def create_tag(self, data: TagCreate) -> Tag:
        """태그 생성"""
        # 그룹 존재 확인 (그룹 행을 잠가 같은 그룹의 태그 쓰기와 그룹 삭제를 기다린다)
        self._lock_group(data.group_id)

        # 그룹 내 태그 이름 중복 확인
        existing = crud.get_tag_by_name_in_group(self.session, data.group_id, data.name, self.owner_id)
        if existing:
            _raise_duplicate_tag_name(data.group_id, data.name)

        data_dict = data.model_dump()
        data_dict['owner_id'] = self.owner_id
        tag = Tag.model_validate(data_dict)
        return crud.create_tag(self.session, tag)

    def get_tag(self, tag_id: UUID) -> Tag:
        """태그 조회"""
        tag = crud.get_tag(self.session, tag_id, self.owner_id)
        if not tag:
            _raise_tag_not_found(tag_id)
        return tag

    def get_tags_by_group(self, group_id: UUID) -> List[Tag]:
        """그룹별 태그 조회"""
        # 그룹 존재 확인
        tag_group = crud.get_tag_group(self.session, group_id, self.owner_id)
        if not tag_group:
            _raise_group_not_found(group_id)

        return crud.get_tags_by_group(self.session, group_id, self.owner_id)

    def get_all_tags(self) -> List[Tag]:
        """모든 태그 조회"""
        return crud.get_all_tags(self.session, self.owner_id)

    def update_tag(self, tag_id: UUID, data: TagUpdate) -> Tag:
        """태그 업데이트"""
        tag = self._get_tag_for_write(tag_id)

        # 이름 변경 시 중복 확인
        if data.name is not None and data.name != tag.name:
            existing = crud.get_tag_by_name_in_group(self.session, tag.group_id, data.name, self.owner_id)
            if existing:
                _raise_duplicate_tag_name(tag.group_id, data.name)

        return crud.update_tag(self.session, tag, data)

    def delete_tag(self, tag_id: UUID) -> None:
        """
        태그 삭제 (일정에서 태그 연결만 제거, 일정은 유지)
        
        모든 태그가 삭제되었으면 그룹도 자동 삭제됩니다. 그룹 행을 잠근 뒤 남은 태그를 보므로, 같은 그룹의 태그 만들기·삭제가
        겹쳐도 앞 요청이 남긴 상태로 판단합니다.
        """
        tag = self._get_tag_for_write(tag_id)

        group_id = tag.group_id
        crud.delete_tag(self.session, tag)

        # 모든 태그가 삭제되었는지 확인 (반복 일정 패턴과 동일)
        if self._are_all_tags_deleted(group_id):
            # 모든 태그가 삭제되었으면 그룹도 삭제
            group = crud.get_tag_group(self.session, group_id, self.owner_id)
            if group:
                crud.delete_tag_group(self.session, group)

    def _are_all_tags_deleted(self, group_id: UUID) -> bool:
        """
        그룹의 모든 태그가 삭제되었는지 확인
        
        반복 일정의 _are_all_instances_deleted 패턴과 동일합니다.
        
        :param group_id: 태그 그룹 ID
        :return: 모든 태그가 삭제되었으면 True
        """
        remaining_tags = crud.get_tags_by_group(self.session, group_id, self.owner_id)
        return len(remaining_tags) == 0

    # ============================================================
    # Schedule-Tag 관계 관리
    # ============================================================

    def add_tag_to_schedule(self, schedule_id: UUID, tag_id: UUID) -> None:
        """일정에 태그 추가"""
        # 태그 존재 확인
        tag = crud.get_tag(self.session, tag_id, self.owner_id)
        if not tag:
            _raise_tag_not_found(tag_id)

        # 이미 연결되어 있는지 확인
        existing = crud.get_schedule_tag(self.session, schedule_id, tag_id)
        if existing:
            return  # 이미 연결됨

        crud.add_schedule_tag(self.session, schedule_id, tag_id)

    def remove_tag_from_schedule(self, schedule_id: UUID, tag_id: UUID) -> None:
        """일정에서 태그 제거"""
        schedule_tag = crud.get_schedule_tag(self.session, schedule_id, tag_id)
        if schedule_tag:
            crud.delete_schedule_tag(self.session, schedule_tag)

    def get_schedule_tags(self, schedule_id: UUID) -> List[Tag]:
        """일정의 태그 조회"""
        return crud.get_schedule_tags(self.session, schedule_id)

    def set_schedule_tags(self, schedule_id: UUID, tag_ids: List[UUID]) -> List[Tag]:
        """일정의 태그 일괄 설정 (기존 태그 교체)"""
        # 태그 존재 확인
        for tag_id in tag_ids:
            tag = crud.get_tag(self.session, tag_id, self.owner_id)
            if not tag:
                _raise_tag_not_found(tag_id)

        # 기존 태그 연결 삭제
        crud.delete_all_schedule_tags(self.session, schedule_id)

        # 새 태그 연결
        for tag_id in tag_ids:
            crud.add_schedule_tag(self.session, schedule_id, tag_id)

        return self.get_schedule_tags(schedule_id)

    # ============================================================
    # ScheduleException-Tag 관계 관리
    # ============================================================

    def add_tag_to_schedule_exception(self, exception_id: UUID, tag_id: UUID) -> None:
        """예외 일정에 태그 추가"""
        tag = crud.get_tag(self.session, tag_id, self.owner_id)
        if not tag:
            _raise_tag_not_found(tag_id)

        existing = crud.get_schedule_exception_tag(self.session, exception_id, tag_id)
        if existing:
            return

        crud.add_schedule_exception_tag(self.session, exception_id, tag_id)

    def remove_tag_from_schedule_exception(self, exception_id: UUID, tag_id: UUID) -> None:
        """예외 일정에서 태그 제거"""
        exception_tag = crud.get_schedule_exception_tag(self.session, exception_id, tag_id)
        if exception_tag:
            crud.delete_schedule_exception_tag(self.session, exception_tag)

    def get_schedule_exception_tags(self, exception_id: UUID) -> List[Tag]:
        """예외 일정의 태그 조회"""
        return crud.get_schedule_exception_tags(self.session, exception_id)

    def set_schedule_exception_tags(self, exception_id: UUID, tag_ids: List[UUID]) -> List[Tag]:
        """예외 일정의 태그 일괄 설정"""
        # 태그 존재 확인
        for tag_id in tag_ids:
            tag = crud.get_tag(self.session, tag_id, self.owner_id)
            if not tag:
                _raise_tag_not_found(tag_id)

        # 기존 태그 연결 삭제
        crud.delete_all_schedule_exception_tags(self.session, exception_id)

        # 새 태그 연결
        for tag_id in tag_ids:
            crud.add_schedule_exception_tag(self.session, exception_id, tag_id)

        return self.get_schedule_exception_tags(exception_id)

    # ============================================================
    # Timer-Tag 관계 관리
    # ============================================================

    def add_tag_to_timer(self, timer_id: UUID, tag_id: UUID) -> None:
        """타이머에 태그 추가"""
        # 태그 존재 확인
        tag = crud.get_tag(self.session, tag_id, self.owner_id)
        if not tag:
            _raise_tag_not_found(tag_id)

        # 이미 연결되어 있는지 확인
        existing = crud.get_timer_tag(self.session, timer_id, tag_id)
        if existing:
            return  # 이미 연결됨

        crud.add_timer_tag(self.session, timer_id, tag_id)

    def remove_tag_from_timer(self, timer_id: UUID, tag_id: UUID) -> None:
        """타이머에서 태그 제거"""
        timer_tag = crud.get_timer_tag(self.session, timer_id, tag_id)
        if timer_tag:
            crud.delete_timer_tag(self.session, timer_tag)

    def get_timer_tags(self, timer_id: UUID) -> List[Tag]:
        """타이머의 태그 조회"""
        return crud.get_timer_tags(self.session, timer_id)

    def set_timer_tags(self, timer_id: UUID, tag_ids: List[UUID]) -> List[Tag]:
        """타이머의 태그 일괄 설정 (기존 태그 교체)"""
        # 태그 존재 확인
        for tag_id in tag_ids:
            tag = crud.get_tag(self.session, tag_id, self.owner_id)
            if not tag:
                _raise_tag_not_found(tag_id)

        # 기존 태그 연결 삭제
        crud.delete_all_timer_tags(self.session, timer_id)

        # 새 태그 연결
        for tag_id in tag_ids:
            crud.add_timer_tag(self.session, timer_id, tag_id)

        return self.get_timer_tags(timer_id)

    # ============================================================
    # Todo-Tag 관계 관리
    # ============================================================

    def add_tag_to_todo(self, todo_id: UUID, tag_id: UUID) -> None:
        """Todo에 태그 추가"""
        # 태그 존재 확인
        tag = crud.get_tag(self.session, tag_id, self.owner_id)
        if not tag:
            _raise_tag_not_found(tag_id)

        # 이미 연결되어 있는지 확인
        existing = crud.get_todo_tag(self.session, todo_id, tag_id)
        if existing:
            return  # 이미 연결됨

        crud.add_todo_tag(self.session, todo_id, tag_id)

    def remove_tag_from_todo(self, todo_id: UUID, tag_id: UUID) -> None:
        """Todo에서 태그 제거"""
        todo_tag = crud.get_todo_tag(self.session, todo_id, tag_id)
        if todo_tag:
            crud.delete_todo_tag(self.session, todo_tag)

    def get_todo_tags(self, todo_id: UUID) -> List[Tag]:
        """Todo의 태그 조회"""
        return crud.get_todo_tags(self.session, todo_id)

    def set_todo_tags(self, todo_id: UUID, tag_ids: List[UUID]) -> List[Tag]:
        """Todo의 태그 일괄 설정 (기존 태그 교체)"""
        # 태그 존재 확인
        for tag_id in tag_ids:
            tag = crud.get_tag(self.session, tag_id, self.owner_id)
            if not tag:
                _raise_tag_not_found(tag_id)

        # 기존 태그 연결 삭제
        crud.delete_all_todo_tags(self.session, todo_id)

        # 새 태그 연결
        for tag_id in tag_ids:
            crud.add_todo_tag(self.session, todo_id, tag_id)

        return self.get_todo_tags(todo_id)
