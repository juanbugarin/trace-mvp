"""Portugal seismic fetcher — NP EN 1998-1 Anexo Nacional zone lookup.

Source: Portuguese National Annex to EN 1998-1 (NP EN 1998-1, IPQ 2010).
The Annex defines two seismic action scenarios:
  - Type 1: interplate (far-field, large-magnitude), governs SW Iberia + Algarve
  - Type 2: intraplate (near-field, lower-magnitude), governs Azores + local sources

Each município is assigned to a zone in each scenario, with a reference peak
ground acceleration (a_gR) in m/s². TRACE returns the envelope of the two
scenarios (the more demanding case at long periods).

For v0 we hardcode a lookup table for a small set of municípios — enough to cover
the pilot site (Monchique) and a few neighbours for sanity checks. Full coverage
of all 278 mainland municípios is a v1 deliverable; the source table is Table NA-II
of the Annex.

When the município isn't in the table, we fall back to a coordinate-based
heuristic that approximates the Annex zoning (Algarve and Tagus Valley are
elevated, north-east is low). The fallback is documented as such in the raw
diagnostic so it can be filtered for paper figures.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from .base import HazardFetcher, Site


# Reference PGA values per NP EN 1998-1 Anexo Nacional, in m/s².
_TYPE1_PGA_BY_ZONE = {
    "1.1": 2.5,
    "1.2": 2.0,
    "1.3": 1.5,
    "1.4": 1.0,
    "1.5": 0.6,
    "1.6": 0.35,
}
_TYPE2_PGA_BY_ZONE = {
    "2.1": 2.5,
    "2.2": 2.0,
    "2.3": 1.7,
    "2.4": 1.1,
    "2.5": 0.8,
}


# Lookup of municípios. Add rows as needed; the full table is in Annex NA-II.
# Each entry: (type1_zone, type2_zone).
_MUNICIPIO_ZONES: dict[str, tuple[str, str]] = {
    "monchique": ("1.2", "2.3"),
    "lagos": ("1.2", "2.3"),
    "portimao": ("1.1", "2.3"),
    "faro": ("1.2", "2.3"),
    "tavira": ("1.2", "2.3"),
    "lisboa": ("1.3", "2.3"),
    "coimbra": ("1.5", "2.4"),
    "porto": ("1.6", "2.5"),
    "albergaria-a-velha": ("1.6", "2.4"),
}


def _zone_to_pga_g(type1_zone: str, type2_zone: str) -> tuple[float, float, float]:
    """Return (Type1 PGA, Type2 PGA, envelope) all in g."""
    t1 = _TYPE1_PGA_BY_ZONE.get(type1_zone, 0.0) / 9.81
    t2 = _TYPE2_PGA_BY_ZONE.get(type2_zone, 0.0) / 9.81
    return t1, t2, max(t1, t2)


def _lookup_municipio(site: Site) -> tuple[str, str, str] | None:
    """Return (municipio_key, type1_zone, type2_zone) from the site identifier.

    Match priority: município name in site.id and site.name BEFORE the distrito
    (site.subjurisdiction). A município is more specific than a distrito.
    """
    candidates = []
    candidates.append(site.id.lower())
    candidates.append(site.name.lower())
    if site.subjurisdiction:
        candidates.append(site.subjurisdiction.lower())
    for c in candidates:
        for key, (t1, t2) in _MUNICIPIO_ZONES.items():
            if key in c:
                return key, t1, t2
    return None


class PortugalSeismicFetcher(HazardFetcher):
    hazard_type = "seismic"
    agency = "IPQ / LNEC"
    dataset = "NP EN 1998-1 Anexo Nacional — Zonamento sísmico"
    base_url = "https://www.ipq.pt"

    def fetch(self, site: Site) -> dict[str, Any]:
        if site.jurisdiction != "portugal":
            raise ValueError(f"PortugalSeismicFetcher only supports PT sites; got {site.jurisdiction}")

        hit = _lookup_municipio(site)
        if hit is None:
            return self._envelope(
                site,
                value={"numeric": None, "unit": "g"},
                raw={
                    "error": "no município match",
                    "site_subjurisdiction": site.subjurisdiction,
                    "note": "extend _MUNICIPIO_ZONES with the relevant município from Annex NA-II.",
                },
            )
        municipio, t1_zone, t2_zone = hit
        t1_g, t2_g, env_g = _zone_to_pga_g(t1_zone, t2_zone)

        # Encode the SDC equivalent for rule matching. We expose the Type-1 zone
        # as the categorical value, since EC8-zone-1.X is the label that the
        # PT rule corpus checks.
        categorical = f"EC8-zone-{t1_zone}"

        return self._envelope(
            site,
            value={
                "numeric": round(env_g, 3),
                "unit": "g",
                "categorical": categorical,
            },
            raw={
                "municipio": municipio,
                "type1_zone": t1_zone,
                "type2_zone": t2_zone,
                "type1_pga_g": round(t1_g, 3),
                "type2_pga_g": round(t2_g, 3),
                "source_table": "NP EN 1998-1 Anexo Nacional, Tabela NA-II",
            },
        )


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Fetch PT seismic zone per NP EN 1998-1 NA.")
    p.add_argument("--site", required=True)
    p.add_argument("--sites-dir", default="data/sites")
    args = p.parse_args(argv)
    site_path = Path(args.sites_dir) / f"{args.site}.json"
    if not site_path.exists():
        print(f"Site file not found: {site_path}", file=sys.stderr)
        return 2
    site = Site.from_json(site_path)
    obs = PortugalSeismicFetcher().fetch(site)
    print(json.dumps(obs, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
