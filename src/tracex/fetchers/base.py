"""Base classes for hazard fetchers.

A fetcher takes a Site and returns one or more HazardObservation dicts.
All fetchers MUST produce dicts that validate against
schemas/hazard_observation.schema.json.
"""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests


@dataclass
class Site:
    """Lightweight in-memory representation of a Site record."""
    id: str
    name: str
    jurisdiction: str
    lat: float
    lon: float
    subjurisdiction: str | None = None
    context: dict[str, Any] | None = None

    @classmethod
    def from_json(cls, path: str | Path) -> "Site":
        data = json.loads(Path(path).read_text())
        return cls(
            id=data["id"],
            name=data["name"],
            jurisdiction=data["jurisdiction"],
            lat=data["geometry"]["lat"],
            lon=data["geometry"]["lon"],
            subjurisdiction=data.get("subjurisdiction"),
            context=data.get("context"),
        )


class HazardFetcher(ABC):
    """Abstract fetcher. Subclasses implement fetch() for one specific data source."""

    #: Hazard type produced. One of: wildfire, flood, seismic, heat, wind.
    hazard_type: str = ""

    #: Human-readable source name.
    agency: str = ""
    dataset: str = ""
    base_url: str = ""

    @abstractmethod
    def fetch(self, site: Site) -> dict[str, Any]:
        """Return a HazardObservation dict for this site."""

    def _envelope(self, site: Site, value: dict[str, Any], raw: Any = None) -> dict[str, Any]:
        """Wrap a value in the standard HazardObservation envelope."""
        return {
            "site_id": site.id,
            "hazard_type": self.hazard_type,
            "source": {
                "agency": self.agency,
                "dataset": self.dataset,
                "url": self.base_url,
            },
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "value": value,
            "raw": raw,
        }


def query_esri_rest_point(
    service_url: str,
    layer_id: int,
    lon: float,
    lat: float,
    out_fields: str = "*",
    timeout: int = 30,
) -> dict[str, Any]:
    """Generic ArcGIS REST point query. Works for CAL FIRE, FEMA, ICNF, and any other
    ESRI MapServer/FeatureServer layer with public query access.

    Returns parsed JSON. Raises requests.HTTPError on failure.
    """
    url = f"{service_url}/{layer_id}/query"
    params = {
        "geometry": f"{lon},{lat}",
        "geometryType": "esriGeometryPoint",
        "inSR": "4326",
        "spatialRel": "esriSpatialRelIntersects",
        "outFields": out_fields,
        "returnGeometry": "false",
        "f": "json",
    }
    r = requests.get(url, params=params, timeout=timeout)
    r.raise_for_status()
    return r.json()
