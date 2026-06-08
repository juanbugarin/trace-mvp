"""FEMA National Flood Hazard Layer fetcher.

Source: Federal Emergency Management Agency, National Flood Insurance Program.
Service: https://hazards.fema.gov/arcgis/rest/services/public/NFHL/MapServer
Layer 28 ("Flood Hazard Zones") returns FLD_ZONE codes:
  - A, AE, AH, AO, AR, A99   — 1% annual chance (SFHA, riverine)
  - V, VE                    — 1% annual chance with wave action (SFHA, coastal)
  - X                        — outside SFHA (minimal risk)
  - D                        — undetermined risk
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from .base import HazardFetcher, Site, query_esri_rest_point


SFHA_ZONES = {"A", "AE", "AH", "AO", "AR", "A99", "V", "VE"}


class FemaNfhlFetcher(HazardFetcher):
    hazard_type = "flood"
    agency = "FEMA"
    dataset = "National Flood Hazard Layer (Flood Hazard Zones, Layer 28)"
    base_url = "https://hazards.fema.gov/arcgis/rest/services/public/NFHL/MapServer"
    layer_id = 28

    def fetch(self, site: Site) -> dict[str, Any]:
        if site.jurisdiction != "california":
            raise ValueError(f"FemaNfhlFetcher only supports US sites; got {site.jurisdiction}")

        try:
            data = query_esri_rest_point(self.base_url, self.layer_id, site.lon, site.lat)
        except Exception as e:  # noqa: BLE001
            return self._envelope(
                site,
                value={"categorical": None},
                raw={"error": str(e)},
            )

        features = data.get("features", [])
        if not features:
            # No NFHL polygon at point — typically means outside mapped area, treat as X.
            return self._envelope(
                site,
                value={"categorical": "X", "numeric": None},
                raw={"note": "no NFHL polygon — assumed outside SFHA"},
            )

        attrs = features[0].get("attributes", {})
        fld_zone = attrs.get("FLD_ZONE")
        zone_subty = attrs.get("ZONE_SUBTY")
        in_sfha = fld_zone in SFHA_ZONES

        return self._envelope(
            site,
            value={
                "categorical": fld_zone,
                "unit": "FEMA flood zone code",
            },
            raw={
                "attributes": attrs,
                "subtype": zone_subty,
                "in_sfha": in_sfha,
            },
        )


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Fetch FEMA NFHL flood zone for a site.")
    p.add_argument("--site", required=True)
    p.add_argument("--sites-dir", default="data/sites")
    args = p.parse_args(argv)

    site_path = Path(args.sites_dir) / f"{args.site}.json"
    if not site_path.exists():
        print(f"Site file not found: {site_path}", file=sys.stderr)
        return 2
    site = Site.from_json(site_path)
    obs = FemaNfhlFetcher().fetch(site)
    print(json.dumps(obs, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
