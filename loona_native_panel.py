"""Adapt the native status client to the panel's operation API."""

from dataclasses import asdict
from datetime import datetime
from threading import Lock
from time import monotonic
from uuid import uuid4

from loona_status import read_status


class NativePanel:
    def __init__(self, host, fingerprint, profile, tls):
        self.host = host
        self.fingerprint = fingerprint
        self.profile = profile
        self.tls = tls
        self.read_lock = Lock()
        self.sample = None
        self.operations = {}

    def status(self):
        sample = self.sample
        readings = None
        if sample:
            readings, measured = sample
            readings = {**readings, "age_seconds": monotonic() - measured}
        busy = self.read_lock.locked()
        return {"phase": "reading" if busy else "idle", "mode": readings["mode"] if readings else None,
                "posture": None, "drive_state": "unknown", "busy": busy,
                "readings": readings, "media": None, "events": []}

    def submit(self, action, _parameters):
        if action != "read-state":
            raise ValueError("This connection supports status reads only.")
        if not self.read_lock.acquire(blocking=False):
            raise ValueError("A status read is already in progress.")
        try:
            identifier = str(uuid4())
            created = datetime.now().astimezone()
            try:
                status = read_status(self.host, self.fingerprint, self.profile, **self.tls)
                self.sample = ({**asdict(status), "volume": None, "posture": None,
                                "time": datetime.now().astimezone()}, monotonic())
                state, detail = "completed", None
            except (OSError, ValueError):
                state, detail = "failed", "Status read failed. Check the robot connection and local TLS configuration."
            operation = {"id": identifier, "action": action, "state": state, "detail": detail,
                         "created_at": created, "updated_at": datetime.now().astimezone()}
            if len(self.operations) >= 32:
                self.operations.pop(next(iter(self.operations)))
            self.operations[identifier] = operation
            return operation
        finally:
            self.read_lock.release()

    def operation(self, identifier):
        return self.operations.get(str(identifier))

    def get_media(self, _peer):
        return None

    def close(self):
        pass
