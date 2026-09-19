"""Validation for user-configured service web links."""

from urllib.parse import urlsplit


SUPPORTED_SERVICE_URL_SCHEMES = frozenset({"http", "https"})


def validated_service_url(value: str) -> str:
    url = (value or "").strip()
    if not url:
        return ""

    try:
        parsed = urlsplit(url)
        _ = parsed.port
    except (TypeError, ValueError):
        return ""

    if parsed.scheme.lower() not in SUPPORTED_SERVICE_URL_SCHEMES:
        return ""
    if not parsed.netloc:
        return ""

    return url
