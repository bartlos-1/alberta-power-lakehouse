"""Thin HTTP client for the AESO public API gateway."""

from __future__ import annotations

import os
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .endpoints import Dataset, Mode

BASE_URL = "https://apimgw.aeso.ca/public"


class AesoApiError(RuntimeError):
    pass


@dataclass(frozen=True)
class Extract:
    """One API response plus the context needed to land and replay it."""

    dataset: str
    params: dict[str, str]
    extracted_at: datetime
    payload: Any


def date_chunks(start: date, end: date, chunk_days: int) -> Iterator[tuple[date, date]]:
    """Split the inclusive range [start, end] into consecutive inclusive chunks."""
    if end < start:
        raise ValueError(f"end {end} is before start {start}")
    if chunk_days < 1:
        raise ValueError("chunk_days must be >= 1")
    cur = start
    while cur <= end:
        chunk_end = min(cur + timedelta(days=chunk_days - 1), end)
        yield cur, chunk_end
        cur = chunk_end + timedelta(days=1)


class AesoClient:
    def __init__(
        self,
        api_key: str | None = None,
        base_url: str = BASE_URL,
        timeout: float = 60,
        max_retries: int = 5,
        backoff_factor: float = 2.0,
    ) -> None:
        api_key = api_key or os.environ.get("AESO_API_KEY")
        if not api_key:
            raise ValueError("AESO API key missing: pass api_key or set AESO_API_KEY")
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"API-KEY": api_key, "Cache-Control": "no-cache"})
        retry = Retry(
            total=max_retries,
            backoff_factor=backoff_factor,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=("GET",),
            respect_retry_after_header=True,
            raise_on_status=False,
        )
        self.session.mount("https://", HTTPAdapter(max_retries=retry))

    def _get(self, path: str, params: dict[str, str] | None = None) -> Any:
        url = f"{self.base_url}/{path}"
        resp = self.session.get(url, params=params, timeout=self.timeout)
        if resp.status_code != 200:
            raise AesoApiError(
                f"GET {path} {params or ''} -> HTTP {resp.status_code}: {resp.text[:300]}"
            )
        try:
            body = resp.json()
        except ValueError as e:
            raise AesoApiError(f"GET {path} returned non-JSON body: {resp.text[:300]}") from e
        if not isinstance(body, dict) or "return" not in body:
            raise AesoApiError(
                f"GET {path} returned unexpected body (no 'return' key): {str(body)[:300]}"
            )
        return body

    def fetch(
        self, dataset: Dataset, start: date | None = None, end: date | None = None
    ) -> Extract:
        """Fetch one request worth of data. Range datasets need start/end (inclusive)."""
        params: dict[str, str] = {}
        if dataset.mode is Mode.RANGE:
            if start is None or end is None:
                raise ValueError(f"{dataset.name} is a range dataset: start and end are required")
            params = {"startDate": start.isoformat(), "endDate": end.isoformat()}
        extracted_at = datetime.now(timezone.utc)
        payload = self._get(dataset.path, params or None)
        return Extract(dataset.name, params, extracted_at, payload)

    def fetch_range(self, dataset: Dataset, start: date, end: date) -> Iterator[Extract]:
        """Fetch a long date range as several chunked requests."""
        for chunk_start, chunk_end in date_chunks(start, end, dataset.chunk_days):
            yield self.fetch(dataset, chunk_start, chunk_end)
