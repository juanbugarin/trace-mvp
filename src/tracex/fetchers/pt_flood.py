"""Portugal flood fetcher — APA / SNIAmb (work in progress).

Source: Agência Portuguesa do Ambiente (APA), Sistema Nacional de Informação de
Ambiente (SNIAmb), in implementation of EU Directive 2007/60/CE (Floods Directive)
transposed by DL 115/2010.

Status: STUB — endpoint requires in-country verification.

The Floods Directive deliverables (mapas de zonas inundáveis, mapas de perigosidade,
mapas de risco) are published by APA but the public REST endpoints vary by river
basin and are not consistently documented. To complete this fetcher:

1. Identify the relevant Plano de Gestão dos Riscos de Inundações (PGRI) for the
   river basin containing the site (e.g. RH 8 — Ribeiras do Algarve for Monchique).
2. Find the corresponding ArcGIS REST FeatureServer URL via:
       https://sniamb.apambiente.pt/  → SNIAmb GeoViewer → Layer info.
3. Identify the layer ID for "perigosidade de inundação" with attributes for
   return period (e.g. T100, T1000) and depth class.
4. Update `base_url`, `layer_id`, and the attribute mapping below.

Until then this fetcher returns a stub observation with categorical "low" and the
TODO recorded in the raw diagnostic. The Streamlit UI flags it as WIP.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from .base import HazardFetcher, Site


class PortugalFloodStub(HazardFetcher):
    hazard_type = "flood"
    agency = "APA / SNIAmb (stub)"
    dataset = "Cartas de Perigosidade de Inundação (Floods Directive) — TODO"
    base_url = "https://sniamb.apambiente.pt/"

    def fetch(self, site: Site) -> dict[str, Any]:
        if site.jurisdiction != "portugal":
            raise ValueError(f"PortugalFloodStub only supports PT sites; got {site.jurisdiction}")
        return self._envelope(
            site,
            value={"categorical": "low"},
            raw={
                "stub": True,
                "todo": (
                    "Implement live APA / SNIAmb endpoint. See module docstring "
                    "for the steps. Until then, treat as low-risk default."
                ),
                "site_id": site.id,
            },
        )


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Fetch PT flood hazard (stub).")
    p.add_argument("--site", required=True)
    p.add_argument("--sites-dir", default="data/sites")
    args = p.parse_args(argv)
    site_path = Path(args.sites_dir) / f"{args.site}.json"
    if not site_path.exists():
        print(f"Site file not found: {site_path}", file=sys.stderr)
        return 2
    site = Site.from_json(site_path)
    obs = PortugalFloodStub().fetch(site)
    print(json.dumps(obs, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
