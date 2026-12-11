"""Drop log spam that drowns out useful diagnostics.

Some notices repeat for the whole run (e.g. the missing-audio-endpoint warning
fires every couple of seconds), which makes the log painful to read and hides
the lines that actually matter. Keep the first occurrence of each known spam
message and drop the rest.
"""

import logging

_PATCH_INSTALLED = False

# message fragment -> how many occurrences to let through
_SPAM_KEEP = {
    "No default audio endpoint": 1,
    "read_from_json": 1,
}

_seen_counts: dict[str, int] = {}


def _match_spam(message: str) -> tuple[str, int] | None:
    for fragment, keep in _SPAM_KEEP.items():
        if fragment in message:
            return fragment, keep
    return None


def install_log_spam_filter_patch() -> None:
    global _PATCH_INSTALLED
    if _PATCH_INSTALLED:
        return

    original_handle = logging.Logger.handle

    def handle(self, record):
        try:
            message = record.getMessage()
        except Exception:
            message = ""

        match = _match_spam(message)
        if match is not None:
            fragment, keep = match
            seen = _seen_counts.get(fragment, 0)
            if seen >= keep:
                return
            _seen_counts[fragment] = seen + 1

        return original_handle(self, record)

    logging.Logger.handle = handle
    _PATCH_INSTALLED = True
