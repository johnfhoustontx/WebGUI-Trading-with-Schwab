"""Runnable trade domain service (Task #26).

Assembles the shared scaffold with this domain's command handler and its
scheduler. The Symbol page's two reports are on demand: it enqueues a
``deepdive`` or ``deepdive_query`` command with a symbol and the consumer runs
``handlers.handle_command``. The scheduler makes two daily pulls, the watchlist
dividends and the earnings calendar, and refreshes the Symbol Snapshot's
figures and nightly case (``scheduler.py``), gated like every loop by the
environment's ``schedulers`` flag.

``reports_public.handle`` on ``cmd:reports_public`` answers the public site's
Deep Dive and AI Query clicks on a consumer loop of its own, so a visitor's
report never waits behind, or ahead of, the owner's.

Importable without side effects; only starts uvicorn under ``__main__`` on the
``trade`` service port (8213) from ``repo_paths.SERVICE_PORTS``.
"""
import pathlib
import sys

# Repo root on sys.path so ``repo_paths`` + the ``services``/``shared`` packages
# import whether run as a module or as a script (``python services/.../app.py``).
_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from services._scaffold import make_app  # noqa: E402
from services.trade_svc import handlers, reports_public, scheduler  # noqa: E402
from shared import public_reports  # noqa: E402

app = make_app(
    "trade",
    command_handler=handlers.handle_command,
    scheduler=scheduler.loop,
    extra_consumers=((public_reports.STREAM, reports_public.handle),),
)


if __name__ == "__main__":
    import uvicorn

    from repo_paths import SERVICE_PORTS

    uvicorn.run(app, host="127.0.0.1", port=SERVICE_PORTS["trade"])
