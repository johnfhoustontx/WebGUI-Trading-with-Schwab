"""One question to Claude, on the subscription, with an optional picture.

The same Claude Code CLI run as the briefings' (``services/_claude_cli.py``: the
token travels only in the environment, the API key never reaches the child, and
a run that would bill the key is refused), with two differences. The question
goes in as a stream message, which is how a picture is attached; and there is NO
fall back to the paid API, because a picture has one already: the plain card.

Claude is given no tool at all, so nothing written in a report or a blog entry
can make it do more than answer.
"""
import base64
import json
import os
import tempfile

from repo_paths import ENV_FLAGS
from services import _claude_cli as cli

CliUnusable = cli.CliUnusable


def _paths():
    return (os.path.expanduser(os.environ.get("CLAUDE_CLI_PATH") or cli.DEFAULT_CLI_PATH),
            os.environ.get("CLAUDE_CLI_TOKEN_FILE") or cli.DEFAULT_TOKEN_FILE)


def available():
    """True when this machine may ask Claude and is set up to."""
    if not ENV_FLAGS.get("allow_claude", True):
        return False
    binary, token = _paths()
    return bool(cli._is_executable(binary) and cli._read_token(token))


def ask(system, text, schema, *, model, png=None, timeout=240):
    """The answer as a dict shaped by ``schema``. Raises ``CliUnusable``."""
    binary, token_file = _paths()
    token = cli._read_token(token_file)
    if not token:
        raise CliUnusable("no Claude Code token in the token file")
    content = [{"type": "text", "text": text}]
    if png:
        content.insert(0, {"type": "image", "source": {
            "type": "base64", "media_type": "image/png", "data": base64.b64encode(png).decode("ascii")}})
    line = json.dumps({"type": "user", "message": {"role": "user", "content": content}}) + "\n"
    with tempfile.TemporaryDirectory(prefix="ns-picture-") as cwd:
        system_file = os.path.join(cwd, "system.txt")
        with open(system_file, "w", encoding="utf-8") as f:
            f.write(system)
        argv = [binary, "-p", "--system-prompt-file", system_file, "--setting-sources", "",
                "--strict-mcp-config", "--no-session-persistence", "--permission-mode", "dontAsk",
                "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
                "--model", str(model), "--tools", "", "--json-schema", json.dumps(schema)]
        try:
            proc = cli._default_run(argv, input=line, env=cli._child_env(token), cwd=cwd, timeout=timeout)
        except cli.subprocess.TimeoutExpired as exc:
            raise CliUnusable(f"the CLI run exceeded {timeout}s") from exc
        except OSError as exc:
            raise CliUnusable(f"the CLI could not start ({type(exc).__name__})") from exc
    if proc.returncode != 0:
        raise CliUnusable(f"the CLI exited {proc.returncode}: {(proc.stderr or '')[-300:]}")
    events = cli._events(proc.stdout)
    init = next((e for e in events if e.get("type") == "system" and e.get("subtype") == "init"), {})
    if init.get("apiKeySource") != "none":
        raise CliUnusable(f"the CLI run would bill an API key (apiKeySource={init.get('apiKeySource')!r})")
    result = next((e for e in reversed(events) if e.get("type") == "result"), None)
    if not result or result.get("is_error") or not isinstance(result.get("structured_output"), dict):
        raise CliUnusable("the CLI run returned no usable answer")
    return result["structured_output"]
