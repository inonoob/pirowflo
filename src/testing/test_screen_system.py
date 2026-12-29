import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCREEN = os.path.join(HERE, "..", "adapters", "screen")
sys.path.insert(0, SCREEN)

import hardware  # noqa: E402
import system  # noqa: E402


def test_parse_supervisor_processes():
    processes = [
        {"name": "other", "statename": "RUNNING"},
        {"name": "pirowflo_S4_Monitor_Bluetooth_only", "statename": "STOPPED"},
    ]
    assert system.parse_supervisor_processes(processes) == (None, "STOPPED")

    processes.append({"name": "pirowflo_FTMS_Rower_AntPlus_only", "statename": "BACKOFF"})
    assert system.parse_supervisor_processes(processes) == (
        "pirowflo_FTMS_Rower_AntPlus_only", "BACKOFF")

    processes.append({"name": "pirowflo_SR_SmartRow_Bluetooth_only", "statename": "RUNNING"})
    assert system.parse_supervisor_processes(processes) == (
        "pirowflo_SR_SmartRow_Bluetooth_only", "RUNNING")


def test_refresh_supervisor_uses_xmlrpc(monkeypatch):
    class RPC:
        class Supervisor:
            @staticmethod
            def getAllProcessInfo():
                return [{"name": "pirowflo_S4_Monitor_Bluetooth_only",
                         "statename": "RUNNING"}]

        supervisor = Supervisor()

    called = []

    def fake_supervisor(timeout):
        called.append(timeout)
        return RPC()

    monkeypatch.setattr(system, "supervisor", fake_supervisor)
    status = system.SystemStatus()
    status.refresh_supervisor()

    assert called == [10]
    assert status.program == "pirowflo_S4_Monitor_Bluetooth_only"
    assert status.state == "RUNNING"


def test_one_event_per_press():
    levels, events = {5: 1, 6: 1}, hardware.new_event_queue()
    buttons = hardware.Buttons(levels.get, {5: "key1", 6: "up"}, events)

    def look(*key1):
        for levels[5] in key1:
            buttons.look()
        return [events.get_nowait() for _ in range(events.qsize())]

    assert look(1, 1) == []
    assert look(0, 0, 0, 0) == ["key1"]     # held: once
    assert look(1, 0, 0) == []              # bounces on release
    assert look(1, 1, 0) == ["key1"]
    levels[6] = 0
    assert look(0) == ["up"]
