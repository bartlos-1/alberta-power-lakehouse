from datetime import date

import pytest
import responses
from conftest import load_fixture

from aeso_lakehouse.extract import endpoints
from aeso_lakehouse.extract.client import BASE_URL, AesoApiError, AesoClient, date_chunks


def test_date_chunks_cover_range_without_gaps_or_overlap():
    chunks = list(date_chunks(date(2024, 1, 1), date(2024, 3, 5), 31))
    assert chunks[0] == (date(2024, 1, 1), date(2024, 1, 31))
    assert chunks[-1][1] == date(2024, 3, 5)
    for (_, prev_end), (next_start, _) in zip(chunks, chunks[1:], strict=False):
        assert (next_start - prev_end).days == 1


def test_date_chunks_single_day_and_bad_input():
    assert list(date_chunks(date(2024, 1, 1), date(2024, 1, 1), 7)) == [
        (date(2024, 1, 1), date(2024, 1, 1))
    ]
    with pytest.raises(ValueError):
        list(date_chunks(date(2024, 1, 2), date(2024, 1, 1), 7))


def test_missing_api_key_raises(monkeypatch):
    monkeypatch.delenv("AESO_API_KEY", raising=False)
    with pytest.raises(ValueError, match="API key"):
        AesoClient()


@responses.activate
def test_fetch_range_dataset_sends_key_and_dates():
    ds = endpoints.get("pool_price")
    responses.get(f"{BASE_URL}/{ds.path}", json=load_fixture("pool_price"))
    client = AesoClient(api_key="secret", max_retries=0)

    ex = client.fetch(ds, date(2024, 11, 3), date(2024, 11, 3))

    req = responses.calls[0].request
    assert req.headers["API-KEY"] == "secret"
    assert "startDate=2024-11-03" in req.url and "endDate=2024-11-03" in req.url
    assert ex.dataset == "pool_price"
    assert ex.params == {"startDate": "2024-11-03", "endDate": "2024-11-03"}
    assert "Pool Price Report" in ex.payload["return"]


@responses.activate
def test_snapshot_dataset_sends_no_params():
    ds = endpoints.get("csd_summary")
    responses.get(f"{BASE_URL}/{ds.path}", json=load_fixture("csd_summary"))
    ex = AesoClient(api_key="k", max_retries=0).fetch(ds)
    assert "?" not in responses.calls[0].request.url
    assert ex.params == {}


def test_range_dataset_requires_dates():
    with pytest.raises(ValueError, match="start and end"):
        AesoClient(api_key="k").fetch(endpoints.get("load"))


@responses.activate
def test_http_error_raises_with_context():
    ds = endpoints.get("load")
    responses.get(f"{BASE_URL}/{ds.path}", status=401, body="Access denied")
    with pytest.raises(AesoApiError, match="HTTP 401"):
        AesoClient(api_key="bad", max_retries=0).fetch(ds, date(2024, 1, 1), date(2024, 1, 2))


@responses.activate
def test_body_without_return_key_is_rejected():
    ds = endpoints.get("asset_list")
    responses.get(f"{BASE_URL}/{ds.path}", json={"message": "oops"})
    with pytest.raises(AesoApiError, match="no 'return' key"):
        AesoClient(api_key="k", max_retries=0).fetch(ds)


@responses.activate
def test_retries_transient_errors():
    ds = endpoints.get("asset_list")
    url = f"{BASE_URL}/{ds.path}"
    responses.get(url, status=503)
    responses.get(url, json=load_fixture("asset_list"))
    ex = AesoClient(api_key="k", max_retries=2, backoff_factor=0).fetch(ds)
    assert len(responses.calls) == 2
    assert ex.payload["return"][0]["asset_ID"] == "EC04"


@responses.activate
def test_fetch_range_chunks_requests():
    ds = endpoints.get("smp")  # 7-day chunks
    responses.get(f"{BASE_URL}/{ds.path}", json=load_fixture("smp"))
    extracts = list(
        AesoClient(api_key="k", max_retries=0).fetch_range(ds, date(2024, 1, 1), date(2024, 1, 20))
    )
    assert [e.params["startDate"] for e in extracts] == ["2024-01-01", "2024-01-08", "2024-01-15"]
