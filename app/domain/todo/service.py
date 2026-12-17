"""
Todo Service

FastAPI Best Practices:
- Service는 비즈니스 로직을 담당
- CRUD 함수를 직접 사용 (Repository 패턴 제거)
- Domain Exception을 발생시켜 비즈니스 규칙 위반 표현
"""
from dataclasses import dataclass
from datetime import datetime
from typing import List, Optional
from uuid import UUID

from sqlmodel import Session

from app.core.auth import CurrentUser
from app.crud import schedule as schedule_crud
from app.crud import timer as timer_crud
from app.crud import todo as crud
from app.crud import visibility as visibility_crud
from app.domain.dateutil.service import ensure_utc_naive
from app.domain.schedule.schema.dto import ScheduleRead
from app.domain.tag.model import Tag
from app.domain.tag.schema.dto import TagRead
from app.domain.timer.enums import LinkedTimerPolicy
from app.domain.todo.enums import LinkedSchedulePolicy, TodoStatus
from app.domain.todo.exceptions import (
    LinkedSchedulePolicyRequiredError,
    TodoNotFoundError,
    TodoInvalidParentError,
    TodoSelfReferenceError,
    TodoParentGroupMismatchError,
    TodoCycleError,
    TodoStatusLinkageMismatchError,
)
from app.domain.todo.model import Todo
from app.domain.todo.schema.dto import (
    TodoCreate as TodoCreateDTO,
    TodoRead,
    TodoUpdate as TodoUpdateDTO,
    TodoStats,
    TagStat,
    TodoIncludeReason,
)
from app.domain.todo.events import (
    TodoContentChanged,
    TodoDeadlineChanged,
    TodoDeadlineRemoved,
    TodoDeadlineSet,
    TodoDeleted,
    TodoLinkedToSchedule,
    TodoStatusChanged,
    TodoTagsChanged,
)
from app.domain.visibility.enums import ResourceType
from app.domain.visibility.service import VisibilityService
from app.shared.events import EventOrigin
from app.shared.uow import collect_event, flush_and_dispatch_events


@dataclass
class TodoListResult:
    """Todo 리스트 조회 결과 (include_reason 포함)"""
    todos: List[Todo]
    include_reason_by_id: dict[UUID, TodoIncludeReason]


class TodoService:
    """
    Todo Service - 비즈니스 로직
    
    Todo는 독립적인 엔티티입니다.
    deadline이 있으면 별도의 Schedule을 생성할 수 있습니다.
    CurrentUser를 받아서 사용자별 데이터 격리
    """

    def __init__(self, session: Session, current_user: CurrentUser):
        self.session = session
        self.current_user = current_user
        self.owner_id = current_user.sub

    def _validate_parent_id(
            self,
            parent_id: Optional[UUID],
            child_todo_group_id: UUID,
            child_id: Optional[UUID] = None,
    ) -> None:
        """
        parent_id 유효성 검증
        
        검증 규칙:
        - parent_id가 있으면 해당 Todo가 존재해야 함
        - 자기 자신을 부모로 설정 불가
        - 부모와 자식의 todo_group_id가 일치해야 함
        - 순환 참조 생성 불가 (child_id가 parent_id의 조상인 경우)
        
        :param parent_id: 검증할 부모 Todo ID
        :param child_todo_group_id: 자식 Todo의 todo_group_id
        :param child_id: 자식 Todo ID (update 시 자기참조/순환 검증용)
        :raises TodoSelfReferenceError: 자기 자신을 부모로 설정 시
        :raises TodoInvalidParentError: 부모 Todo가 존재하지 않을 때
        :raises TodoParentGroupMismatchError: 그룹이 일치하지 않을 때
        :raises TodoCycleError: 순환 참조가 생성될 때
        """
        if parent_id is None:
            return

        # 자기 자신을 부모로 설정 불가
        if child_id is not None and parent_id == child_id:
            raise TodoSelfReferenceError()

        # 부모 Todo 존재 확인. 부모 행을 FOR KEY SHARE로 잡아, 부모 삭제가 진행 중이면 기다렸다가 이 오류다
        parent = crud.get_todo(self.session, parent_id, self.owner_id)
        if not parent or not crud.lock_todo_for_share(self.session, parent_id, self.owner_id):
            raise TodoInvalidParentError()

        # 그룹 일관성 확인
        if parent.todo_group_id != child_todo_group_id:
            raise TodoParentGroupMismatchError()

        # 순환 참조 검사 (update 시에만 의미 있음)
        # child_id를 parent_id의 조상으로 설정하면 cycle 발생
        if child_id is not None:
            self._check_cycle(parent_id, child_id)

    def _move_subtree(self, todo: Todo, group_id: UUID, keep_parent: bool) -> None:
        """
        옮긴 할 일의 하위 할 일을 모두 같은 그룹으로 옮긴다 (트리 모양 그대로)

        부모가 옛 그룹에 남으면 부모 연결을 끊어 새 그룹의 최상위로 둔다.
        요청에 parent_id가 있었으면 이미 새 그룹 기준으로 검사했으므로 그대로 둔다.
        """
        crud.set_todos_group(
            self.session, crud.get_descendant_ids(self.session, todo.id, self.owner_id), self.owner_id, group_id,
        )
        if keep_parent or todo.parent_id is None:
            return
        parent = crud.get_todo(self.session, todo.parent_id, self.owner_id)
        if parent is None or parent.todo_group_id != group_id:
            todo.parent_id = None
            self.session.flush()

    def _get_linkable_schedule(self, schedule_id: UUID, todo_id: Optional[UUID] = None):
        """연결할 기존 일정 (규칙과 잠금은 ScheduleService.get_linkable_schedule)"""
        from app.domain.schedule.service import ScheduleService
        return ScheduleService(self.session, self.current_user).get_linkable_schedule(schedule_id, todo_id)

    def _check_cycle(self, parent_id: UUID, child_id: UUID) -> None:
        """
        순환 참조 검사
        
        parent_id에서 조상 체인을 따라 올라가며 child_id에 도달하면 cycle.
        무한 루프 방지를 위해 visited set 사용.
        
        :param parent_id: 새로 설정할 부모 ID
        :param child_id: 현재 Todo ID (이 Todo가 parent_id의 조상이면 cycle)
        :raises TodoCycleError: cycle이 감지되면
        """
        visited: set[UUID] = set()
        current_id: Optional[UUID] = parent_id

        while current_id is not None:
            # child_id에 도달하면 cycle
            if current_id == child_id:
                raise TodoCycleError()

            # 이미 방문한 노드면 기존 데이터에 cycle 있음 - 더 이상 진행 불가
            if current_id in visited:
                break

            visited.add(current_id)

            # 부모로 이동
            current = crud.get_todo(self.session, current_id, self.owner_id)
            if current is None:
                break
            current_id = current.parent_id

    def create_todo(self, data: TodoCreateDTO) -> Todo:
        """
        Todo 생성

        비즈니스 로직:
        - Todo 모델 직접 생성
        - parent_id 지원 (부모 Todo 지정)
        - deadline이 있으면 별도 Schedule 생성 및 source_todo_id 설정
        - schedule_id가 있으면 그 기존 일정을 연결하고 deadline은 그 일정의 시작 시각
        - 태그는 TagService.set_todo_tags() 사용
        - status 기본값: UNSCHEDULED

        :param data: Todo 생성 데이터
        :return: 생성된 Todo
        :raises TodoInvalidParentError: 부모 Todo가 존재하지 않을 때
        :raises TodoParentGroupMismatchError: 부모와 그룹이 일치하지 않을 때
        :raises ScheduleNotFoundError, ScheduleAlreadyLinkedToTodoError, RecurringScheduleCannotLinkTodoError:
            schedule_id의 일정을 연결할 수 없을 때 (ScheduleService.get_linkable_schedule)
        """
        # 그룹을 정하고(안 주면 기본 그룹, 주면 내 그룹인지 확인) parent_id 검증 (존재/그룹 일치)
        from app.domain.todo_group.service import TodoGroupService
        todo_group_id = TodoGroupService(self.session, self.current_user).resolve_group_id(data.todo_group_id)
        self._validate_parent_id(data.parent_id, todo_group_id)

        linked_schedule = None
        deadline = data.deadline
        if data.schedule_id is not None:
            linked_schedule = self._get_linkable_schedule(data.schedule_id)
            deadline = linked_schedule.start_time

        # UNSCHEDULED/SCHEDULED는 연동 유무 플래그 — 명시 값이 실제 연동 상태와
        # 불일치하면 거부, 미지정 시 자동 계산. DONE/CANCELLED는 사용자 상태
        derived_flag = TodoStatus.SCHEDULED if deadline else TodoStatus.UNSCHEDULED
        if "status" in data.model_fields_set and data.status is not None:
            status = data.status
            if status in (TodoStatus.UNSCHEDULED, TodoStatus.SCHEDULED) and status != derived_flag:
                raise TodoStatusLinkageMismatchError()
        else:
            status = derived_flag

        # Todo 모델 생성
        todo = Todo(
            owner_id=self.owner_id,
            title=data.title,
            description=data.description,
            deadline=deadline,
            todo_group_id=todo_group_id,
            parent_id=data.parent_id,
            status=status,
        )
        todo = crud.create_todo(self.session, todo)

        # 태그 설정 (Schedule 생성 전에 먼저 설정하여 Schedule에도 태그 복사 가능)
        if data.tag_ids:
            from app.domain.tag.service import TagService
            tag_service = TagService(self.session, self.current_user)
            tag_service.set_todo_tags(todo.id, data.tag_ids)
            self.session.refresh(todo)

        if data.deadline:
            collect_event(self.session, TodoDeadlineSet(
                owner_id=self.owner_id,
                origin=EventOrigin.TODO,
                todo_id=todo.id,
            ))
        if linked_schedule is not None:
            collect_event(self.session, TodoLinkedToSchedule(
                owner_id=self.owner_id,
                origin=EventOrigin.TODO,
                todo_id=todo.id,
                schedule_id=linked_schedule.id,
            ))

        # 응답 조립 전에 dispatch해야 자동 생성 리소스가 응답에 보인다
        flush_and_dispatch_events(self.session)

        return todo

    def get_todo(self, todo_id: UUID) -> Todo:
        """
        Todo 조회 (본인 소유만)
        
        :param todo_id: Todo ID
        :return: Todo
        :raises TodoNotFoundError: Todo를 찾을 수 없는 경우
        """
        todo = crud.get_todo(self.session, todo_id, self.owner_id)
        if not todo:
            raise TodoNotFoundError()
        return todo

    def get_todo_with_access_check(self, todo_id: UUID) -> tuple[Todo, bool]:
        """
        Todo 조회 (공유 리소스 접근 제어 포함)
        
        본인 소유이거나 공유 접근 권한이 있는 경우 반환합니다.
        
        :param todo_id: Todo ID
        :return: (Todo, is_shared) 튜플
        :raises TodoNotFoundError: Todo가 없거나 접근할 수 없는 경우
        """

        # 먼저 ID로만 조회 (소유자 무관)
        todo = crud.get_todo_by_id(self.session, todo_id)
        if not todo:
            raise TodoNotFoundError()

        # 본인 소유인 경우
        if todo.owner_id == self.owner_id:
            return todo, False

        # 타인 소유인 경우 접근 권한 확인
        visibility_service = VisibilityService(self.session, self.current_user)
        if not visibility_service.can_access(
            resource_type=ResourceType.TODO,
            resource_id=todo_id,
            owner_id=todo.owner_id,
        ):
            raise TodoNotFoundError()

        return todo, True

    def get_shared_todos(
            self,
            todo_group_ids: Optional[List[UUID]] = None,
            tag_ids: Optional[List[UUID]] = None,
            statuses: Optional[List[TodoStatus]] = None,
            deadline_start: Optional[datetime] = None,
            deadline_end: Optional[datetime] = None,
    ) -> list[Todo]:
        """
        공유된 Todo 조회 (타인 소유, 접근 권한 있는 것만)
        
        N+1 문제 방지를 위해 배치 패턴 사용:
        1. visibility 후보 목록 조회
        2. 리소스 배치 조회
        3. 배치 권한 필터링
        4. 필터에 맞는 것만 (조상은 넣지 않는다). 필터를 주지 않으면 모두

        :param todo_group_ids: 이 할 일 그룹 중 하나에 속한 Todo
        :param tag_ids: 이 태그를 모두 가진 Todo (AND 방식)
        :param statuses, deadline_start, deadline_end: _matches_filters
        :return: 공유된 Todo 리스트
        """
        # 1. 후보 목록 조회 (visibility != PRIVATE, owner != me)
        visibilities = visibility_crud.get_shared_visibilities(
            self.session,
            ResourceType.TODO,
            exclude_owner_id=self.owner_id,
        )

        if not visibilities:
            return []

        # 2. 리소스 ID 추출 및 배치 조회
        resource_ids = [v.resource_id for v in visibilities]
        todos = crud.get_todos_by_ids(self.session, resource_ids)

        if not todos:
            return []

        # 3. 배치 권한 필터링
        visibility_service = VisibilityService(self.session, self.current_user)
        accessible = visibility_service.filter_accessible_resources(
            resource_type=ResourceType.TODO,
            visibilities=visibilities,
            resources=todos,
            get_resource_id=lambda t: t.id,
        )

        # 4. 필터 적용
        return [
            t for t in accessible
            if (not todo_group_ids or t.todo_group_id in todo_group_ids)
            and (not tag_ids or set(tag_ids) <= {tag.id for tag in t.tags})
            and self._matches_filters(t, statuses, deadline_start, deadline_end)
        ]

    def list_todos(
            self,
            tag_ids: Optional[List[UUID]] = None,
            todo_group_ids: Optional[List[UUID]] = None,
            parent_id: Optional[UUID] = None,
            statuses: Optional[List[TodoStatus]] = None,
            deadline_start: Optional[datetime] = None,
            deadline_end: Optional[datetime] = None,
    ) -> TodoListResult:
        """
        내 Todo 목록 조회 (그룹·태그·상태·마감 필터) + include_reason 맵 반환
        
        비즈니스 로직:
        - tag_ids: AND 방식 (모든 지정 태그 포함해야 함)
        - todo_group_ids: 해당 할 일 그룹에 속한 Todo 반환
        - parent_id: 부모 Todo로 필터링
        - statuses, deadline_start, deadline_end: _matches_filters
        - 정렬: STATUS_ORDER → deadline(오름차순, null은 뒤) → created_at(내림차순)
        - 태그·상태·마감 필터 시 조상도 포함, include_reason으로 MATCH/ANCESTOR 구분
        
        :param tag_ids: 필터링할 태그 ID 리스트 (AND 방식)
        :param todo_group_ids: 필터링할 할 일 그룹 ID 리스트
        :param parent_id: 부모 Todo ID (선택)
        :param statuses: 이 상태 중 하나인 Todo
        :param deadline_start: 마감이 이 시각 이후(포함)인 Todo
        :param deadline_end: 마감이 이 시각 이전(미포함)인 Todo
        :return: TodoListResult (todos + include_reason_by_id)
        """
        # 1. DB 조회 (정렬 적용)
        all_todos = crud.get_todos_sorted(self.session, self.owner_id, todo_group_ids, parent_id)

        # 2. 태그·상태·마감 필터가 없으면 전부 MATCH
        if not (tag_ids or statuses or deadline_start or deadline_end):
            reason_map = {t.id: TodoIncludeReason.MATCH for t in all_todos}
            return TodoListResult(todos=all_todos, include_reason_by_id=reason_map)

        # 3. 태그·상태·마감 필터 적용 → matched_ids
        matched_ids = self._apply_tag_filter(all_todos, tag_ids) & {
            t.id for t in all_todos if self._matches_filters(t, statuses, deadline_start, deadline_end)
        }

        # 4. parent_by_id 맵 구성 (session.get 최소화)
        parent_by_id = {t.id: t.parent_id for t in all_todos}

        # 5. 조상 ID 수집 → ancestor_ids
        ancestor_ids = self._collect_ancestor_ids(parent_by_id, matched_ids)

        # 6. include_reason 맵 생성
        reason_map = self._build_include_reason_map(matched_ids, ancestor_ids)

        # 7. 정렬 순서 유지하며 visible todos 선택
        visible_ids = matched_ids | ancestor_ids
        visible_todos = [t for t in all_todos if t.id in visible_ids]

        return TodoListResult(todos=visible_todos, include_reason_by_id=reason_map)

    @staticmethod
    def _matches_filters(
            todo: Todo,
            statuses: Optional[List[TodoStatus]] = None,
            deadline_start: Optional[datetime] = None,
            deadline_end: Optional[datetime] = None,
    ) -> bool:
        """
        상태·마감 필터에 맞는지 (내 목록의 MATCH 판정, 공유된 Todo의 필터)

        - statuses: 이 상태 중 하나
        - 마감 구간은 반열린 구간 [deadline_start, deadline_end). 시간대가 없는 값은 UTC로 읽는다
        - 마감 경계를 하나라도 주면 마감이 없는 Todo는 맞지 않는다
        """
        if statuses and todo.status not in statuses:
            return False
        if deadline_start is None and deadline_end is None:
            return True
        if todo.deadline is None:
            return False
        if deadline_start is not None and todo.deadline < ensure_utc_naive(deadline_start):
            return False
        return deadline_end is None or todo.deadline < ensure_utc_naive(deadline_end)

    def _apply_tag_filter(
            self,
            todos: List[Todo],
            tag_ids: List[UUID],
    ) -> set[UUID]:
        """
        태그 필터를 적용하여 매칭된 Todo ID 집합 반환 (AND 방식)
        """
        if not todos or not tag_ids:
            return {t.id for t in todos}

        todo_ids = [t.id for t in todos]
        todo_tag_map = crud.get_todo_tag_map(self.session, todo_ids)

        tag_ids_set = set(tag_ids)
        return {
            t.id for t in todos
            if tag_ids_set.issubset(todo_tag_map.get(t.id, set()))
        }

    def _collect_ancestor_ids(
            self,
            parent_by_id: dict[UUID, Optional[UUID]],
            matched_ids: set[UUID],
    ) -> set[UUID]:
        """
        매칭된 Todo들의 조상 ID 집합 수집 (ANCESTOR 전용, cycle-safe)
        
        parent_by_id 맵을 우선 사용하여 session.get 호출 최소화.
        맵에 없는 조상만 DB에서 조회.
        """
        ancestor_ids: set[UUID] = set()
        visited: set[UUID] = set()

        for todo_id in matched_ids:
            current_id: Optional[UUID] = parent_by_id.get(todo_id)

            while current_id is not None:
                if current_id in visited:
                    break  # cycle 감지 또는 이미 처리됨
                visited.add(current_id)

                if current_id not in matched_ids:
                    ancestor_ids.add(current_id)

                # 맵에 있으면 맵에서, 없으면 DB 조회
                if current_id in parent_by_id:
                    current_id = parent_by_id[current_id]
                else:
                    # DB에서 부모 조회 (all_todos에 없는 조상)
                    todo = crud.get_todo(self.session, current_id, self.owner_id)
                    if todo is None:
                        break
                    parent_by_id[current_id] = todo.parent_id  # 캐싱
                    current_id = todo.parent_id

        return ancestor_ids

    @staticmethod
    def _build_include_reason_map(
            matched_ids: set[UUID],
            ancestor_ids: set[UUID],
    ) -> dict[UUID, TodoIncludeReason]:
        """
        matched_ids와 ancestor_ids로부터 include_reason 맵 생성
        """
        reason_map: dict[UUID, TodoIncludeReason] = {}
        for tid in matched_ids:
            reason_map[tid] = TodoIncludeReason.MATCH
        for tid in ancestor_ids:
            reason_map[tid] = TodoIncludeReason.ANCESTOR
        return reason_map

    def update_todo(self, todo_id: UUID, data: TodoUpdateDTO) -> Todo:
        """
        Todo 업데이트
        
        비즈니스 로직:
        - Todo 모델 직접 업데이트
        - deadline 변경 시 Schedule 생성/업데이트/삭제 처리
        - schedule_id가 있으면 그 기존 일정을 연결하고 deadline은 그 일정의 시작 시각.
          이미 다른 일정이 연결돼 있으면 linked_schedule_policy로 그 일정을 처리한다
        - status 업데이트 지원. status가 바뀌면(연동 플래그 자동 전이 포함) 연결된 실행 중·일시정지
          타이머에 반영 (TodoStatusChanged → app/domain/timer/event_handlers.py)
        - parent_id 업데이트 지원 (트리 구조 변경)
        - todo_group_id를 바꾸면 하위 할 일도 함께 옮기고, 부모가 옛 그룹에 남으면 새 그룹의 최상위가 된다
        - 태그는 TagService.set_todo_tags() 사용
        
        :param todo_id: Todo ID
        :param data: 업데이트 데이터
        :return: 업데이트된 Todo
        :raises TodoNotFoundError: Todo를 찾을 수 없는 경우
        :raises TodoSelfReferenceError: 자기 자신을 부모로 설정 시
        :raises TodoInvalidParentError: 부모 Todo가 존재하지 않을 때
        :raises TodoParentGroupMismatchError: 부모와 그룹이 일치하지 않을 때
        :raises TodoGroupNotFoundError: 옮길 할 일 그룹이 없거나 남의 것일 때
        :raises ScheduleNotFoundError, ScheduleAlreadyLinkedToTodoError, RecurringScheduleCannotLinkTodoError:
            schedule_id의 일정을 연결할 수 없을 때 (ScheduleService.get_linkable_schedule)
        :raises LinkedSchedulePolicyRequiredError: 다른 일정이 연결돼 있는데 정책이 없을 때
        """
        # 투영 Schedule보다 Todo 행을 먼저 잠근다 (ScheduleService._get_schedule_for_write와 같은 순서)
        todo = crud.get_todo(self.session, todo_id, self.owner_id, for_update=True)
        if not todo:
            raise TodoNotFoundError()

        # 업데이트 데이터 준비
        update_dict = data.model_dump()

        # 다른 할 일 그룹으로 옮기면 그 그룹이 내 것인지 먼저 확인한다
        new_group_id = update_dict.get('todo_group_id')
        moving_group = new_group_id is not None and new_group_id != todo.todo_group_id
        if moving_group:
            from app.domain.todo_group.service import TodoGroupService
            TodoGroupService(self.session, self.current_user).resolve_group_id(new_group_id)

        # parent_id 변경 시 검증 (옮기면 새 그룹 기준)
        if 'parent_id' in update_dict:
            effective_todo_group_id = new_group_id if moving_group else todo.todo_group_id
            self._validate_parent_id(update_dict['parent_id'], effective_todo_group_id, todo_id)

        old_status = todo.status

        # 기존 일정 연결: 일정은 Todo 행 다음에 잠근다. 이미 연결된 다른 일정이 있으면 정책 필수
        linked_schedule = None
        if 'schedule_id' in update_dict:
            linked_schedule = self._get_linkable_schedule(update_dict['schedule_id'], todo_id)
            previous = [
                s for s in schedule_crud.get_schedules_by_source_todo_id(self.session, todo_id, self.owner_id)
                if s.id != linked_schedule.id
            ]
            policy_value = update_dict.get('linked_schedule_policy')
            if previous and policy_value is None:
                raise LinkedSchedulePolicyRequiredError()

        # deadline 변경 처리
        deadline_updated = 'deadline' in update_dict
        old_deadline = todo.deadline
        new_deadline = update_dict.get('deadline')

        # UNSCHEDULED/SCHEDULED는 연동 유무 플래그 — 명시 값이 요청 반영 후의
        # 연동 상태와 불일치하면 거부 (DONE/CANCELLED는 사용자 상태라 자유)
        explicit_status = update_dict.get('status')
        if explicit_status in (TodoStatus.UNSCHEDULED, TodoStatus.SCHEDULED):
            if linked_schedule is not None:
                will_be_linked = True
            elif deadline_updated:
                will_be_linked = new_deadline is not None
            else:
                will_be_linked = bool(schedule_crud.get_schedules_by_source_todo_id(
                    self.session, todo_id, self.owner_id
                ))
            derived_flag = TodoStatus.SCHEDULED if will_be_linked else TodoStatus.UNSCHEDULED
            if explicit_status != derived_flag:
                raise TodoStatusLinkageMismatchError()

        if deadline_updated:
            if old_deadline and not new_deadline:
                # 정책은 연결 투영이 있을 때만 필수 (없으면 정리할 대상이 없음)
                linked = schedule_crud.get_schedules_by_source_todo_id(
                    self.session, todo_id, self.owner_id
                )
                policy_value = update_dict.get('linked_schedule_policy')
                if linked and policy_value is None:
                    raise LinkedSchedulePolicyRequiredError()
                if linked:
                    collect_event(self.session, TodoDeadlineRemoved(
                        owner_id=self.owner_id,
                        origin=EventOrigin.TODO,
                        todo_id=todo_id,
                        policy=LinkedSchedulePolicy(policy_value),
                    ))
            else:
                event_type = TodoDeadlineSet if not old_deadline else TodoDeadlineChanged
                collect_event(self.session, event_type(
                    owner_id=self.owner_id,
                    origin=EventOrigin.TODO,
                    todo_id=todo_id,
                ))

        # 제목·태그 변경 이벤트보다 먼저 수집해 같은 요청의 변경이 새로 연결한 일정에 반영된다
        if linked_schedule is not None and linked_schedule.source_todo_id != todo_id:
            policy_value = update_dict.get('linked_schedule_policy')
            collect_event(self.session, TodoLinkedToSchedule(
                owner_id=self.owner_id,
                origin=EventOrigin.TODO,
                todo_id=todo_id,
                schedule_id=linked_schedule.id,
                policy=LinkedSchedulePolicy(policy_value) if policy_value is not None else None,
            ))

        if 'title' in update_dict or 'description' in update_dict:
            collect_event(self.session, TodoContentChanged(
                owner_id=self.owner_id,
                origin=EventOrigin.TODO,
                todo_id=todo_id,
            ))

        # 태그 업데이트 (tag_ids가 설정된 경우에만)
        tag_ids_updated = 'tag_ids' in update_dict
        if tag_ids_updated:
            from app.domain.tag.service import TagService
            tag_service = TagService(self.session, self.current_user)
            tag_service.set_todo_tags(todo.id, update_dict['tag_ids'] or [])
            collect_event(self.session, TodoTagsChanged(
                owner_id=self.owner_id,
                origin=EventOrigin.TODO,
                todo_id=todo_id,
            ))
        # 나머지 필드 업데이트
        todo = crud.update_todo(self.session, todo, data)

        if moving_group:
            self._move_subtree(todo, new_group_id, keep_parent='parent_id' in update_dict)

        if linked_schedule is not None:
            todo.deadline = linked_schedule.start_time

        # status 자동 불변조건 (명시 status 없을 때만): 투영 생성·연결→SCHEDULED, 제거→UNSCHEDULED
        if linked_schedule is not None and 'status' not in update_dict:
            if todo.status not in (TodoStatus.DONE, TodoStatus.CANCELLED):
                todo.status = TodoStatus.SCHEDULED
        if deadline_updated and 'status' not in update_dict:
            if new_deadline and todo.status not in (TodoStatus.DONE, TodoStatus.CANCELLED):
                todo.status = TodoStatus.SCHEDULED
            elif not new_deadline and todo.status == TodoStatus.SCHEDULED:
                todo.status = TodoStatus.UNSCHEDULED

        # 명시·자동 어느 쪽이든 전이마다 하나 (연결 타이머용)
        if todo.status != old_status:
            collect_event(self.session, TodoStatusChanged(
                owner_id=self.owner_id,
                origin=EventOrigin.TODO,
                todo_id=todo_id,
                status=todo.status,
            ))

        # 필드 반영 후에 dispatch해야 핸들러가 최신 상태를 투영한다
        flush_and_dispatch_events(self.session)

        return todo

    def delete_todo(
            self,
            todo_id: UUID,
            linked_schedule_policy: Optional[LinkedSchedulePolicy] = None,
            linked_timer_policy: Optional[LinkedTimerPolicy] = None,
    ) -> None:
        """
        Todo 삭제

        비즈니스 로직:
        - 연결 투영 Schedule은 클라이언트가 명시한 정책에 따라 처리
          - delete: 투영 삭제 + visibility cleanup
          - unlink: 연결만 해제 — 일반 일정으로 생존
        - 연결 타이머는 linked_timer_policy에 따라 처리 (app/domain/timer/event_handlers.py)
          - delete: 타이머 삭제 + visibility cleanup
          - unlink: 연결만 해제 — 독립 타이머로 생존
        - 정책은 각각 연결 대상이 있을 때만 필수 (서버 기본값 없음)
        - 자식 Todo는 삭제하지 않고 루트로 승격 (parent_id = NULL)
        - 자식의 Schedule은 유지됨
        - 그 후 Todo 삭제

        :param todo_id: Todo ID
        :param linked_schedule_policy: 연결 투영 처리 정책
        :param linked_timer_policy: 연결 타이머 처리 정책
        :raises TodoNotFoundError: Todo를 찾을 수 없는 경우
        :raises LinkedSchedulePolicyRequiredError: 연결 투영이 있는데 정책 누락
        :raises LinkedTimerPolicyRequiredError: 연결 타이머가 있는데 정책 누락
        """
        # update_todo처럼 Todo 행을 먼저 잠근다. 같은 Todo를 쓰는 요청이 앞서 있으면 그 커밋 뒤의 상태로 판단하고,
        # 기다리는 동안 지워졌으면 TodoNotFoundError
        todo = crud.get_todo(self.session, todo_id, self.owner_id, for_update=True)
        if not todo:
            raise TodoNotFoundError()

        # 자식 Todo는 루트로 승격 (parent_id를 NULL로 설정)
        # 자식 Todo와 그에 연결된 Schedule은 삭제되지 않음
        crud.detach_children(self.session, todo_id, self.owner_id)

        # 자식 행 다음에 FOR UPDATE로 올린다. 이 Todo에 연결을 거는 요청(FOR KEY SHARE: 타이머·자식 연결)이 끝나기를
        # 기다렸다가 연결된 것을 읽는다. 자식을 고치는 요청이 이 Todo를 공유 잠금으로 잡아도 교착하지 않도록 자식을 먼저 잡는다
        todo = crud.get_todo(self.session, todo_id, self.owner_id, for_update=True, key_share=False)

        # source_todo_id·todo_id가 ondelete=SET NULL이라 Todo 삭제 flush 후에는
        # 연결 Schedule·타이머를 조회할 수 없다 — 삭제 전에 ID를 스냅샷해 이벤트에 싣는다
        schedules = schedule_crud.get_schedules_by_source_todo_id(self.session, todo_id, self.owner_id)
        if schedules and linked_schedule_policy is None:
            raise LinkedSchedulePolicyRequiredError()
        timers = timer_crud.get_timers_by_todo(self.session, todo_id, self.owner_id)
        collect_event(self.session, TodoDeleted(
            owner_id=self.owner_id,
            origin=EventOrigin.TODO,
            todo_id=todo_id,
            linked_schedule_ids=tuple(s.id for s in schedules),
            policy=linked_schedule_policy,
            linked_timer_ids=tuple(t.id for t in timers),
            linked_timer_policy=linked_timer_policy,
        ))

        # 접근권한 설정 삭제
        visibility_crud.delete_visibility_by_resource(
            self.session, ResourceType.TODO, todo_id
        )

        # Todo 삭제
        crud.delete_todo(self.session, todo)

        flush_and_dispatch_events(self.session)

    def get_todo_tags(self, todo_id: UUID) -> List[Tag]:
        """
        Todo의 태그 조회
        
        :param todo_id: Todo ID
        :return: 태그 리스트
        """
        from app.domain.tag.service import TagService
        tag_service = TagService(self.session, self.current_user)
        return tag_service.get_todo_tags(todo_id)

    def get_todo_stats(self, todo_group_id: Optional[UUID] = None) -> TodoStats:
        """
        Todo 통계 조회. 태그별 수는 어느 태그 그룹의 태그든 센다
        
        :param todo_group_id: 필터링할 할 일 그룹 ID (선택)
        :return: Todo 통계
        """
        # Todo 조회
        result = self.list_todos(todo_group_ids=[todo_group_id] if todo_group_id else None)
        todos = result.todos

        # Todo별 태그 조회
        todo_ids = [t.id for t in todos]
        if not todo_ids:
            return TodoStats(
                todo_group_id=todo_group_id,
                total_count=0,
                by_tag=[],
            )

        tag_rows = crud.get_todo_tag_stats(self.session, todo_ids)

        # 태그별 카운트
        tag_counts: dict[UUID, dict] = {}
        for tag_id, tag_name in tag_rows:
            if tag_id not in tag_counts:
                tag_counts[tag_id] = {"name": tag_name, "count": 0}
            tag_counts[tag_id]["count"] += 1

        by_tag = [
            TagStat(tag_id=tag_id, tag_name=info["name"], count=info["count"])
            for tag_id, info in tag_counts.items()
        ]

        return TodoStats(
            todo_group_id=todo_group_id,
            total_count=len(todos),
            by_tag=by_tag,
        )

    def to_read_dto(
            self,
            todo: Todo,
            include_reason: TodoIncludeReason = TodoIncludeReason.MATCH,
            is_shared: bool = False,
            schedules: Optional[List["ScheduleRead"]] = None,
    ) -> TodoRead:
        """
        Todo를 TodoRead DTO로 변환하고 접근권한 정보를 채웁니다.
        
        연관 Schedule은 외부에서 권한 검증 후 주입받습니다.
        각 도메인 서비스가 독립적으로 권한 검증을 수행하는 구조입니다.
        
        :param todo: Todo 모델
        :param include_reason: 포함 사유 (MATCH/ANCESTOR)
        :param is_shared: 공유된 리소스인지 여부
        :param schedules: 외부에서 권한 검증 후 주입된 Schedule DTO 리스트 (Optional)
        :return: TodoRead DTO (접근권한 정보 포함)
        """
        tags = self.get_todo_tags(todo.id)
        tag_reads = [TagRead.model_validate(tag) for tag in tags]

        # 연관 Schedule은 외부에서 주입받은 것을 사용 (없으면 빈 리스트)
        schedule_reads = schedules if schedules is not None else []

        todo_read = TodoRead(
            id=todo.id,
            title=todo.title,
            description=todo.description,
            deadline=todo.deadline,
            todo_group_id=todo.todo_group_id,
            parent_id=todo.parent_id,
            status=todo.status,
            created_at=todo.created_at,
            tags=tag_reads,
            schedules=schedule_reads,
            include_reason=include_reason,
        )

        # 접근권한 정보 채우기
        todo_read.owner_id = todo.owner_id
        todo_read.is_shared = is_shared

        # 접근권한 레벨 조회
        visibility = visibility_crud.get_visibility_by_resource(
            self.session, ResourceType.TODO, todo.id
        )
        if visibility:
            todo_read.visibility_level = visibility.level

        return todo_read
