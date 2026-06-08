"""CAL FIRE Fire Hazard Severity Zone fetcher.

Source: California Department of Forestry and Fire Protection (CAL FIRE),
Fire and Resource Assessment Program (FRAP).

Service: https://services.gis.ca.gov/arcgis/rest/services/Environment/Fire_Severity_Zones/MapServer
- Layer 0: SRA (State Responsibility Area) FHSZ — effective 2024-04-01
- Layer 1: LRA (Local Responsibility Area) recommended FHSZ — 2025 phases
- Layer 2: Federal Responsibility Area FHSZ

A point will typically intersect exactly one of these. We query 0 then 1 then 2 and
return the first hit. The hazard class is in the attribute `HAZ_CLASS` (some layers
may differ — see attribute mapping below).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from .base import HazardFetcher, Site, query_esri_rest_point


class CalFireFhszFetcher(HazardFetcher):
    hazard_type = "wildfire"
    agency = "CAL FIRE / Office of the State Fire Marshal"
    dataset = "Fire Hazard Severity Zones (FHSZ)"
    base_url = (
        "https://services.gis.ca.gov/arcgis/rest/services/"
        "Environment/Fire_Severity_Zones/MapServer"
    )
    # Attribute name varies slightly by layer; we check both.
    haz_class_fields = ("HAZ_CLASS", "FHSZ", "FHSZ_DESCRIPTION")

    def fetch(self, site: Site) -> dict[str, Any]:
        if site.jurisdiction != "california":
            raise ValueError(f"CalFireFhszFetcher only supports California sites; got {site.jurisdiction}")

        last_raw = None
        for layer_id, layer_label in [(0, "SRA"), (1, "LRA"), (2, "FRA")]:
            try:
                data = query_esri_rest_point(self.base_url, layer_id, site.lon, site.lat)
            except Exception as e:  # noqa: BLE001
                last_raw = {"error": str(e), "layer": layer_label}
                continue
            features = data.get("features", [])
            if not features:
                last_raw = {"layer": layer_label, "empty": True}
                continue
            attrs = features[0].get("attributes", {})
            haz_class = next(
                (attrs[f] for f in self.haz_class_fields if f in attrs and attrs[f]),
                None,
            )
            if haz_class is None:
                last_raw = {"layer": layer_label, "attrs": attrs}
                continue
            return self._envelope(
                site,
                value={"categorical": str(haz_class).strip()},
                raw={"layer": layer_label, "attributes": attrs},
            )

        # No layer returned a hit. Encode this as a "None" reading rather than failing —
        # the site simply isn't in a designated FHSZ. The rule evaluator handles this.
        return self._envelope(
            site,
            value={"categorical": None},
            raw={"diagnostic": last_raw, "note": "no FHSZ polygon at point"},
        )


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Fetch CAL FIRE FHSZ for a site.")
    p.add_argument("--site", required=True, help="Site id (e.g. 'palisades')")
    p.add_argument(
        "--sites-dir",
        default="data/sites",
        help="Path to sites directory.",
    )
    args = p.parse_args(argv)

    site_path = Path(args.sites_dir) / f"{args.site}.json"
    if not site_path.exists():
        print(f"Site file not found: {site_path}", file=sys.stderr)
        return 2

    site = Site.from_json(site_path)
    fetcher = CalFireFhszFetcher()
    obs = fetcher.fetch(site)
    print(json.dumps(obs, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
