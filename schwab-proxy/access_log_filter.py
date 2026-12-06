"""Which of uvicorn's access lines the proxy keeps (audit IO-09, 2026-12-05).

Every request the proxy answered was one journal line: 132,000 lines and 29 MB
on a Friday, 85% of the journal, a sixth of it ``/health``. The lines worth
keeping are the ones that went WRONG: a 429 from Schwab passed on, a 401, a 5xx.
Those are what the docs send you to the access log for, before moving a slot.

``config/marketdata.toml [access_log] successes`` (read per line, so an edit
applies without a restart) puts every line back: true logs every request, as
before.

uvicorn hands each access record its fields as ``args``:
``(client, method, path, http_version, status_code)``. A record of any other
shape is kept, so a uvicorn change can only make the log longer, never hide a
failure.
"""
import logging

from shared import marketdata_config


def _status(record):
    args = record.args
    if isinstance(args, tuple) and len(args) == 5 and isinstance(args[4], int):
        return args[4]
    return None


class AccessLogFilter(logging.Filter):
    """Drop a 2xx access line unless ``[access_log] successes`` is on."""

    def filter(self, record):
        status = _status(record)
        if status is None or not 200 <= status < 300:
            return True
        return bool(marketdata_config.section("access_log").get("successes"))


def install(logger_name="uvicorn.access"):
    """Put the filter on uvicorn's access logger, once. It survives the
    ``dictConfig`` ``uvicorn.run`` applies (a logger's filters are kept)."""
    lg = logging.getLogger(logger_name)
    if not any(isinstance(f, AccessLogFilter) for f in lg.filters):
        lg.addFilter(AccessLogFilter())
    return lg
