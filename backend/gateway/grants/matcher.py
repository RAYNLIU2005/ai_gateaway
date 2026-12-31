"""Compile bounded, case-sensitive object-name expressions for preview and reconciliation."""

from collections.abc import Callable

import re2

MAX_PATTERN_LENGTH = 256


class InvalidPattern(ValueError):
    """A pattern cannot be used for automatic object grants."""


def object_matcher(pattern: str) -> Callable[[str], bool]:
    # Exclude all (?...) constructs, including switches that override case sensitivity.
    if not 1 <= len(pattern) <= MAX_PATTERN_LENGTH or "\x00" in pattern or "(?" in pattern:
        raise InvalidPattern("Use 1–256 characters without NUL or special groups (?...)")
    options = re2.Options()
    options.log_errors = False
    options.max_mem = 128 * 1024
    try:
        compiled = re2.compile(pattern, options=options)
    except (re2.error, UnicodeError):
        raise InvalidPattern("Invalid or unsupported object-name expression") from None
    return lambda name: compiled.fullmatch(name) is not None
