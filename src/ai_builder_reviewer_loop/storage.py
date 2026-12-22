"""Atomic JSON storage for task packets.

State is a local JSON file. Saving writes to a temporary file in the same
directory, flushes it to disk, and then replaces the destination with
``os.replace`` so a crash or interruption cannot leave a half-written packet
at the destination path.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Union

from .models import TaskPacket

__all__ = ["save_packet", "load_packet"]

PathLike = Union[str, os.PathLike]


def save_packet(packet: TaskPacket, path: PathLike) -> Path:
    """Atomically save ``packet`` as JSON to ``path``.

    Parent directories are created as needed. Returns the destination path.
    Raises ``TypeError`` if ``packet`` does not provide ``to_dict()`` and
    ``OSError`` if the file cannot be written.
    """
    to_dict = getattr(packet, "to_dict", None)
    if not callable(to_dict):
        raise TypeError(
            "packet must be a TaskPacket with a to_dict() method, "
            f"got {type(packet).__name__}"
        )

    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)

    payload = json.dumps(to_dict(), indent=2, sort_keys=True) + "\n"

    # The temporary file must live in the destination directory so that
    # os.replace() is an atomic rename on the same filesystem.
    fd, tmp_name = tempfile.mkstemp(
        dir=str(destination.parent),
        prefix=f".{destination.name}.",
        suffix=".tmp",
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, destination)
    except BaseException:
        # Never leave a partial temporary file behind on failure.
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise

    return destination


def load_packet(path: PathLike) -> TaskPacket:
    """Load a task packet previously saved with :func:`save_packet`.

    A persisted packet file must contain non-empty string ``id`` and
    ``task`` fields; a missing, blank, or wrong-type ``id`` or ``task``
    raises ``ValueError``. This is stricter than
    ``TaskPacket.from_dict``, whose programmatic draft defaults are
    unchanged: other missing fields may still default for schema
    evolution, while present invalid fields fail validation in the model.

    Raises ``FileNotFoundError`` if ``path`` does not exist and
    ``ValueError`` if the file does not contain a valid task packet.
    """
    source = Path(path)
    try:
        text = source.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise FileNotFoundError(
            f"task packet not found: {source} "
            "(run the init command first, or check the path)"
        ) from None
    except IsADirectoryError:
        raise ValueError(
            f"task packet path is a directory, not a file: {source}"
        ) from None
    except OSError as exc:
        raise OSError(f"could not read task packet {source}: {exc}") from exc

    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"task packet {source} is not valid JSON: {exc.msg} "
            f"(line {exc.lineno}, column {exc.colno})"
        ) from exc

    if not isinstance(data, dict):
        raise ValueError(
            f"task packet {source} must contain a JSON object, "
            f"got {type(data).__name__}"
        )

    # A persisted packet must identify a real task. Without this check an
    # empty or partial file would load as a draft with substituted
    # defaults (a fresh id, an empty task) and look like a valid packet.
    problems = []
    for field in ("id", "task"):
        value = data.get(field)
        if not isinstance(value, str) or not value.strip():
            problems.append(
                f"'{field}' must be a non-empty string, "
                f"got {value!r}"
            )
    if problems:
        raise ValueError(
            f"task packet {source} is missing required field(s): "
            + "; ".join(problems)
        )

    try:
        return TaskPacket.from_dict(data)
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(
            f"task packet {source} has invalid or missing fields: {exc}"
        ) from exc
