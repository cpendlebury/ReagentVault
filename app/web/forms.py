"""Shared form parsing helpers for the ReagentVault web UI.

Role: turns raw form strings into the values the services expect, raising
ValueError with a message that can be shown on the form.

Direction of control: web route modules call these helpers before calling a
service.

Known gaps: only the helpers shared by more than one form module live here.
"""

import json


def parse_int(raw, field_name: str, minimum: int | None = None):
    """Parse an optional whole number form field.

    :param raw: raw form value; empty or None means the field was not filled.
    :param field_name: label used in the error message.
    :param minimum: optional smallest accepted value.
    :return: the integer, or None when the field is empty.
    :failure: raises ValueError when the value is not a whole number or is
        below the minimum.
    """
    if raw is None or str(raw).strip() == "":
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{field_name} must be a whole number.") from error
    if minimum is not None and value < minimum:
        raise ValueError(f"{field_name} must be at least {minimum}.")
    return value


def parse_properties(raw):
    """Parse a properties textarea as a JSON object.

    :param raw: textarea text, empty for no properties.
    :return: the parsed dictionary, or None when empty.
    :failure: raises ValueError when the text is not valid JSON or not an
        object.
    """
    cleaned = (raw or "").strip()
    if not cleaned:
        return None
    try:
        value = json.loads(cleaned)
    except json.JSONDecodeError as error:
        raise ValueError(f"Properties must be valid JSON: {error.msg}.") from error
    if not isinstance(value, dict):
        raise ValueError("Properties must be a JSON object.")
    return value
