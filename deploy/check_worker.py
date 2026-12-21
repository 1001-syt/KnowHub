import socket

from app.jobs.worker import app

names = [f"{q}@{socket.gethostname()}" for q in ("answers", "documents")]
answers = app.control.ping(destination=names, timeout=3)
if {key for response in answers for key in response} != set(names):
    raise SystemExit(1)
