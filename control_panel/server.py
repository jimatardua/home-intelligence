"""Flask backend for the control panel -- the only thing that ever holds
`HA_TOKEN` or talks to Home Assistant directly. Binds 127.0.0.1 only;
`ha-proxy` (nginx, --network host) reverse-proxies `/control/api/` to it,
the same way it already proxies to HA itself on 127.0.0.1:8123.

Every route returns a clear JSON error shape on failure rather than a bare
500 -- see ha_client.py's docstring for why HA-unreachable and
HA-returned-an-error are kept distinct.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime

from flask import Flask, jsonify, request

from control_panel import ha_client
from energy_report.archive_loader import LOCAL_TZ
from energy_report.ha_recorder import open_recorder_db
from tire_rotation import rotations as tire_rotations
from control_panel.const import (
    ALEXA_ENTITY,
    CLIMATE_ENTITY,
    COVER_MID_POSITION,
    COVER_POSITION_SERVICE,
    HVAC_MODES,
    MAX_TEMPERATURE,
    MIN_TEMPERATURE,
    RELAXING_MUSIC_COMMAND,
    ROOM_COVERS,
    SPEAKER_ACTIONS,
)

app = Flask(__name__)


def _error_response(err: Exception) -> tuple:
    if isinstance(err, ha_client.HomeAssistantUnreachable):
        return jsonify({"error": "unreachable", "message": str(err)}), 503
    if isinstance(err, ha_client.HomeAssistantError):
        return jsonify({"error": "ha_error", "message": str(err)}), 502
    raise err


@app.route("/control/api/thermostat", methods=["GET"])
def get_thermostat():
    try:
        state = ha_client.get_state(CLIMATE_ENTITY)
    except (ha_client.HomeAssistantUnreachable, ha_client.HomeAssistantError) as err:
        return _error_response(err)
    attrs = state.get("attributes", {})
    return jsonify(
        {
            "mode": state.get("state"),
            "current_temp": attrs.get("current_temperature"),
            "target_temp": attrs.get("temperature"),
        }
    )


@app.route("/control/api/thermostat", methods=["POST"])
def set_thermostat():
    """Accepts `mode` and/or `temperature` -- the +/- buttons only ever
    send `temperature`, the mode buttons only ever send `mode`, but
    either (or both) is valid so a caller isn't forced into two round
    trips to change both at once."""
    body = request.get_json(silent=True) or {}
    mode = body.get("mode")
    temperature = body.get("temperature")

    if mode is None and temperature is None:
        return jsonify({"error": "invalid_request", "message": "mode or temperature is required"}), 400
    if mode is not None and mode not in HVAC_MODES:
        return jsonify({"error": "invalid_request", "message": f"mode must be one of {HVAC_MODES}"}), 400
    if temperature is not None:
        if not isinstance(temperature, (int, float)) or isinstance(temperature, bool):
            return jsonify({"error": "invalid_request", "message": "temperature must be a number"}), 400
        if not (MIN_TEMPERATURE <= temperature <= MAX_TEMPERATURE):
            return (
                jsonify(
                    {
                        "error": "invalid_request",
                        "message": f"temperature must be between {MIN_TEMPERATURE} and {MAX_TEMPERATURE}",
                    }
                ),
                400,
            )

    try:
        if mode is not None:
            ha_client.call_service("climate", "set_hvac_mode", CLIMATE_ENTITY, hvac_mode=mode)
        if temperature is not None:
            ha_client.call_service("climate", "set_temperature", CLIMATE_ENTITY, temperature=temperature)
    except (ha_client.HomeAssistantUnreachable, ha_client.HomeAssistantError) as err:
        return _error_response(err)
    return jsonify({"ok": True})


@app.route("/control/api/blinds/<room>", methods=["POST"])
def set_blinds_position(room: str):
    entities = ROOM_COVERS.get(room)
    if entities is None:
        return jsonify({"error": "invalid_request", "message": f"unknown room {room!r}"}), 400

    body = request.get_json(silent=True) or {}
    position = body.get("position")
    if position not in (0, 50, 100):
        return jsonify({"error": "invalid_request", "message": "position must be 0, 50, or 100"}), 400

    try:
        if position == COVER_MID_POSITION:
            ha_client.call_service("cover", "set_cover_position", entities, position=position)
        else:
            ha_client.call_service("cover", COVER_POSITION_SERVICE[position], entities)
    except (ha_client.HomeAssistantUnreachable, ha_client.HomeAssistantError) as err:
        return _error_response(err)
    return jsonify({"ok": True})


@app.route("/control/api/speaker/<action>", methods=["POST"])
def control_speaker(action: str):
    if action not in SPEAKER_ACTIONS:
        return jsonify({"error": "invalid_request", "message": f"unknown action {action!r}"}), 400

    try:
        if action == "play_relaxing":
            ha_client.call_service(
                "media_player",
                "play_media",
                ALEXA_ENTITY,
                media_content_type="custom",
                media_content_id=RELAXING_MUSIC_COMMAND,
            )
        else:
            ha_client.call_service("media_player", "media_stop", ALEXA_ENTITY)
    except (ha_client.HomeAssistantUnreachable, ha_client.HomeAssistantError) as err:
        return _error_response(err)
    return jsonify({"ok": True})


# Why tire rotations are logged here: this is the dashboards' one backend
# that changes anything, already behind ha-proxy at /control/api/. Unlike
# the routes above it never talks to HA's API -- it reads the recorder DB
# (read-only) for the odometer and writes the rotation log.
TIRE_ROTATION_REFUSED_STATUS = {"unknown_car": 404, "no_odometer": 409, "not_due": 409, "duplicate": 409}


@app.route("/control/api/tire-rotation/<car>", methods=["POST"])
def log_tire_rotation(car: str):
    """The home dashboard's tire button: records the car's current
    odometer as today's rotation. See tire_rotation.rotations.log_rotation_now
    for the checks."""
    conn = None
    try:
        conn = open_recorder_db(tire_rotations.DEFAULT_DB_PATH)  # raises at once if missing
        rotation = tire_rotations.log_rotation_now(
            conn, tire_rotations.DEFAULT_LOG_PATH, car, datetime.now(LOCAL_TZ)
        )
    except tire_rotations.RotationRefused as err:
        return jsonify({"error": err.code, "message": str(err)}), TIRE_ROTATION_REFUSED_STATUS[err.code]
    except tire_rotations.RotationLogError as err:
        return jsonify({"error": "log_error", "message": str(err)}), 500
    except sqlite3.Error as err:
        return jsonify({"error": "recorder_unavailable", "message": str(err)}), 503
    finally:
        if conn is not None:
            conn.close()
    return jsonify({"ok": True, "rotation": rotation.as_dict()})


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8765)
