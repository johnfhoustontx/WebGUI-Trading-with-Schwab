"""Tests for the shared notify channel/gate/config helper.

These pin the domain-agnostic pieces lifted out of
services/options_svc/push_notify.py: config resolution (DEFAULTS < file < env),
the three best-effort channel senders, and the market-hours gate.
"""
import json

from shared.notify import channels as ch


def test_load_config_reads_file(tmp_path, monkeypatch):
    p = tmp_path / "notifications.json"
    p.write_text(json.dumps({
        "enabled": True, "min_score": 20,
        "telegram": {"bot_token": "T", "chat_id": 5},
        "discord": {"webhook_url": "https://d"},
        "sms": {"fi_number": "5551234567", "smtp_user": "u@gmail.com",
                "smtp_app_password": "pw"},
    }))
    monkeypatch.setattr(ch, "_CONFIG_PATH", p)
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    cfg = ch.load_config()
    assert cfg["min_score"] == 20
    assert cfg["telegram"]["bot_token"] == "T"
    assert cfg["sms"]["fi_number"] == "5551234567"


def test_load_config_path_arg_overrides_module_global(tmp_path, monkeypatch):
    p = tmp_path / "explicit.json"
    p.write_text(json.dumps({"telegram": {"bot_token": "VIA_ARG", "chat_id": 9}}))
    monkeypatch.setattr(ch, "_CONFIG_PATH", tmp_path / "nope.json")
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    cfg = ch.load_config(p)
    assert cfg["telegram"]["bot_token"] == "VIA_ARG"


def test_env_overrides_file(tmp_path, monkeypatch):
    p = tmp_path / "notifications.json"
    p.write_text(json.dumps({"telegram": {"bot_token": "FILE", "chat_id": 1}}))
    monkeypatch.setattr(ch, "_CONFIG_PATH", p)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "ENV")
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://envhook")
    cfg = ch.load_config()
    assert cfg["telegram"]["bot_token"] == "ENV"
    assert cfg["discord"]["webhook_url"] == "https://envhook"


def test_missing_file_returns_disabled_defaults(tmp_path, monkeypatch):
    monkeypatch.setattr(ch, "_CONFIG_PATH", tmp_path / "nope.json")
    for k in ("TELEGRAM_BOT_TOKEN", "DISCORD_WEBHOOK_URL", "FI_SMS_NUMBER"):
        monkeypatch.delenv(k, raising=False)
    # This test is about what the FILE (here, its absence) resolves to, not about
    # what this environment permits. Under pytest `allow_notifications` is forced
    # False, which would zero the master switch; opt in so the default is visible.
    monkeypatch.setitem(ch.ENV_FLAGS, "allow_notifications", True)
    cfg = ch.load_config()
    assert cfg["telegram"]["bot_token"] == ""
    assert cfg["enabled"] is True  # default-on; channels self-gate on creds


def test_send_telegram_noop_without_creds(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("should not post without creds")
    monkeypatch.setattr(ch.requests, "post", boom)
    ch.send_telegram("", 0, "hi")     # no token/chat → silent no-op
    ch.send_telegram("T", 0, "hi")    # no chat_id → silent no-op


def test_send_telegram_posts_to_bot_api(monkeypatch):
    calls = {}
    monkeypatch.setattr(ch.requests, "post",
                        lambda url, **kw: calls.update(url=url, json=kw.get("json")))
    ch.send_telegram("TOK", 42, "hello")
    assert calls["url"].endswith("/botTOK/sendMessage")
    assert calls["json"]["chat_id"] == 42 and calls["json"]["parse_mode"] == "HTML"


def test_send_telegram_document_posts_multipart(monkeypatch):
    calls = []
    monkeypatch.setattr(ch.requests, "post",
                        lambda url, **kw: calls.append((url, kw)))
    ch.send_telegram_document("TOK", 42, "b.html", b"<html>hi</html>", "cap")
    url, kw = calls[0]
    assert url == "https://api.telegram.org/botTOK/sendDocument"
    assert kw["data"] == {"chat_id": 42, "caption": "cap"}
    assert kw["files"]["document"] == ("b.html", b"<html>hi</html>", "text/html")
    # plain-text caption: no parse_mode, so nothing needs HTML-escaping
    assert "parse_mode" not in kw["data"]


def test_send_telegram_document_noop_without_creds(monkeypatch):
    calls = []
    monkeypatch.setattr(ch.requests, "post", lambda *a, **k: calls.append(a))
    ch.send_telegram_document("", 42, "b.html", b"x")
    ch.send_telegram_document("TOK", None, "b.html", b"x")
    assert calls == []


def test_send_telegram_document_noop_without_content(monkeypatch):
    # requests skips a None file part rather than raising, so posting anyway would
    # send a document-less request that 400s silently (this layer ignores status).
    calls = []
    monkeypatch.setattr(ch.requests, "post", lambda *a, **k: calls.append(a))
    ch.send_telegram_document("TOK", 42, "b.html", None)
    ch.send_telegram_document("TOK", 42, "b.html", b"")
    assert calls == []


def test_send_telegram_document_swallows_errors(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("network down")
    monkeypatch.setattr(ch.requests, "post", boom)
    ch.send_telegram_document("TOK", 42, "b.html", b"x")   # must not raise


def test_send_telegram_document_truncates_caption(monkeypatch):
    calls = []
    monkeypatch.setattr(ch.requests, "post",
                        lambda url, **kw: calls.append(kw))
    ch.send_telegram_document("TOK", 42, "b.html", b"x", "z" * 2000)
    assert len(calls[0]["data"]["caption"]) == 1024


def test_send_telegram_photo_posts_multipart(monkeypatch):
    calls = []
    monkeypatch.setattr(ch.requests, "post",
                        lambda url, **kw: calls.append((url, kw)))
    ch.send_telegram_photo("TOK", 42, "b.png", b"\x89PNG-bytes", "cap")
    url, kw = calls[0]
    assert url == "https://api.telegram.org/botTOK/sendPhoto"
    assert kw["data"] == {"chat_id": 42, "caption": "cap"}
    assert kw["files"]["photo"] == ("b.png", b"\x89PNG-bytes", "image/png")
    assert "parse_mode" not in kw["data"]


def test_send_telegram_photo_noop_without_creds(monkeypatch):
    calls = []
    monkeypatch.setattr(ch.requests, "post", lambda *a, **k: calls.append(a))
    ch.send_telegram_photo("", 42, "b.png", b"x")
    ch.send_telegram_photo("TOK", None, "b.png", b"x")
    assert calls == []


def test_send_telegram_photo_noop_without_content(monkeypatch):
    calls = []
    monkeypatch.setattr(ch.requests, "post", lambda *a, **k: calls.append(a))
    ch.send_telegram_photo("TOK", 42, "b.png", None)
    ch.send_telegram_photo("TOK", 42, "b.png", b"")
    assert calls == []


def test_send_telegram_photo_swallows_errors(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("network down")
    monkeypatch.setattr(ch.requests, "post", boom)
    ch.send_telegram_photo("TOK", 42, "b.png", b"x")   # must not raise


def test_send_telegram_photo_truncates_caption(monkeypatch):
    calls = []
    monkeypatch.setattr(ch.requests, "post", lambda url, **kw: calls.append(kw))
    ch.send_telegram_photo("TOK", 42, "b.png", b"x", "z" * 2000)
    assert len(calls[0]["data"]["caption"]) == 1024


def test_send_telegram_photo_logs_rejected_status(monkeypatch, caplog):
    monkeypatch.setattr(ch.requests, "post",
                        lambda *a, **k: _Resp(400, '{"description":"PHOTO_INVALID"}'))
    with caplog.at_level("WARNING"):
        ch.send_telegram_photo("TOK", 42, "b.png", b"x", "cap")
    assert "Telegram photo rejected: HTTP 400" in caplog.text
    assert "PHOTO_INVALID" in caplog.text


def test_send_discord_noop_without_url(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("should not post without webhook")
    monkeypatch.setattr(ch.requests, "post", boom)
    ch.send_discord("", {"title": "x"})   # no url → silent no-op


def test_send_discord_posts_embed(monkeypatch):
    calls = {}
    monkeypatch.setattr(ch.requests, "post",
                        lambda url, **kw: calls.update(url=url, json=kw.get("json")))
    ch.send_discord("https://hook", {"title": "x"})
    assert calls["url"] == "https://hook"
    assert calls["json"]["embeds"] == [{"title": "x"}]


def test_send_discord_file_posts_multipart(monkeypatch):
    calls = []
    monkeypatch.setattr(ch.requests, "post",
                        lambda url, **kw: calls.append((url, kw)))
    ch.send_discord_file("https://hook", "b.html", b"<html>hi</html>", "cap")
    url, kw = calls[0]
    assert url == "https://hook"
    assert json.loads(kw["data"]["payload_json"]) == {"content": "cap"}
    assert kw["files"]["files[0]"] == ("b.html", b"<html>hi</html>", "text/html")


def test_send_discord_file_honors_content_type(monkeypatch):
    """The briefing now uploads a PNG; Discord must be told so it renders inline
    instead of treating the bytes as a text/html attachment."""
    calls = []
    monkeypatch.setattr(ch.requests, "post",
                        lambda url, **kw: calls.append(kw))
    ch.send_discord_file("https://hook", "b.png", b"\x89PNG", "cap",
                         content_type="image/png")
    assert calls[0]["files"]["files[0]"] == ("b.png", b"\x89PNG", "image/png")


def test_send_discord_file_content_type_defaults_to_html(monkeypatch):
    """Back-compatible: existing callers that pass no content_type are unchanged."""
    calls = []
    monkeypatch.setattr(ch.requests, "post",
                        lambda url, **kw: calls.append(kw))
    ch.send_discord_file("https://hook", "b.html", b"<html/>")
    assert calls[0]["files"]["files[0]"][2] == "text/html"


def test_send_discord_file_noop_without_webhook(monkeypatch):
    calls = []
    monkeypatch.setattr(ch.requests, "post", lambda *a, **k: calls.append(a))
    ch.send_discord_file("", "b.html", b"x")
    assert calls == []


def test_send_discord_file_noop_without_content(monkeypatch):
    calls = []
    monkeypatch.setattr(ch.requests, "post", lambda *a, **k: calls.append(a))
    ch.send_discord_file("https://hook", "b.html", None)
    ch.send_discord_file("https://hook", "b.html", b"")
    assert calls == []


def test_send_discord_file_swallows_errors(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("429")
    monkeypatch.setattr(ch.requests, "post", boom)
    ch.send_discord_file("https://hook", "b.html", b"x")   # must not raise


def test_send_discord_file_truncates_caption(monkeypatch):
    calls = []
    monkeypatch.setattr(ch.requests, "post",
                        lambda url, **kw: calls.append(kw))
    ch.send_discord_file("https://hook", "b.html", b"x", "z" * 3000)
    content = json.loads(calls[0]["data"]["payload_json"])["content"]
    assert len(content) == 2000


def test_send_sms_noop_without_creds(monkeypatch):
    class Boom:
        def __init__(self, *a, **k):
            raise AssertionError("should not connect without creds")
    monkeypatch.setattr(ch.smtplib, "SMTP", Boom)
    ch.send_sms("", "u", "p", "body")            # no fi_number
    ch.send_sms("555", "", "p", "body")          # no smtp_user
    ch.send_sms("555", "u", "", "body")          # no password


def test_send_sms_emails_fi_gateway(monkeypatch):
    sent = {}

    class FakeSMTP:
        def __init__(self, host, port, timeout=None): sent["host"] = host
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def starttls(self): sent["tls"] = True
        def login(self, u, p): sent["login"] = (u, p)
        def send_message(self, msg): sent["to"] = msg["To"]; sent["body"] = msg.get_payload()

    monkeypatch.setattr(ch.smtplib, "SMTP", FakeSMTP)
    ch.send_sms("5551234567", "u@gmail.com", "pw", "2 new signals")
    assert sent["to"] == "5551234567@msg.fi.google.com"
    assert sent["login"] == ("u@gmail.com", "pw")
    assert "2 new signals" in sent["body"]


def test_senders_never_raise(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("net")
    monkeypatch.setattr(ch.requests, "post", boom)
    ch.send_telegram("T", 1, "x")   # no exception
    ch.send_discord("https://h", {})

    class BoomSMTP:
        def __init__(self, *a, **k):
            raise RuntimeError("net")
    monkeypatch.setattr(ch.smtplib, "SMTP", BoomSMTP)
    ch.send_sms("555", "u", "p", "body")  # no exception


def test_market_hours_gate_is_bool():
    assert isinstance(ch._in_market_hours(), bool)


def test_today_ct_is_iso_date():
    d = ch._today_ct()
    assert isinstance(d, str) and len(d) == 10 and d[4] == "-"


def test_defaults_include_gamma_briefing_block(tmp_path, monkeypatch):
    p = tmp_path / "notifications.json"
    p.write_text(json.dumps({"telegram": {"bot_token": "T", "chat_id": 1}}))
    monkeypatch.setattr(ch, "_CONFIG_PATH", p)
    monkeypatch.delenv("GAMMA_BRIEFING_WEBHOOK_URL", raising=False)
    cfg = ch.load_config()
    gb = cfg["gamma_briefing"]
    # Ships OFF (opt-in). With it on and no dedicated webhook, an install that has
    # only configured the SIGNAL webhook would start dropping four HTML attachments
    # a day into the signal channel without anyone asking for it.
    assert gb["enabled"] is False
    assert gb["slots"] == ["premarket", "open", "midday", "close"]
    assert gb["webhook_url"] == ""


def test_gamma_briefing_file_values_override_defaults(tmp_path, monkeypatch):
    p = tmp_path / "notifications.json"
    p.write_text(json.dumps({"gamma_briefing": {"enabled": False,
                                                "webhook_url": "https://hook"}}))
    monkeypatch.setattr(ch, "_CONFIG_PATH", p)
    # This asserts the FILE value wins, so a real GAMMA_BRIEFING_WEBHOOK_URL in the
    # developer's environment (the override's whole purpose) would otherwise fail it.
    monkeypatch.delenv("GAMMA_BRIEFING_WEBHOOK_URL", raising=False)
    cfg = ch.load_config()
    assert cfg["gamma_briefing"]["enabled"] is False
    assert cfg["gamma_briefing"]["webhook_url"] == "https://hook"
    # unspecified key still falls back to the default (deep merge, not replace)
    assert cfg["gamma_briefing"]["slots"] == ["premarket", "open", "midday", "close"]


def test_gamma_briefing_webhook_env_overrides_file(tmp_path, monkeypatch):
    # A Discord webhook URL embeds its token, so it gets the same env escape hatch
    # every other secret here has. enabled/slots stay file-only (not secrets).
    p = tmp_path / "notifications.json"
    p.write_text(json.dumps({"gamma_briefing": {"webhook_url": "https://file"}}))
    monkeypatch.setattr(ch, "_CONFIG_PATH", p)
    monkeypatch.setenv("GAMMA_BRIEFING_WEBHOOK_URL", "https://env")
    cfg = ch.load_config()
    assert cfg["gamma_briefing"]["webhook_url"] == "https://env"


def test_default_lists_are_copied_not_shared(tmp_path, monkeypatch):
    # _deep_merge copies nested dicts; nested LISTS must be copied too, or a
    # consumer filtering slots in place poisons _DEFAULTS for the whole process.
    monkeypatch.setattr(ch, "_CONFIG_PATH", tmp_path / "nope.json")
    first = ch.load_config()["gamma_briefing"]["slots"]
    assert first is not ch._DEFAULTS["gamma_briefing"]["slots"]
    first.remove("open")
    second = ch.load_config()["gamma_briefing"]["slots"]
    assert second is not first
    assert second == ["premarket", "open", "midday", "close"]


def test_public_names_reexported_from_package():
    from shared.notify import (load_config, send_telegram, send_discord,
                               send_sms, _in_market_hours, _today_ct)
    assert load_config is ch.load_config
    assert send_telegram is ch.send_telegram
    assert _in_market_hours is ch._in_market_hours
    assert _today_ct is ch._today_ct


def test_package_reexports_file_senders():
    import shared.notify as sn
    assert sn.send_telegram_document is ch.send_telegram_document
    assert sn.send_discord_file is ch.send_discord_file
    assert sn.send_telegram_photo is ch.send_telegram_photo
    assert "send_telegram_photo" in sn.__all__


class _Resp:
    def __init__(self, status_code, text=""):
        self.status_code, self.text = status_code, text


def test_file_senders_log_rejected_status(monkeypatch, caplog):
    """requests does NOT raise on 4xx, so an API rejection would otherwise return
    normally and vanish -- the file never arrives and nothing says why."""
    monkeypatch.setattr(ch.requests, "post",
                        lambda *a, **k: _Resp(400, '{"description":"chat not found"}'))
    with caplog.at_level("WARNING"):
        ch.send_telegram_document("TOK", 42, "b.html", b"x", "cap")
        ch.send_discord_file("https://hook", "b.html", b"x", "cap")
    text = caplog.text
    assert "Telegram document rejected: HTTP 400" in text
    assert "chat not found" in text
    assert "Discord file rejected: HTTP 400" in text


def test_file_senders_quiet_on_success(monkeypatch, caplog):
    monkeypatch.setattr(ch.requests, "post", lambda *a, **k: _Resp(200, "ok"))
    with caplog.at_level("WARNING"):
        ch.send_telegram_document("TOK", 42, "b.html", b"x")
        ch.send_discord_file("https://hook", "b.html", b"x")
    assert caplog.text == ""


def test_log_http_never_raises_on_odd_response(monkeypatch):
    ch._log_http("X", None)          # no attributes at all
    ch._log_http("X", object())      # no status_code


# ── per-category routing resolvers ───────────────────────────────────────────
# Precedence is route -> legacy key -> global. The LEGACY step is the
# back-compat guarantee: an install that never edits its config must keep
# hitting exactly the webhooks/chats it hits today.


def test_discord_target_prefers_route_over_legacy_and_global():
    cfg = {"routes": {"flow_uoa": {"discord": "ROUTE"}},
           "discord": {"flow_uoa_webhook_url": "LEGACY", "webhook_url": "GLOBAL"}}
    assert ch.discord_target(cfg, "flow_uoa") == "ROUTE"


def test_discord_target_falls_back_to_legacy_key():
    cfg = {"discord": {"flow_uoa_webhook_url": "LEGACY", "webhook_url": "GLOBAL"}}
    assert ch.discord_target(cfg, "flow_uoa") == "LEGACY"


def test_discord_target_falls_back_to_global():
    cfg = {"discord": {"webhook_url": "GLOBAL"}}
    assert ch.discord_target(cfg, "signals") == "GLOBAL"
    assert ch.discord_target(cfg, "eod_summary") == "GLOBAL"


def test_discord_target_treats_blank_as_unset():
    # The config template ships blank placeholders for all 9 categories; they must
    # never shadow the global.
    cfg = {"routes": {"signals": {"discord": ""}}, "discord": {"webhook_url": "GLOBAL"}}
    assert ch.discord_target(cfg, "signals") == "GLOBAL"


def test_discord_target_gamma_briefing_legacy_lives_in_its_own_block():
    cfg = {"gamma_briefing": {"webhook_url": "GB"}, "discord": {"webhook_url": "GLOBAL"}}
    assert ch.discord_target(cfg, "gamma_briefing") == "GB"


def test_discord_target_unknown_category_uses_global():
    assert ch.discord_target({"discord": {"webhook_url": "G"}}, "nope") == "G"


def test_discord_target_missing_everything_is_empty_string():
    # "" not None -- send_discord already no-ops on a falsy webhook.
    assert ch.discord_target({}, "signals") == ""


def test_discord_target_survives_malformed_config():
    """A hand-edited config must degrade to the global / "", never raise."""
    assert ch.discord_target(None, "signals") == ""
    assert ch.discord_target({"routes": "nope"}, "signals") == ""
    assert ch.discord_target({"routes": {"signals": "nope"},
                              "discord": {"webhook_url": "G"}}, "signals") == "G"
    assert ch.discord_target({"discord": "nope"}, "signals") == ""
    assert ch.discord_target({"gamma_briefing": "nope"}, "gamma_briefing") == ""


def test_telegram_target_prefers_route_chat_id():
    cfg = {"routes": {"eod_summary": {"telegram_chat_id": 42}},
           "telegram": {"bot_token": "BOT", "chat_id": 7}}
    assert ch.telegram_target(cfg, "eod_summary") == ("BOT", 42)


def test_telegram_target_falls_back_to_global_chat():
    cfg = {"telegram": {"bot_token": "BOT", "chat_id": 7}}
    assert ch.telegram_target(cfg, "signals") == ("BOT", 7)


def test_telegram_target_treats_zero_and_blank_as_unset():
    cfg = {"routes": {"signals": {"telegram_chat_id": 0}},
           "telegram": {"bot_token": "BOT", "chat_id": 7}}
    assert ch.telegram_target(cfg, "signals") == ("BOT", 7)
    cfg["routes"]["signals"]["telegram_chat_id"] = ""
    assert ch.telegram_target(cfg, "signals") == ("BOT", 7)


def test_telegram_target_bot_token_is_always_global():
    cfg = {"routes": {"signals": {"telegram_chat_id": 42}},
           "telegram": {"bot_token": "BOT", "chat_id": 7}}
    assert ch.telegram_target(cfg, "signals")[0] == "BOT"


def test_telegram_target_survives_malformed_config():
    assert ch.telegram_target(None, "signals") == ("", "")
    assert ch.telegram_target({}, "signals") == ("", "")
    assert ch.telegram_target({"telegram": "nope"}, "signals") == ("", "")


def test_route_categories_cover_every_notification_category():
    assert set(ch.ROUTE_CATEGORIES) == {
        "signals", "flow_uoa", "flow_crossover", "flow_gamma_flip", "flow_hiro",
        "action_alert", "eod_summary", "gamma_briefing", "market_snapshot",
        "market_state", "trade_idea",
        "system",          # server alerts (system_alert.py), added 2026-10-03
        "x_feed",          # X accounts' live posts (xfeed_svc/discord.py), added 2026-11-24
        "portfolio_stop",  # a Schwab option trade near its stop (portfolio_svc), added 2026-11-29
        "portfolio_progress",  # a Schwab option trade's progress changed, added 2026-11-29
        "portfolio_digest",  # the scheduled summary of those trades, added 2026-11-29
        "portfolio_event",  # earnings / dividend / assignment ahead, added 2026-11-29
    }
    # Every legacy key belongs to a real category (no typo'd orphans).
    assert set(ch._LEGACY_DISCORD_KEYS) <= set(ch.ROUTE_CATEGORIES)


def test_defaults_routes_is_empty(tmp_path, monkeypatch):
    """Deliberately EMPTY: pre-populating the 9 categories would make an absent
    category indistinguishable from a blank one."""
    monkeypatch.setattr(ch, "_CONFIG_PATH", tmp_path / "nope.json")
    assert ch.load_config()["routes"] == {}


def test_env_suppression_disables_every_channel(tmp_path, monkeypatch):
    """In a suppressed environment NO channel may be enabled — including
    x, whose gate is independent of the master `enabled` switch and which
    posts PUBLICLY. Walks the whole config so a channel added later is covered."""
    cfg_file = tmp_path / "notifications.json"
    cfg_file.write_text(json.dumps({
        "enabled": True,
        "telegram": {"bot_token": "t", "chat_id": 1},
        "discord": {"webhook_url": "https://example.invalid/hook"},
        "x": {"enabled": True, "dry_run": False},
        "market_snapshot": {"enabled": True},
    }), encoding="utf-8")
    monkeypatch.setitem(ch.ENV_FLAGS, "allow_notifications", False)

    cfg = ch.load_config(cfg_file)

    def enabled_flags(node):
        for k, v in (node or {}).items():
            if k == "enabled":
                yield v
            elif isinstance(v, dict):
                yield from enabled_flags(v)

    assert list(enabled_flags(cfg)), "sanity: the walk found no enabled keys"
    assert not any(enabled_flags(cfg))


def test_env_permissive_leaves_config_untouched(tmp_path, monkeypatch):
    """Prod (and any checkout without a marker) is unaffected."""
    cfg_file = tmp_path / "notifications.json"
    cfg_file.write_text(json.dumps({"enabled": True,
                                    "x": {"enabled": True}}), encoding="utf-8")
    monkeypatch.setitem(ch.ENV_FLAGS, "allow_notifications", True)
    cfg = ch.load_config(cfg_file)
    assert cfg["enabled"] is True
    assert cfg["x"]["enabled"] is True


def test_env_suppression_beats_the_notify_enabled_env_var(tmp_path, monkeypatch):
    """NOTIFY_ENABLED=1 must not re-open a suppressed environment.

    The env override runs BEFORE the gate; pinning the order stops a future edit
    that moves the gate earlier from handing a dev checkout a live master switch."""
    cfg_file = tmp_path / "notifications.json"
    cfg_file.write_text(json.dumps({"enabled": False}), encoding="utf-8")
    monkeypatch.setenv("NOTIFY_ENABLED", "1")
    monkeypatch.setenv("X_ENABLED", "1")
    monkeypatch.setitem(ch.ENV_FLAGS, "allow_notifications", False)
    cfg = ch.load_config(cfg_file)
    assert cfg["enabled"] is False
    assert cfg["x"]["enabled"] is False


def test_routes_block_from_file_merges_into_config(tmp_path, monkeypatch):
    p = tmp_path / "notifications.json"
    p.write_text(json.dumps({
        "routes": {"signals": {"discord": "SIG", "telegram_chat_id": 99}},
        "discord": {"webhook_url": "GLOBAL"},
        "telegram": {"bot_token": "BOT", "chat_id": 7},
    }))
    monkeypatch.setattr(ch, "_CONFIG_PATH", p)
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("DISCORD_WEBHOOK_URL", raising=False)
    cfg = ch.load_config()
    assert ch.discord_target(cfg, "signals") == "SIG"
    assert ch.telegram_target(cfg, "signals") == ("BOT", 99)
    assert ch.discord_target(cfg, "eod_summary") == "GLOBAL"
    assert ch.telegram_target(cfg, "eod_summary") == ("BOT", 7)


# ── the `x` block (X posting: reports, trade ideas, marketing) ───────────────
_X_ENV = [f"{pre}_{k}" for pre in ("X", "TWITTER")
          for k in ("API_KEY", "API_SECRET", "ACCESS_TOKEN", "ACCESS_SECRET",
                    "ENABLED")]


def _clear_x_env(monkeypatch):
    for name in _X_ENV:
        monkeypatch.delenv(name, raising=False)


def test_x_block_defaults_ship_off_and_dry(tmp_path, monkeypatch):
    _clear_x_env(monkeypatch)
    p = tmp_path / "n.json"
    p.write_text("{}")
    cfg = ch.load_config(p)
    x = cfg["x"]
    assert x["enabled"] is False and x["dry_run"] is True
    assert x["daily_cap"] == 15 and x["max_tags"] == 4
    assert set(x["kinds"]) == {"report", "trade_idea", "marketing"}
    assert x["hashtags"]["trade_idea"] == ["#options", "#optionstrading", "#trading"]


def test_x_kinds_ship_on_in_a_permissive_environment(tmp_path, monkeypatch):
    _clear_x_env(monkeypatch)
    monkeypatch.setitem(ch.ENV_FLAGS, "allow_notifications", True)
    p = tmp_path / "n.json"
    p.write_text("{}")
    x = ch.load_config(p)["x"]
    assert x["enabled"] is False
    assert all(k["enabled"] is True for k in x["kinds"].values())


def test_x_credentials_fall_back_to_the_old_twitter_block(tmp_path, monkeypatch):
    _clear_x_env(monkeypatch)
    p = tmp_path / "n.json"
    p.write_text('{"twitter": {"api_key": "k", "api_secret": "s", '
                 '"access_token": "t", "access_secret": "a"}}')
    x = ch.load_config(p)["x"]
    assert (x["api_key"], x["api_secret"], x["access_token"], x["access_secret"]) \
        == ("k", "s", "t", "a")


def test_x_file_key_wins_over_the_twitter_fallback(tmp_path, monkeypatch):
    _clear_x_env(monkeypatch)
    p = tmp_path / "n.json"
    p.write_text('{"x": {"api_key": "new"}, "twitter": {"api_key": "old"}}')
    assert ch.load_config(p)["x"]["api_key"] == "new"


def test_x_env_credentials_win(tmp_path, monkeypatch):
    _clear_x_env(monkeypatch)
    p = tmp_path / "n.json"
    p.write_text('{"x": {"api_key": "file"}}')
    monkeypatch.setenv("X_API_KEY", "env")
    assert ch.load_config(p)["x"]["api_key"] == "env"


def test_x_old_twitter_env_name_still_works(tmp_path, monkeypatch):
    _clear_x_env(monkeypatch)
    p = tmp_path / "n.json"
    p.write_text('{"x": {"api_key": "file"}}')
    monkeypatch.setenv("TWITTER_API_KEY", "oldenv")
    assert ch.load_config(p)["x"]["api_key"] == "oldenv"


def test_x_enabled_env_turns_x_on(tmp_path, monkeypatch):
    _clear_x_env(monkeypatch)
    monkeypatch.setitem(ch.ENV_FLAGS, "allow_notifications", True)
    p = tmp_path / "n.json"
    p.write_text("{}")
    monkeypatch.setenv("X_ENABLED", "1")
    assert ch.load_config(p)["x"]["enabled"] is True


def test_a_malformed_x_block_degrades_to_the_defaults(tmp_path, monkeypatch):
    _clear_x_env(monkeypatch)
    p = tmp_path / "n.json"
    p.write_text('{"x": 5, "twitter": {"api_key": "k"}}')
    x = ch.load_config(p)["x"]
    assert isinstance(x, dict)
    assert x["dry_run"] is True and x["api_key"] == "k"


def test_a_suppressed_environment_turns_x_off(tmp_path, monkeypatch):
    _clear_x_env(monkeypatch)
    p = tmp_path / "n.json"
    p.write_text('{"x": {"enabled": true}}')
    monkeypatch.setitem(ch.ENV_FLAGS, "allow_notifications", False)
    cfg = ch.load_config(p)
    assert cfg["x"]["enabled"] is False
    assert all(k["enabled"] is False for k in cfg["x"]["kinds"].values())


# ── per-category switches (config/notify.toml, Settings -> General) ─────────
def test_a_switched_off_category_has_no_discord_target(monkeypatch):
    from shared.notify import switches
    monkeypatch.setattr(switches, "enabled",
                        lambda cat, chan: not (cat == "signals" and chan == "discord"))
    cfg = {"discord": {"webhook_url": "https://g"},
           "telegram": {"bot_token": "t", "chat_id": 1}}
    assert ch.discord_target(cfg, "signals") == ""
    assert ch.discord_target(cfg, "flow_uoa") == "https://g"
    assert ch.telegram_target(cfg, "signals") == ("t", 1)


def test_a_switched_off_category_has_no_telegram_target(monkeypatch):
    from shared.notify import switches
    monkeypatch.setattr(switches, "enabled", lambda cat, chan: chan != "telegram")
    cfg = {"telegram": {"bot_token": "t", "chat_id": 1},
           "routes": {"trade_idea": {"telegram_chat_id": 9}}}
    assert ch.telegram_target(cfg, "trade_idea") == ("", "")


def test_a_broken_switch_read_leaves_the_feed_on(monkeypatch):
    from shared.notify import switches

    def boom(*_a):
        raise RuntimeError("disk gone")
    monkeypatch.setattr(switches, "enabled", boom)
    assert ch.discord_target({"discord": {"webhook_url": "https://g"}}, "signals") == "https://g"


# ── meta (Facebook + Instagram) ─────────────────────────────────────────────

def test_meta_ships_off_and_dry(tmp_path, monkeypatch):
    monkeypatch.setitem(ch.ENV_FLAGS, "allow_notifications", True)
    p = tmp_path / "n.json"
    p.write_text("{}")
    meta = ch.load_config(p)["meta"]
    assert meta == {"enabled": False, "dry_run": True, "page_id": "",
                    "ig_user_id": "", "access_token": ""}


def test_a_malformed_meta_block_degrades_to_the_defaults(tmp_path, monkeypatch):
    p = tmp_path / "n.json"
    p.write_text('{"meta": "on"}')
    meta = ch.load_config(p)["meta"]
    assert isinstance(meta, dict) and meta["enabled"] is False and meta["dry_run"] is True


def test_a_suppressed_environment_turns_meta_off(tmp_path, monkeypatch):
    p = tmp_path / "n.json"
    p.write_text('{"meta": {"enabled": true, "dry_run": false}}')
    monkeypatch.setitem(ch.ENV_FLAGS, "allow_notifications", False)
    assert ch.load_config(p)["meta"]["enabled"] is False


def test_the_example_file_carries_an_empty_meta_block():
    import pathlib
    example = json.loads((pathlib.Path(ch.__file__).resolve().parents[1]
                          / "notifications.example.json").read_text(encoding="utf-8"))
    assert example["meta"] == {"enabled": False, "dry_run": True, "page_id": "",
                               "ig_user_id": "", "access_token": ""}


# ── discord_route_only (the X feed) ─────────────────────────────────────────

_HOOK = "https://discord.com/api/webhooks/1/abc"


def test_route_only_reads_the_categorys_own_route(monkeypatch):
    monkeypatch.setattr(ch, "_switch_on", lambda c, chan: True)
    cfg = {"enabled": True, "routes": {"x_feed": {"discord": " " + _HOOK + " "}}}
    assert ch.discord_route_only(cfg, "x_feed") == _HOOK


def test_route_only_never_falls_back_to_the_global_or_a_legacy_webhook(monkeypatch):
    monkeypatch.setattr(ch, "_switch_on", lambda c, chan: True)
    cfg = {"enabled": True, "discord": {"webhook_url": _HOOK, "flow_uoa_webhook_url": _HOOK},
           "routes": {"x_feed": {"discord": ""}}}
    assert ch.discord_route_only(cfg, "x_feed") == ""
    assert ch.discord_target(cfg, "x_feed") == _HOOK      # the general resolver would have


def test_route_only_is_empty_when_off_or_malformed(monkeypatch):
    monkeypatch.setattr(ch, "_switch_on", lambda c, chan: True)
    on = {"enabled": True, "routes": {"x_feed": {"discord": _HOOK}}}
    assert ch.discord_route_only({**on, "enabled": False}, "x_feed") == ""
    for bad in (None, 5, "http://discord.com/api/webhooks/1/abc", "discord.com/x"):
        assert ch.discord_route_only({"enabled": True, "routes": {"x_feed": {"discord": bad}}},
                                     "x_feed") == "", bad
    for cfg in (None, {}, {"enabled": True, "routes": "nope"}, {"enabled": True, "routes": {"x_feed": 3}}):
        assert ch.discord_route_only(cfg, "x_feed") == ""
    monkeypatch.setattr(ch, "_switch_on", lambda c, chan: False)
    assert ch.discord_route_only(on, "x_feed") == ""


def test_route_only_is_empty_under_the_environment_gate(tmp_path, monkeypatch):
    """Outside prod (and always under pytest) load_config zeroes ``enabled``,
    so a configured X feed route still resolves to nothing."""
    f = tmp_path / "n.json"
    f.write_text(json.dumps({"enabled": True, "routes": {"x_feed": {"discord": _HOOK}}}))
    assert ch.discord_route_only(ch.load_config(f), "x_feed") == ""


# -- a refused send is retried once and logged (audit API-09, 2026-12-05) ------

class _RetryResp:
    def __init__(self, code, body=None, headers=None, text=""):
        self.status_code = code
        self._body = body
        self.headers = headers or {}
        self.text = text

    def json(self):
        if self._body is None:
            raise ValueError("no json")
        return self._body


def _scripted(monkeypatch, *responses):
    """``requests.post`` answering ``responses`` in order; returns the calls."""
    calls, queue = [], list(responses)
    monkeypatch.setattr(ch.requests, "post",
                        lambda *a, **k: (calls.append(a), queue.pop(0))[1])
    slept = []
    import time
    monkeypatch.setattr(time, "sleep", slept.append)
    return calls, slept


def _cap(monkeypatch, sec):
    from shared.notify import switches
    monkeypatch.setattr(switches, "send_settings", lambda: {"retry_max_wait_sec": sec})


def test_telegram_429_is_sent_again_after_the_wait_it_asks_for(monkeypatch):
    _cap(monkeypatch, 5)
    calls, slept = _scripted(monkeypatch,
                             _RetryResp(429, {"ok": False, "parameters": {"retry_after": 3}}),
                             _RetryResp(200, {"ok": True}))
    ch.send_telegram("T", 5, "hello")
    assert len(calls) == 2 and slept == [3.0]


def test_discord_429_reads_its_retry_after(monkeypatch):
    _cap(monkeypatch, 5)
    calls, slept = _scripted(monkeypatch, _RetryResp(429, {"retry_after": 0.5}), _RetryResp(204))
    ch.send_discord("https://d", {"title": "x"})
    assert len(calls) == 2 and slept == [0.5]


def test_a_5xx_is_sent_again_after_a_second(monkeypatch):
    _cap(monkeypatch, 5)
    calls, slept = _scripted(monkeypatch, _RetryResp(502, text="bad gateway"), _RetryResp(200))
    ch.send_discord("https://d", {"title": "x"})
    assert len(calls) == 2 and slept == [1.0]


def test_a_400_is_not_sent_again_and_is_logged(monkeypatch, caplog):
    _cap(monkeypatch, 5)
    calls, slept = _scripted(monkeypatch, _RetryResp(400, {"ok": False}, text="Bad Request: can't parse"))
    with caplog.at_level("WARNING"):
        ch.send_telegram("T", 5, "<b>broken")
    assert len(calls) == 1 and slept == []
    assert "Telegram rejected: HTTP 400" in caplog.text


def test_a_wait_longer_than_the_cap_is_no_retry_and_is_logged(monkeypatch, caplog):
    _cap(monkeypatch, 5)
    calls, slept = _scripted(monkeypatch,
                             _RetryResp(429, {"parameters": {"retry_after": 40}}, text="Too Many Requests"))
    with caplog.at_level("WARNING"):
        ch.send_telegram("T", 5, "hello")
    assert len(calls) == 1 and slept == []
    assert "HTTP 429" in caplog.text


def test_a_cap_of_zero_turns_the_retry_off(monkeypatch):
    _cap(monkeypatch, 0)
    calls, slept = _scripted(monkeypatch, _RetryResp(429, {"retry_after": 1}))
    ch.send_discord("https://d", {"title": "x"})
    assert len(calls) == 1 and slept == []


def test_a_second_refusal_is_logged(monkeypatch, caplog):
    _cap(monkeypatch, 5)
    _scripted(monkeypatch, _RetryResp(503), _RetryResp(503, text="still down"))
    with caplog.at_level("WARNING"):
        ch.send_discord("https://d", {"title": "x"})
    assert "Discord rejected: HTTP 503" in caplog.text


def test_send_settings_reads_its_range():
    from shared.notify import switches
    assert switches.send_settings() == {"retry_max_wait_sec": 5}


def test_a_retry_decision_that_fails_is_logged_and_does_not_retry(caplog):
    class Broken:
        status_code = 429
        headers = 5                                       # not a mapping

        def json(self):
            return {}
    with caplog.at_level("WARNING"):
        assert ch._retry_wait(Broken()) is None
    assert "Retry decision failed" in caplog.text and "AttributeError" in caplog.text
