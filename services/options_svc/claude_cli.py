"""``services._claude_cli`` under its first name.

The runner moved up when the generated pictures (``services/pictures``) needed
it in two services. This IS that module, not a copy: a test that replaces
``claude_cli._default_run`` replaces the one every caller runs.
"""
import sys

from services import _claude_cli

sys.modules[__name__] = _claude_cli
