import threading
import time

import pytest

from botparty_robot.safety import HardwareCommandCancelled, SafetyController, SafetyLatchedError


def test_stop_cancels_running_commands_and_rearm_allows_new_ones() -> None:
    safety = SafetyController()
    permit = safety.issue_permit()
    writes: list[str] = []
    permit.run_guarded(lambda: writes.append("first"))
    safety.stop()
    with pytest.raises(HardwareCommandCancelled):
        permit.run_guarded(lambda: writes.append("second"))
    with pytest.raises(SafetyLatchedError):
        safety.issue_permit()

    safety.rearm()
    safety.issue_permit().ensure_active()
    with pytest.raises(HardwareCommandCancelled):
        permit.ensure_active()
    assert writes == ["first"]


def test_a_write_that_finishes_after_the_stop_is_reported() -> None:
    safety = SafetyController()
    with pytest.raises(HardwareCommandCancelled):
        safety.issue_permit().run_guarded(safety.stop)


def test_only_reset_releases_an_emergency_stop() -> None:
    safety = SafetyController()
    safety.stop(emergency=True)
    safety.stop()
    safety.rearm()
    assert safety.emergency and safety.stopped
    safety.reset()
    assert not safety.emergency and not safety.stopped


def test_waiting_command_wakes_up_at_once() -> None:
    safety = SafetyController()
    permit = safety.issue_permit()
    cancelled = threading.Event()

    def wait() -> None:
        with pytest.raises(HardwareCommandCancelled):
            permit.wait(30)
        cancelled.set()

    worker = threading.Thread(target=wait)
    worker.start()
    time.sleep(0.01)
    safety.stop()
    assert cancelled.wait(timeout=1)
    worker.join(timeout=1)
