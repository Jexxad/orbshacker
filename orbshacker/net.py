"""
net.py – Shared HTTP helpers.

Only HTTPS GETs that return JSON. Redirects to non-HTTPS URLs and oversized
responses are rejected.
"""

from __future__ import annotations

import json
from typing import Any, Mapping

import requests

from . import config
from .errors import NetworkError


def fetch_json(
    url: str,
    headers: Mapping[str, str] | None = None,
    params: Mapping[str, str] | None = None,
    timeout: int | None = None,
) -> Any:
    """GET *url* and return parsed JSON. Raises NetworkError on failure."""
    try:
        return json.loads(fetch_text(url, headers, params, timeout))
    except ValueError as exc:
        raise NetworkError(f"Invalid JSON from {url}") from exc


def fetch_text(
    url: str,
    headers: Mapping[str, str] | None = None,
    params: Mapping[str, str] | None = None,
    timeout: int | None = None,
) -> str:
    """GET *url* and return the body as text. Raises NetworkError on failure."""
    if not url.startswith("https://"):
        raise NetworkError(f"Refusing non-HTTPS URL: {url}")
    try:
        with requests.get(
            url,
            headers=dict(headers or {}),
            params=dict(params or {}),
            timeout=timeout or config.REQUEST_TIMEOUT,
            stream=True,
        ) as resp:
            resp.raise_for_status()
            if not resp.url.startswith("https://"):
                raise NetworkError(f"Redirected to non-HTTPS URL: {resp.url}")
            body = bytearray()
            for chunk in resp.iter_content(65536):
                body += chunk
                if len(body) > config.MAX_RESPONSE_BYTES:
                    raise NetworkError(f"Response from {url} is too large")
        return bytes(body).decode("utf-8")
    except requests.RequestException as exc:
        raise NetworkError(f"Request to {url} failed: {exc}") from exc
    except UnicodeDecodeError as exc:
        raise NetworkError(f"Response from {url} isn't UTF-8 text") from exc
