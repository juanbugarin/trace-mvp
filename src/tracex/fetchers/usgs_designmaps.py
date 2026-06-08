"""USGS Seismic Design Maps web service fetcher.

Source: U.S. Geological Survey, in collaboration with ASCE.
Service: https://earthquake.usgs.gov/ws/designmaps/asce7-22.json

Unlike the other fetchers in this package, this is a plain JSON web service rather
than an ArcGIS REST FeatureService — it does forward computation, returning
risk-targeted seismic design parameters (SDS, SD1, PGA, and the Seismic Design
Category SDC) for a given lat/lon, risk category (I-IV), and site class (A-E).

For TRACE v0 we hardcode Risk Category II (typical residential/light commercial)
and Site Class D (default per ASCE 7 when no geotechnical data is available).
A future iteration should source Site Class from local soils data.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import requests

from .base import HazardFetcher, Site


class UsgsDesignMapsFetcher(HazardFetcher):
    hazard_type = "seismic"
    agency = "USGS"
    dataset = "Seismic Design Maps (ASCE 7-22)"
    base_url = "https://earthquake.usgs.gov/ws/designmaps/asce7-22.json"

    def __init__(self, risk_category: str = "II", site_class: str = "D"):
        self.risk_category = risk_category
        self.site_class = site_class

    def fetch(self, site: Site) -> dict[str, Any]:
        if site.jurisdiction != "california":
            raise ValueError(f"UsgsDesignMapsFetcher only supports US sites; got {site.jurisdiction}")

        params = {
            "latitude": site.lat,
            "longitude": site.lon,
            "riskCategory": self.risk_category,
            "siteClass": self.site_class,
            "title": f"TRACE-{site.id}",
        }
        try:
            r = requests.get(self.base_url, params=params, timeout=30)
            r.raise_for_status()
            data = r.json()
        except Exception as e:  # noqa: BLE001
            return self._envelope(
                site,
                value={"numeric": None, "unit": "g"},
                raw={"error": str(e)},
            )

        response = data.get("response", {}).get("data", {})
        # ASCE 7-22 returns pgam (and sds/sd1); older endpoints return pga.
        # Prefer pga, fall back to pgam, then derive nothing further.
        pga = response.get("pga")
        if pga is None:
            pga = response.get("pgam")
        sds = response.get("sds")
        # Seismic Design Category: prefer the governing 'sdc', fall back to the
        # short-period sdcs, then the 1-second sdc1.
        sdc = response.get("sdc") or response.get("sdcs") or response.get("sdc1")

        return self._envelope(
            site,
            value={
                "numeric": pga,
                "unit": "g",
                "categorical": sdc,  # Seismic Design Category — directly used by rules
            },
            raw={
                "sds": sds,
                "sd1": response.get("sd1"),
                "pga": response.get("pga"),
                "pgam": response.get("pgam"),
                "sdc_full": response.get("sdc"),
                "sdcs": response.get("sdcs"),
                "risk_category": self.risk_category,
                "site_class": self.site_class,
                "full_response": data,
            },
        )


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Fetch USGS seismic design params for a site.")
    p.add_argument("--site", required=True)
    p.add_argument("--sites-dir", default="data/sites")
    p.add_argument("--risk-category", default="II", choices=["I", "II", "III", "IV"])
    p.add_argument("--site-class", default="D", choices=["A", "B", "C", "D", "E"])
    args = p.parse_args(argv)

    site_path = Path(args.sites_dir) / f"{args.site}.json"
    if not site_path.exists():
        print(f"Site file not found: {site_path}", file=sys.stderr)
        return 2
    site = Site.from_json(site_path)
    fetcher = UsgsDesignMapsFetcher(risk_category=args.risk_category, site_class=args.site_class)
    obs = fetcher.fetch(site)
    print(json.dumps(obs, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
