"""Static-message exceptions for event_feeds.

No exception message ever quotes content, values, or zone names from an input
file (spec/readings/event_feeds.md).
"""

from __future__ import annotations


class EventFeedsError(Exception):
    """Base error for event_feeds."""


class HashMismatchError(EventFeedsError):
    """Raised when the input bytes do not match the declared SHA-256 digest."""


class UnsupportedFormatError(EventFeedsError):
    """Raised when the requested format is unknown or not read by event_feeds."""


class SizeLimitError(EventFeedsError):
    """Raised when an input exceeds the configured maximum byte length."""


class UnsafeXmlError(EventFeedsError):
    """Raised when XML input declares external entities or entity expansion."""


class OptionsError(EventFeedsError):
    """Raised when caller-supplied fetch data or reader options are invalid."""


class ReadingValidationError(EventFeedsError):
    """Raised when JSON data fails validation against the Reading schema."""
