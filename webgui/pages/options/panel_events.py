"""What a panel's ``emitEvent`` may carry. Pure."""


def event_value(args, allowed):
    """An event's payload when it is one of ``allowed``, else ``None``. It is
    BROWSER input, and arrives bare or as a one-element list."""
    if isinstance(args, (list, tuple)) and len(args) == 1:
        args = args[0]
    return args if isinstance(args, str) and args in allowed else None
