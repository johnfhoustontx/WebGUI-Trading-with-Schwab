"""Adds the x-poster watcher check to a Chief of Staff folder (the hub on the server, or the repo).

    python3 install.py ~/cos-hub            add it
    python3 install.py ~/cos-hub --remove   take it out again

Copies ``xwatch.py`` and its test, and changes two lines of ``src/cos_hub/runtime.py``. It writes
nothing unless both lines are exactly as expected. Running it again only refreshes the copies.
"""
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
EDITS = (
    ("from cos_hub.watcher import AlertFeed, AlertWatcher\n",
     "from cos_hub.watcher import AlertFeed, AlertWatcher\nfrom cos_hub.xwatch import attach\n"),
    ("uvicorn.run(create_app(services), host",
     "uvicorn.run(attach(create_app(services), services, cfg.data_dir), host"),
)


def main(argv):
    if not argv or argv[1:] not in ([], ["--remove"]):
        sys.exit(__doc__)
    root, remove = pathlib.Path(argv[0]).expanduser(), bool(argv[1:])
    runtime = root / "src" / "cos_hub" / "runtime.py"
    copies = [(HERE / "xwatch.py", runtime.with_name("xwatch.py")),
              (HERE / "test_xwatch.py", root / "tests" / "hub" / "test_xwatch.py")]
    if not runtime.is_file():
        sys.exit(f"{root} is not a Chief of Staff folder: no src/cos_hub/runtime.py")
    raw = runtime.read_bytes().decode("utf-8")
    crlf = "\r\n" in raw
    text = raw.replace("\r\n", "\n")
    installed = all(new in text for _, new in EDITS)
    if installed == remove:
        for old, new in EDITS:
            a, b = (new, old) if remove else (old, new)
            if text.count(a) != 1:
                sys.exit("runtime.py is not as expected, so nothing was changed. Expected once:\n" + a)
            text = text.replace(a, b)
    if remove:
        runtime.write_bytes((text.replace("\n", "\r\n") if crlf else text).encode("utf-8"))
        for _, target in copies:
            target.unlink(missing_ok=True)
        print("Removed. Restart the hub.")
        return
    # The module first: the hub must never find the import without it.
    for source, target in copies:
        if target.parent.is_dir():
            target.write_bytes(source.read_bytes())
    runtime.write_bytes((text.replace("\n", "\r\n") if crlf else text).encode("utf-8"))
    print("Added. Restart the hub.")


if __name__ == "__main__":
    main(sys.argv[1:])
