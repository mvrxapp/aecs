"""Example AECS-1 1.2 (draft) implementation in Python. Not normative: the specification is.

Standard library only. The public functions are re-exported here.
"""

__version__ = "0.1.0"

from .content import clean_text, derive_for_ai, remove_invisible  # noqa: E402
from .dates import parse_date  # noqa: E402
from .htmltext import html_to_text  # noqa: E402
from .normalize import SPEC_VERSION, normalize  # noqa: E402
from .threads import (  # noqa: E402
    extract_ids,
    fallback_thread_id,
    synthetic_message_id,
    thread_id,
    valid_message_id,
)

__all__ = [
    "SPEC_VERSION",
    "clean_text",
    "derive_for_ai",
    "extract_ids",
    "fallback_thread_id",
    "html_to_text",
    "normalize",
    "parse_date",
    "remove_invisible",
    "synthetic_message_id",
    "thread_id",
    "valid_message_id",
]
