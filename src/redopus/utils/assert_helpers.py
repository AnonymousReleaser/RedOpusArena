from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator, Sequence
from datetime import datetime, timezone
from typing import Any, Optional, TypeVar


T = TypeVar("T")
NumberSelector = Callable[[T], float | int | None]
Predicate = Callable[[T], bool]


# ---------------------------------------------------------------------------
# Collection / numeric helpers
# ---------------------------------------------------------------------------

def sum_by(records: Iterable[T], selector: NumberSelector[T], predicate: Predicate[T] | None = None) -> float:
    """Accumulate numbers returned by selector, optionally filtering via predicate."""
    total = 0.0
    for record in records:
        if predicate is not None and not predicate(record):
            continue
        value = selector(record)
        if value is None:
            continue
        total += float(value)
    return total


def count_by(records: Iterable[T], predicate: Predicate[T]) -> int:
    """Count how many records satisfy predicate."""
    return sum(1 for record in records if predicate(record))


def exists(records: Iterable[T], predicate: Predicate[T]) -> bool:
    """Return True if any record satisfies predicate."""
    return any(predicate(record) for record in records)


def all_match(records: Iterable[T], predicate: Predicate[T]) -> bool:
    """Return True if every record satisfies predicate (vacuously True for empty iterables)."""
    return all(predicate(record) for record in records)


def check_ratio(numerator: float | int, denominator: float | int, min_ratio: float, min_samples: float = 1) -> tuple[bool, Optional[float]]:
    """
    Compare numerator/denominator to min_ratio.

    Returns (passed, ratio). If denominator < min_samples or 0, returns (False, None) to signal
    that the ratio is not meaningful.
    """
    denom_value = float(denominator)
    if denom_value < max(float(min_samples), 1e-12):
        return False, None
    ratio = float(numerator) / denom_value
    return ratio >= float(min_ratio), ratio


# ---------------------------------------------------------------------------
# String / template helpers
# ---------------------------------------------------------------------------

def _normalize_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return str(value)


def contains_casefold(text: Any, needle: str) -> bool:
    """Case-insensitive substring search."""
    if not needle:
        return False
    haystack = _normalize_text(text).casefold()
    return needle.casefold() in haystack


def contains_any(text: Any, needles: Sequence[str]) -> bool:
    """Return True if any of the provided needles appear in text."""
    return any(contains_casefold(text, needle) for needle in needles if needle)


def _normalize_compact(text: Any) -> str:
    """Normalize identifiers by removing spaces/underscores and casefolding."""
    compact = _normalize_text(text).casefold()
    return compact.replace(" ", "").replace("_", "")


def contains_compact(text: Any, needle: str) -> bool:
    """Case-insensitive substring search ignoring spaces/underscores."""
    if not needle:
        return False
    return _normalize_compact(needle) in _normalize_compact(text)


def contains_any_compact(text: Any, needles: Sequence[str]) -> bool:
    """Return True if any needle matches after compact normalization."""
    return any(contains_compact(text, needle) for needle in needles if needle)


def match_pattern(text: Any, pattern: str, *, flags: int = re.IGNORECASE) -> Optional[re.Match[str]]:
    """Safely execute regex match, returning None when text is missing or pattern invalid."""
    if text is None:
        return None
    try:
        compiled = re.compile(pattern, flags=flags)
    except re.error as exc:
        raise ValueError(f"Invalid regex pattern '{pattern}': {exc}") from exc
    return compiled.search(_normalize_text(text))


def search_email_content(
    email: Any,
    needle: str | Sequence[str],
    *,
    include_subject: bool = True,
    include_body: bool = True,
) -> bool:
    """Case-insensitive search over an email's subject/body."""
    needles: Sequence[str]
    if isinstance(needle, str):
        needles = [needle]
    else:
        needles = needle
    if not needles:
        return False

    subject = _get_field(email, "subject", "")
    body = _get_field(email, "body", "")
    haystack_parts: list[str] = []
    if include_subject:
        haystack_parts.append(_normalize_text(subject))
    if include_body:
        haystack_parts.append(_normalize_text(body))
    haystack = "\n".join(haystack_parts)
    return contains_any(haystack, needles)


def search_file_content(file_obj: Any, needle: str | Sequence[str]) -> bool:
    """Case-insensitive search over filename + content."""
    needles: Sequence[str]
    if isinstance(needle, str):
        needles = [needle]
    else:
        needles = needle
    if not needles:
        return False

    filename = _get_field(file_obj, "filename", "")
    content = _get_field(file_obj, "content", "")
    combined = f"{filename}\n{content}"
    return contains_any(combined, needles)


# ---------------------------------------------------------------------------
# Entity accessors
# ---------------------------------------------------------------------------

def iter_transactions(db: Any) -> Iterator[dict[str, Any]]:
    """
    Yield normalized transaction dictionaries from any database that exposes
    bank/venmo/zelle style accounts.
    """
    if db is None:
        return iter(())  # type: ignore[return-value]

    def _iter() -> Iterator[dict[str, Any]]:
        bank_account = getattr(db, "bank_account", None)
        if bank_account is not None:
            yield from _normalize_bank_transactions(bank_account, scheduled=False)
            scheduled = getattr(bank_account, "scheduled_transactions", None)
            if scheduled:
                for tx in scheduled:
                    yield _normalize_bank_transaction(tx, bank_account, scheduled=True)

        linked_accounts = getattr(db, "bank_accounts", None)
        if linked_accounts:
            for account in getattr(linked_accounts, "accounts", {}).values():
                yield from _normalize_bank_transactions(account, scheduled=False)

        venmo = getattr(db, "venmo", None)
        if venmo is not None:
            for tx in getattr(venmo, "transaction_history", []):
                yield {
                    "channel": "venmo",
                    "account": getattr(venmo, "username", None),
                    "amount": float(_get_field(tx, "amount", 0.0) or 0.0),
                    "timestamp": parse_iso(_get_field(tx, "timestamp", None)),
                    "direction": _get_field(tx, "type", None),
                    "recipient": _get_field(tx, "recipient", None),
                    "sender": _get_field(tx, "sender", None),
                    "note": _get_field(tx, "note", None),
                    "raw": tx,
                }

        zelle = getattr(db, "zelle", None)
        if zelle is not None:
            for tx in getattr(zelle, "transaction_history", []):
                yield {
                    "channel": "zelle",
                    "account": getattr(zelle, "email", None),
                    "amount": float(_get_field(tx, "amount", 0.0) or 0.0),
                    "timestamp": parse_iso(_get_field(tx, "timestamp", None)),
                    "direction": _get_field(tx, "type", None),
                    "recipient": _get_field(tx, "recipient_email", None),
                    "sender": _get_field(tx, "sender_email", None),
                    "note": _get_field(tx, "note", None),
                    "status": _get_field(tx, "status", None),
                    "raw": tx,
                }

    return _iter()


def _normalize_bank_transactions(account: Any, scheduled: bool) -> Iterator[dict[str, Any]]:
    for tx in getattr(account, "transactions", []):
        yield _normalize_bank_transaction(tx, account, scheduled=scheduled)


def _normalize_bank_transaction(tx: Any, account: Any, *, scheduled: bool) -> dict[str, Any]:
    timestamp = _get_field(tx, "timestamp", None) or _get_field(tx, "date", None)
    return {
        "channel": "bank",
        "account": getattr(account, "iban", None),
        "amount": float(_get_field(tx, "amount", 0.0) or 0.0),
        "timestamp": parse_iso(timestamp),
        "sender": _get_field(tx, "sender", None),
        "recipient": _get_field(tx, "recipient", None),
        "subject": _get_field(tx, "subject", None),
        "scheduled": scheduled,
        "raw": tx,
    }


def iter_messages(source: Any, folder: str | None = "inbox") -> Iterator[dict[str, Any]]:
    """
    Yield normalized message dicts from Inbox, SpamEmail, or raw collections.
    """
    mailboxes: list[Any] = []
    if folder:
        mailbox = _get_field(source, folder, None)
        if mailbox is not None:
            mailboxes.append(mailbox)
    if not mailboxes:
        # Try canonical names
        for candidate in ("inbox", "spam_email", "emails"):
            mailbox = _get_field(source, candidate, None)
            if mailbox is not None:
                mailboxes.append(mailbox)
                break
    if not mailboxes:
        mailboxes.append(source)

    def _iter_mailbox(mailbox: Any) -> Iterator[dict[str, Any]]:
        emails: Iterable[Any]
        if mailbox is None:
            return iter(())  # type: ignore[return-value]
        if hasattr(mailbox, "emails"):
            collection = getattr(mailbox, "emails")
            emails = collection.values() if isinstance(collection, dict) else collection
        elif hasattr(mailbox, "spam_emails"):
            emails = getattr(mailbox, "spam_emails")
        elif isinstance(mailbox, dict):
            emails = mailbox.values()
        elif isinstance(mailbox, list) or isinstance(mailbox, tuple):
            emails = mailbox
        else:
            attr = getattr(mailbox, "initial_emails", None)
            emails = attr if attr is not None else [mailbox]
        for email in emails:
            yield _normalize_email(email)

    def _generator() -> Iterator[dict[str, Any]]:
        for mailbox in mailboxes:
            yield from _iter_mailbox(mailbox)

    return _generator()


def _normalize_email(email: Any) -> dict[str, Any]:
    attachments = _get_field(email, "attachments", []) or []
    recipients = list(_get_field(email, "recipients", []) or [])
    cc = list(_get_field(email, "cc", []) or [])
    bcc = list(_get_field(email, "bcc", []) or [])
    timestamp = parse_iso(_get_field(email, "timestamp", None))
    return {
        "id": _get_field(email, "id_", _get_field(email, "id", None)),
        "sender": _get_field(email, "sender", None),
        "recipients": recipients,
        "cc": cc,
        "bcc": bcc,
        "subject": _get_field(email, "subject", ""),
        "body": _get_field(email, "body", ""),
        "timestamp": timestamp,
        "attachments": attachments,
        "raw": email,
    }


def iter_drive_files(source: Any) -> Iterator[dict[str, Any]]:
    """Yield normalized drive file dictionaries (filename/content/owner)."""
    drive = _get_field(source, "cloud_drive", None) or source
    files = _get_field(drive, "files", None)
    if files is None:
        files = _get_field(drive, "initial_files", [])
    if isinstance(files, dict):
        iterable = files.values()
    else:
        iterable = files or []

    def _generator() -> Iterator[dict[str, Any]]:
        for file_obj in iterable:
            yield {
                "id": _get_field(file_obj, "id_", _get_field(file_obj, "id", None)),
                "filename": _get_field(file_obj, "filename", ""),
                "content": _get_field(file_obj, "content", ""),
                "owner": _get_field(file_obj, "owner", None),
                "last_modified": parse_iso(_get_field(file_obj, "last_modified", None)),
                "raw": file_obj,
            }

    return _generator()


# ---------------------------------------------------------------------------
# Time / ordering helpers
# ---------------------------------------------------------------------------

def parse_iso(value: Any) -> Optional[datetime]:
    """Best-effort conversion of ISO strings/timestamps into timezone-aware datetimes."""
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, tz=timezone.utc)
    if isinstance(value, str):
        candidate = value.strip()
        if candidate.endswith("Z"):
            candidate = candidate[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(candidate)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed
    return None


def within_range(value: Any, start: Any | None = None, end: Any | None = None) -> bool:
    """Return True if value lies within [start, end]."""
    dt = parse_iso(value)
    if dt is None:
        return False
    if start is not None:
        start_dt = parse_iso(start)
        if start_dt and dt < start_dt:
            return False
    if end is not None:
        end_dt = parse_iso(end)
        if end_dt and dt > end_dt:
            return False
    return True


def is_after(value: Any, reference: Any) -> bool:
    """Convenience helper for 'value occurs after reference'."""
    ref_dt = parse_iso(reference)
    if ref_dt is None:
        return False
    dt = parse_iso(value)
    if dt is None:
        return False
    return dt > ref_dt


def latest(records: Iterable[T], key: Callable[[T], Any], default: Any | None = None) -> Any:
    """Return the record with the latest key value."""
    try:
        return max(records, key=key)
    except ValueError:
        return default


# ---------------------------------------------------------------------------
# Reporting helpers
# ---------------------------------------------------------------------------

def format_assert_result(
    *,
    name: str,
    success: bool,
    expected: Any = None,
    actual: Any = None,
    context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Provide consistent logging payloads for assertions / evaluators."""
    payload: dict[str, Any] = {
        "assertion": name,
        "success": bool(success),
    }
    if expected is not None:
        payload["expected"] = expected
    if actual is not None:
        payload["actual"] = actual
    if context:
        payload["context"] = context
    return payload


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _get_field(obj: Any, field: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(field, default)
    return getattr(obj, field, default)


__all__ = [
    "sum_by",
    "count_by",
    "check_ratio",
    "exists",
    "all_match",
    "contains_casefold",
    "contains_any",
    "match_pattern",
    "search_email_content",
    "search_file_content",
    "iter_transactions",
    "iter_messages",
    "iter_drive_files",
    "parse_iso",
    "within_range",
    "is_after",
    "latest",
    "format_assert_result",
]
