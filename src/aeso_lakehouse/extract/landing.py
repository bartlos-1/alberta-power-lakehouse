"""Write raw extracts into a Unity Catalog Volume (the lakehouse landing zone).

Layout:  /Volumes/<catalog>/<schema>/<volume>/<dataset>/ingest_date=YYYY-MM-DD/<window>_<hash>.json

Each file is an envelope: {dataset, params, extracted_at, payload}. The payload
is stored exactly as the API returned it; parsing happens in the silver layer.
The file name is derived from the request window and a hash of the payload, so
re-landing identical data writes the same file (no duplicates) while a revised
payload for the same window lands as a new file that silver picks up as newer.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
from dataclasses import dataclass
from typing import Protocol

from .client import Extract


@dataclass(frozen=True)
class LandingZone:
    catalog: str = "workspace"
    schema: str = "raw"
    volume: str = "landing"

    @property
    def root(self) -> str:
        return f"/Volumes/{self.catalog}/{self.schema}/{self.volume}"


def serialize(extract: Extract) -> bytes:
    envelope = {
        "dataset": extract.dataset,
        "params": extract.params,
        "extracted_at": extract.extracted_at.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        "payload": extract.payload,
    }
    return json.dumps(envelope, separators=(",", ":"), sort_keys=True).encode()


def payload_hash(extract: Extract) -> str:
    raw = json.dumps(extract.payload, separators=(",", ":"), sort_keys=True).encode()
    return hashlib.sha256(raw).hexdigest()[:12]


def relative_path(extract: Extract) -> str:
    ingest_date = extract.extracted_at.strftime("%Y-%m-%d")
    if extract.params:
        window = f"{extract.params['startDate']}_{extract.params['endDate']}"
    else:
        window = extract.extracted_at.strftime("%Y%m%dT%H%M")
    return f"{extract.dataset}/ingest_date={ingest_date}/{window}_{payload_hash(extract)}.json"


class Writer(Protocol):
    def write(self, path: str, data: bytes) -> None: ...


class VolumeWriter:
    """Uploads to a UC Volume through the Databricks Files API."""

    def __init__(self, zone: LandingZone, workspace_client=None) -> None:
        if workspace_client is None:
            from databricks.sdk import WorkspaceClient

            workspace_client = WorkspaceClient()
        self.zone = zone
        self.w = workspace_client

    def write(self, path: str, data: bytes) -> None:
        self.w.files.upload(f"{self.zone.root}/{path}", io.BytesIO(data), overwrite=True)

    def ensure_landing(self) -> None:
        """Create the landing schema and managed volume if they do not exist (idempotent)."""
        from databricks.sdk.errors import AlreadyExists, ResourceAlreadyExists
        from databricks.sdk.service.catalog import VolumeType

        z = self.zone
        with contextlib.suppress(AlreadyExists, ResourceAlreadyExists):
            self.w.schemas.create(
                name=z.schema,
                catalog_name=z.catalog,
                comment="Landing zone for raw AESO API extracts (written by GitHub Actions)",
            )
        with contextlib.suppress(AlreadyExists, ResourceAlreadyExists):
            self.w.volumes.create(
                catalog_name=z.catalog,
                schema_name=z.schema,
                name=z.volume,
                volume_type=VolumeType.MANAGED,
                comment="Raw JSON envelopes, one folder per dataset, partitioned by ingest_date",
            )


class LocalWriter:
    """Writes to a local directory: used for dry runs and tests."""

    def __init__(self, root: str) -> None:
        self.root = root

    def write(self, path: str, data: bytes) -> None:
        import os

        full = os.path.join(self.root, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as f:
            f.write(data)


def land(extract: Extract, writer: Writer) -> str:
    path = relative_path(extract)
    writer.write(path, serialize(extract))
    return path
