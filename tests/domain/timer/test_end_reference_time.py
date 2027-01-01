"""종료 기준 시각 (app/domain/timer/expiry.py end_reference_time)"""
from datetime import datetime, timedelta

import pytest

from app.core.constants import TimerStatus
from app.domain.timer.expiry import end_reference_time, expired_fields
from app.domain.timer.model import TimerSession

STARTED = datetime(2027, 1, 1, 12, 0, 0, 123456)
PAUSED = STARTED + timedelta(minutes=5)
SECOND = timedelta(seconds=1)


def _timer(status: TimerStatus, elapsed: int = 0, **values) -> TimerSession:
    return TimerSession(
        owner_id="user-a", status=status.value, allocated_duration=1500, elapsed_time=elapsed, pause_history=[],
        **{"started_at": STARTED, **values},
    )


@pytest.mark.parametrize("elapsed,remaining", [(0, 1500), (600, 900), (1499, 1)])
def test_실행_중이면_시작한_때에_남은_시간을_더한_시각이다(elapsed, remaining):
    assert end_reference_time(_timer(TimerStatus.RUNNING, elapsed)) == STARTED + timedelta(seconds=remaining)


def test_만료로_멈췄으면_만료된_시각이다():
    assert end_reference_time(_timer(TimerStatus.PAUSED, 1500, paused_at=PAUSED)) == PAUSED


@pytest.mark.parametrize("timer", [
    None,
    _timer(TimerStatus.PAUSED, 1499, paused_at=PAUSED),
    _timer(TimerStatus.COMPLETED, 1500, paused_at=PAUSED, ended_at=PAUSED),
    _timer(TimerStatus.CANCELLED, 1500, paused_at=PAUSED, ended_at=PAUSED),
    _timer(TimerStatus.RUNNING, started_at=None),
])
def test_사용자가_멈췄거나_끝났거나_없는_타이머에는_없다(timer):
    assert end_reference_time(timer) is None


@pytest.mark.parametrize("elapsed", [0, 600])
def test_만료_판정과_같은_시각이고_만료를_확정해도_바뀌지_않는다(elapsed):
    timer = _timer(TimerStatus.RUNNING, elapsed)
    ends_at = end_reference_time(timer)

    assert expired_fields(timer, ends_at - timedelta(microseconds=1)) is None
    for name, value in expired_fields(timer, ends_at + 90 * SECOND).items():
        setattr(timer, name, value)

    assert timer.status == TimerStatus.PAUSED.value
    assert end_reference_time(timer) == ends_at
