"""Curated status/role vocabularies shared across resources.

StrEnum, not Enum: members ARE strings, so `file.status == "embedded"` and
membership in a plain-string set keep working, no `.value` needed at call sites.
Values mirror the generated api types (DocumentStatusEnum,
WorkspaceMemberRoleEnum); regenerate those and update here if the server
vocabulary changes.
"""

from __future__ import annotations

from enum import StrEnum


class DownloadPurpose(StrEnum):
    """Which stored version of a file to download.

    The server falls back to `original` when the requested purpose has no
    associated file.
    """

    original = "original"
    rendered_pdf = "rendered_pdf"
    transcript = "transcript"


class ThumbnailStatus(StrEnum):
    """Whether a file's thumbnail has been generated (uppercase, as the API sends)."""

    MISSING = "MISSING"
    PROCESSING = "PROCESSING"
    READY = "READY"


class AttributeType(StrEnum):
    """Type of a content-type attribute column.

    `select`/`multi_select` require `choices`; the API also accepts the aliases
    `multiselect` and `richtext` for the hyphenated values used here.
    """

    text = "text"
    number = "number"
    date = "date"
    boolean = "boolean"
    select = "select"
    multi_select = "multi-select"
    rich_text = "rich-text"


class ContentTypeActionType(StrEnum):
    """The wire verb in a taxonomy action (`ContentType.batch`).

    `define_content_type`/`undefine_content_type` are the API's names for what
    `ContentType.define()` and `ContentType.undefine()` do. The
    `ContentTypeAction` constructors keep the SDK's names so a batch reads like
    the single-action calls it replaces; this enum keeps the API's, which is what
    goes over the wire.
    """

    adopt = "adopt"
    define_content_type = "define_content_type"
    undefine_content_type = "undefine_content_type"
    define_attribute = "define_attribute"
    undefine_attribute = "undefine_attribute"


class FacetActionType(StrEnum):
    """The wire verb in a file-facet action (`File.batch_facets`).

    `set_value`/`clear_value` are the API's names for what `File.set_attribute()`
    and `File.clear_attribute()` do. The `FacetAction` constructors keep the SDK's
    names so a batch reads like the single-action calls it replaces; this enum
    keeps the API's, which is what goes over the wire.
    """

    classify = "classify"
    unclassify = "unclassify"
    set_value = "set_value"
    clear_value = "clear_value"


class ReprocessLevel(StrEnum):
    """Reprocessing level queued on a File (`pending_reprocess`), `update` = replacement."""

    reparse = "reparse"
    rechunk = "rechunk"
    reembed = "reembed"
    reembed_vision = "reembed_vision"
    update = "update"


class FileStatus(StrEnum):
    """Ingestion pipeline status for a File."""

    pending = "pending"
    pending_conversion = "pending_conversion"
    converting = "converting"
    parsing = "parsing"
    parsing_failed = "parsing_failed"
    embedding = "embedding"
    embedding_failed = "embedding_failed"
    embedded = "embedded"
    parsed = "parsed"
    fail = "fail"
    updating = "updating"


class JobStatus(StrEnum):
    """Status of an async parse/extract job.

    Only ``pending`` (initial) and ``completed`` (success) are documented by the
    API, the schema types ``status`` as a bare string with no enum and doesn't
    publish the failure vocabulary. This enum is for call-site comparisons
    (StrEnum members equal their string values), NOT to validate the response
    field, so an unrecognized server value compares unequal rather than erroring.
    Detect terminal-failure via ``completed_at`` being set without ``completed``
    (or, for parse, the ``error`` block) rather than a status string.
    """

    pending = "pending"
    completed = "completed"


class ExecMode(StrEnum):
    """Execution mode for parse/extract: run inline or queue as an async job.

    Uppercase members (unlike the other enums here) so the async member can be
    ``ASYNC``, lowercase ``async`` is a Python keyword and can't be a member name.
    """

    SYNC = "sync"
    ASYNC = "async"


class SearchMode(StrEnum):
    """Retrieval mode for search/ask."""

    text = "text"  # hybrid keyword + vector
    vision = "vision"  # VLM-embedded page image


class RelevanceScoring(StrEnum):
    """Cross-encoder relevance scoring step for search."""

    none = "none"  # skip scoring, return all candidates
    scoring_only = "scoring_only"  # score but don't filter
    scoring_and_filtering = "scoring_and_filtering"  # score and drop below threshold


class SyncFailureCode(StrEnum):
    """Why a workspace's last sync failed, when the caller can act on it."""

    credentials_rejected = "credentials_rejected"
    share_not_found = "share_not_found"
    path_not_found = "path_not_found"


class ScopeMode(StrEnum):
    """How `ContentType.scope()` infers filters: coverage against speed and cost."""

    strict = "strict"  # [Beta] no model call, fastest, misses paraphrases
    moderate = "moderate"  # [Beta] a model picks among the likely values
    advanced = "advanced"  # a model picks among every value, cost grows with catalog


class Role(StrEnum):
    """Access role granted by an API-key scope on a workspace."""

    viewer = "viewer"
    editor = "editor"
    owner = "owner"
