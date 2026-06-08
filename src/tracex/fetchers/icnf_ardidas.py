"""ICNF Áreas Ardidas (burn perimeter) fetcher.

Source: Instituto da Conservação da Natureza e das Florestas (ICNF), Portugal.
The dataset records burn perimeters annually since 1975. A point intersecting any
recent perimeter indicates direct WUI fire exposure history.

IMPORTANT — what this measures, and what it does NOT:
This dataset is a RETROSPECTIVE RECORD of burned areas (fire history). It is NOT a
predictive fire-hazard classification. This matters for the comparative study,
because the California-side wildfire layer (CAL FIRE FHSZ) IS a hazard
classification (Moderate / High / Very High). Comparing them directly is an
apples-to-oranges asymmetry that must be acknowledged.

The correct Portuguese analog to FHSZ is the ICNF/DGT *Carta de Perigosidade de
Incendio Rural* (rural fire-danger map), a predictive hazard-severity layer. A v1
TODO is to add a `icnf_perigosidade` fetcher as the FHSZ-equivalent, and keep this
Áreas Ardidas fetcher as a complementary "fire history" signal. Until then, the
paper must state that the PT wildfire input is burn history, not hazard severity.

Service: https://sigservices.icnf.pt/server/rest/services/BDG/areas_ardidas/MapServer
The MapServer exposes multiple layers, one per year/period. For v0 we query a
fixed set of recent layers and return whether the point fell in any burn perimeter.
(Full layer enumeration left for future iteration — note that the layer IDs below
are provisional and may not cover the 2018 Monchique fire; verify against the live
MapServer/layers listing.)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from .base import HazardFetcher, Site, query_esri_rest_point


class IcnfArdidasFetcher(HazardFetcher):
    hazard_type = "wildfire"
    agency = "ICNF, I.P."
    dataset = "Áreas Ardidas (Portugal continental, 1975–presente)"
    base_url = (
        "https://sigservices.icnf.pt/server/rest/services/"
        "BDG/areas_ardidas/MapServer"
    )

    # Layer IDs — these are the documented layers for the MapServer.
    # If ICNF reorganizes the service, adjust here.
    # Layer order roughly: most-recent first.
    candidate_layers: tuple[tuple[int, str], ...] = (
        (0, "areas_ardidas_recent"),
        (14, "areas_ardidas_1975_1989"),
    )

    def fetch(self, site: Site) -> dict[str, Any]:
        if site.jurisdiction != "portugal":
            raise ValueError(f"IcnfArdidasFetcher only supports Portugal sites; got {site.jurisdiction}")

        burn_hits: list[dict[str, Any]] = []
        last_raw = None
        for layer_id, layer_label in self.candidate_layers:
            try:
                data = query_esri_rest_point(self.base_url, layer_id, site.lon, site.lat)
            except Exception as e:  # noqa: BLE001
                last_raw = {"error": str(e), "layer": layer_label}
                continue
            features = data.get("features", [])
            if features:
                burn_hits.append({"layer": layer_label, "attributes": features[0].get("attributes", {})})

        if burn_hits:
            # Prefer most recent layer (first in candidate_layers).
            return self._envelope(
                site,
                value={
                    "categorical": "burn-perimeter-recorded",
                    "numeric": float(len(burn_hits)),
                    "unit": "burn_perimeters_intersected",
                },
                raw={
                    "hits": burn_hits,
                    "measure": "burn_history",
                    "note": (
                        "This dataset records HISTORICAL burned-area perimeters, not a "
                        "predictive fire-hazard classification. A hit means the point fell "
                        "inside a mapped burn perimeter; it is evidence of past fire, not a "
                        "hazard severity score. The CA-side analog (FHSZ) is a hazard "
                        "classification — see module docstring."
                    ),
                },
            )

        return self._envelope(
            site,
            value={"categorical": "no-burn-perimeter-recorded"},
            raw={
                "diagnostic": last_raw,
                "measure": "burn_history",
                "note": (
                    "No burned-area polygon intersects the query point. This is the ABSENCE "
                    "OF A RECORDED BURN PERIMETER at this point, NOT an absence of wildfire "
                    "risk. For a predictive hazard measure comparable to CA FHSZ, use the "
                    "ICNF/DGT Carta de Perigosidade de Incendio Rural (see module docstring)."
                ),
            },
        )


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Fetch ICNF Áreas Ardidas for a site.")
    p.add_argument("--site", required=True)
    p.add_argument("--sites-dir", default="data/sites")
    args = p.parse_args(argv)

    site_path = Path(args.sites_dir) / f"{args.site}.json"
    if not site_path.exists():
        print(f"Site file not found: {site_path}", file=sys.stderr)
        return 2

    site = Site.from_json(site_path)
    fetcher = IcnfArdidasFetcher()
    obs = fetcher.fetch(site)
    print(json.dumps(obs, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
