"""New data waits for a replay to finish.

A repaint replaces the panel's whole markup, so one landing mid-replay would cut
it short. While a replay runs the page still reads and stores what arrives; only
the painting waits, and never longer than ``HOLD_SEC`` (a browser that went away
never says "off"). One object per page. Pure: the clock is passed in."""
from . import net_prem_config as _cfg

HOLD_SEC = _cfg.value("replay", "hold_sec")


class ReplayHold:
    def __init__(self):
        self.until = None
        self.due = False        # a repaint was asked for while held

    def start(self, now):
        self.until = now + HOLD_SEC

    def stop(self):
        """End the hold. True when a repaint had been waiting for it."""
        was, self.until, self.due = self.due, None, False
        return was

    def active(self, now):
        return self.until is not None and now < self.until

    def defer(self, now):
        """True when a repaint wanted now has to wait (and is then ``due``)."""
        if not self.active(now):
            return False
        self.due = True
        return True

    def overdue(self, now):
        """True when a repaint is waiting for a hold that has run out."""
        return self.due and not self.active(now)
