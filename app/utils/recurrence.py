"""
반복 일정 계산 유틸리티

RRULE 기반으로 반복 일정의 가상 인스턴스를 생성합니다.
"""
import re
from datetime import datetime, timedelta
from typing import List, Optional

from dateutil import parser
from dateutil.rrule import rrulestr


def _split_until(recurrence_rule: str) -> tuple[str, Optional[datetime]]:
    """
    RRULE에서 UNTIL을 떼어 UTC naive 시각으로 돌려준다

    일정 시작 시각이 UTC naive이므로 UNTIL은 UTC로 읽는다: `Z`가 붙은 값은 그 UTC 시각,
    시간대 없는 값은 UTC 시각, 날짜만 있는 값은 그날 00:00 UTC.
    UNTIL을 규칙에 남기면 dateutil이 UTC UNTIL을 거부하고 COUNT와 함께일 때 경고하므로, 펼칠 때 자른다.

    :param recurrence_rule: RRULE 문자열 (앞의 "RRULE:"은 있어도 된다)
    :return: (UNTIL을 뺀 규칙, UNTIL). RRULE 한 줄이 아닌 문자열은 그대로 두고 UNTIL은 None
    :raises ValueError: UNTIL이 날짜가 아니거나 UTC가 아닌 시간대인 경우
    """
    # dateutil이 RRULE 하나로 읽는 모양만 다룬다 (공백 없음, 콜론은 "RRULE:"에만)
    if len(recurrence_rule.split()) != 1 or (
            ":" in recurrence_rule and not recurrence_rule.upper().startswith("RRULE:")
    ):
        return recurrence_rule, None

    prefix, colon, body = recurrence_rule.rpartition(":")
    parts = []
    until = None
    for part in body.split(";"):
        name, _, value = part.partition("=")
        if name.upper() != "UNTIL":
            parts.append(part)
            continue
        until = parser.parse(value.upper())
        if until.tzinfo is not None:
            if until.utcoffset() != timedelta(0):
                raise ValueError("UNTIL must be in UTC")
            until = until.replace(tzinfo=None)
    return prefix + colon + ";".join(parts), until


class RecurrenceCalculator:
    """반복 일정 계산 유틸리티"""

    @staticmethod
    def expand_recurrence(
            start_time: datetime,
            end_time: datetime,
            recurrence_rule: str,
            recurrence_end: Optional[datetime],
            query_start: datetime,
            query_end: datetime,
    ) -> List[tuple[datetime, datetime]]:
        """
        반복 일정을 가상 인스턴스로 확장
        
        :param start_time: 원본 일정 시작 시간
        :param end_time: 원본 일정 종료 시간
        :param recurrence_rule: RRULE 형식의 반복 규칙 (예: "FREQ=WEEKLY;BYDAY=MO")
        :param recurrence_end: 반복 종료일 (None이면 무한 반복)
        :param query_start: 조회 시작 날짜
        :param query_end: 조회 종료 날짜
        :return: [(start_time, end_time), ...] 리스트
        """
        if not recurrence_rule:
            # 반복 일정이 아니면 원본만 반환
            if start_time <= query_end and end_time >= query_start:
                return [(start_time, end_time)]
            return []

        # 일정의 지속 시간 계산
        duration = end_time - start_time

        try:
            rule, until = _split_until(recurrence_rule)
            rrule_obj = rrulestr(
                rule,
                dtstart=start_time,
            )
        except Exception:
            # RRULE 파싱 실패 시 원본만 반환
            if start_time <= query_end and end_time >= query_start:
                return [(start_time, end_time)]
            return []

        # 규칙의 UNTIL과 recurrence_end 중 이른 쪽에서 끝낸다 (기간 조회와 회차 삭제가 recurrence_end를 끝으로 본다).
        # COUNT와 UNTIL은 한 RRULE에 함께 둘 수 없으므로(RFC 5545) 규칙에 넣지 않고 펼칠 때 자른다
        if recurrence_end:
            end = recurrence_end.replace(microsecond=0, tzinfo=None)
            until = end if until is None else min(until, end)

        # 쿼리 범위 내의 인스턴스만 생성
        instances = []
        for instance_start in rrule_obj:
            # 반복 종료 시각이나 조회 범위를 벗어나면 중단
            if (until is not None and instance_start > until) or instance_start > query_end:
                break

            # 조회 범위 이전이면 스킵
            instance_end = instance_start + duration
            if instance_end < query_start:
                continue

            instances.append((instance_start, instance_end))

        return instances

    @staticmethod
    def is_valid_rrule(rrule_str: str) -> bool:
        """
        RRULE 문자열이 유효한지 검증
        
        :param rrule_str: RRULE 형식의 문자열
        :return: 유효하면 True, 아니면 False
        """
        if not rrule_str:
            return False

        # COUNT=0 또는 COUNT가 음수인 경우 검증
        count_match = re.search(r'COUNT=(\d+)', rrule_str.upper())
        if count_match:
            count_value = int(count_match.group(1))
            if count_value <= 0:
                return False

        try:
            # 임시 datetime으로 파싱 테스트
            test_start = datetime(2024, 1, 1, 10, 0, 0)
            rule, _ = _split_until(rrule_str)
            rrulestr(rule, dtstart=test_start)
            return True
        except Exception:
            return False
