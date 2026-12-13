"""The Settings words of each chart pattern, read from its own settings file.

``config/patterns/<name>.toml`` holds a pattern's values in ``[<name>]`` and, in
``[about]``, what Settings -> Configuration shows for each. So a new pattern appears there
because its file does. A file with a mistake is logged and left out: one bad pattern must
not take the Settings page, or the app, down with it.
"""
import logging
import pathlib
import tomllib

log = logging.getLogger(__name__)
CAUTION = ("These values are the test that was fixed before the first result. Changing one "
           "and running again counts as a new trial in the study's log.")


def _read(path, ConfigFile, Section, Field):
    with open(path, "rb") as fh:
        data = tomllib.load(fh)
    table, about = path.stem, data["about"]
    fields = []
    for key in data[table]:
        words = {k: tuple(v) if isinstance(v, list) else v for k, v in about[key].items()}
        if not words["label"]:
            raise ValueError(f"{key} has no label")
        for bound in ("min", "max", "step"):
            if not isinstance(words.get(bound, 0), (int, float)):
                raise ValueError(f"{key}: {bound} is not a number")
        fields.append(Field(f"{table}.{key}", **words))
    return ConfigFile(
        name=f"patterns/{path.name}", title=about["title"], icon="show_chart",
        summary=about["summary"], restart=(), caution=CAUTION,
        sections=(Section(about["title"], "", tuple(fields)),))


def files(folder, ConfigFile, Section, Field):
    """One catalogue entry per pattern file. The classes are ``config_schema``'s, handed
    over because that module is the one that calls this."""
    out = []
    for path in sorted(pathlib.Path(folder).glob("*.toml")):
        try:
            out.append(_read(path, ConfigFile, Section, Field))
        except Exception:  # noqa: BLE001 - see the module's docstring
            log.warning("config/patterns/%s is left out of Settings", path.name, exc_info=True)
    return tuple(out)
