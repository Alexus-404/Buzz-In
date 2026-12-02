"""Call diagnostics written to Railway logs, without extra database requests."""

from contextlib import contextmanager
from datetime import datetime, timezone
from functools import wraps
from hashlib import sha256
import json
import logging
import os
from time import perf_counter
from uuid import uuid4

from flask import g, has_request_context, request


logger = logging.getLogger("buzz_in.calls")
logger.setLevel(logging.INFO)
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())
logger.propagate = False
PROCESS_STARTED = perf_counter()


def call_event(event, **fields):
    if not has_request_context() or not hasattr(g, "call_diagnostics"):
        return
    context = g.call_diagnostics
    logger.info(json.dumps({
        "event": event,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "call_sid": context["call_sid"],
        "request_id": context["request_id"],
        "pid": os.getpid(),
        "elapsed_ms": round((perf_counter() - context["started"]) * 1000, 3),
        **fields,
    }, sort_keys=True))


def trace_inbound_call(handler):
    @wraps(handler)
    def traced(*args, **kwargs):
        started = perf_counter()
        g.call_diagnostics = {
            "started": started,
            "call_sid": request.form.get("CallSid", ""),
            "request_id": uuid4().hex,
        }
        caller = "".join(filter(str.isdigit, request.form.get("From", "")))
        call_event(
            "call_started",
            caller_suffix=caller[-4:],
            caller_digit_count=len(caller),
            caller_fingerprint=sha256(caller.encode()).hexdigest()[:16] if caller else "",
            twilio_status=request.form.get("CallStatus", ""),
            process_uptime_ms=round((started - PROCESS_STARTED) * 1000, 3),
        )
        try:
            result = handler(*args, **kwargs)
        except Exception as exc:
            call_event("call_failed", error_type=type(exc).__name__)
            raise
        status = result[1] if isinstance(result, tuple) else getattr(result, "status_code", 200)
        # This measures application processing only, not worker queueing,
        # Railway startup, delivery to Twilio, or actual playback of the tones.
        call_event("call_response_ready", http_status=status)
        return result

    return traced


@contextmanager
def timed_firebase(operation):
    started = perf_counter()
    call_event("firebase_started", operation=operation)
    try:
        yield
    except Exception as exc:
        call_event("firebase_failed", operation=operation,
                   duration_ms=round((perf_counter() - started) * 1000, 3),
                   error_type=type(exc).__name__)
        raise
    else:
        call_event("firebase_completed", operation=operation,
                   duration_ms=round((perf_counter() - started) * 1000, 3))
