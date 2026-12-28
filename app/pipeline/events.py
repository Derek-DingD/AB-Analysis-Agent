import contextlib
import json
import logging
import time
from typing import Dict, Optional

LOGGER = logging.getLogger("ab_analysis.runtime")
if not LOGGER.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(message)s"))
    LOGGER.addHandler(handler)
LOGGER.setLevel(logging.INFO)


def log_event(event: str, trace_id: str, **fields) -> None:
    payload = {
        "event": event,
        "trace_id": trace_id,
        "ts": int(time.time()),
        **fields,
    }
    try:
        LOGGER.info(json.dumps(payload, ensure_ascii=False, sort_keys=True))
    except Exception:
        LOGGER.info(f"{event} trace_id={trace_id} fields={fields}")


@contextlib.contextmanager
def start_span(name: str, trace_id: str, attributes: Optional[Dict[str, object]] = None):
    """
    Optional OpenTelemetry span. Falls back to no-op when OTel is unavailable.
    """
    try:
        from opentelemetry import trace  # type: ignore
    except Exception:
        yield
        return

    tracer = trace.get_tracer("ab_analysis.runtime")
    with tracer.start_as_current_span(name) as span:
        try:
            span.set_attribute("ab_analysis.trace_id", trace_id)
            for key, value in (attributes or {}).items():
                if value is None:
                    continue
                span.set_attribute(str(key), value)
        except Exception:
            pass
        yield
