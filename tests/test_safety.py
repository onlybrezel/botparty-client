import threading
import time

import pytest

from botparty_robot.safety import HardwareCommandCancelled, SafetyController, SafetyLatchedError


def test_stop_cancels_running_commands_and_rearm_allows_new_ones() -> None:
    safety = SafetyController()
    permit = safety.issue_permit()
    safety.stop()
    with pytest.raises(HardwareCommandCancelled):
        permit.ensure_active()
    with pytest.raises(SafetyLatchedError):
        safety.issue_permit()

    safety.rearm()
    safety.issue_permit().ensure_active()
    with pytest.raises(HardwareCommandCancelled):
        permit.ensure_active()


def test_only_reset_releases_an_emergency_stop() -> None:
    safety = SafetyController()
    safety.stop(emergency=True)
    safety.stop()
    safety.rearm()
    assert safety.emergency
    with pytest.raises(SafetyLatchedError):
        safety.issue_permit()
    safety.reset()
    assert not safety.emergency
    safety.issue_permit()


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
