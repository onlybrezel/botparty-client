"""WebSocket event names shared with the BotParty server.

The server's contract test reads this file: keep the protocol version and the
"NAME": "event" pairs as plain literals.
"""

WS_PROTOCOL_VERSION = 1

WS_EVENTS: dict[str, str] = {
    "ERROR": "error",
    "ROBOT_CLAIM": "robot:claim",
    "ROBOT_HEARTBEAT": "robot:heartbeat",
    "ROBOT_TELEMETRY": "robot:telemetry",
    "ROBOT_ACTIONS_PULL": "robot:actions:pull",
    "ROBOT_ACTIONS": "robot:actions",
    "CONTROL_COMMAND": "control:command",
    "CONTROL_ACK": "control:ack",
    "CONTROL_EMERGENCY_STOP": "control:emergency-stop",
    "SERVER_SHUTDOWN": "server:shutdown",
}
