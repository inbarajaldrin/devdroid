"""Durable recipient identity, independent of input acceptance."""
import json
import os
import tempfile
from pathlib import Path


def record(agent, identity):
    filename = os.environ.get("ASK_ASSIGNMENT_FILE")
    if not filename or not identity:
        return
    destination = Path(filename)
    if not destination.is_absolute():
        raise ValueError("ASK_ASSIGNMENT_FILE must be absolute")
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=destination.parent, prefix=".assignment-")
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump({"agent": agent, "id": identity}, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, destination)
        directory = os.open(destination.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
