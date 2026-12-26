"""Source identity checks shared by document edit requests."""

from typing import TypeGuard


def is_source_digest(value: object) -> TypeGuard[str]:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(char in "0123456789abcdef" for char in value)
    )


def validate_source_digest(value: object, expected: str) -> str:
    if not is_source_digest(value):
        raise ValueError("source_sha256 must be 64 lowercase hexadecimal characters")
    if value != expected:
        raise ValueError("source_sha256 does not match the exact input document bytes")
    return value
