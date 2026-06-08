"""TRACE Streamlit demonstrator.

Run from the repo root:
    streamlit run src/trace/app/streamlit_app.py
"""

from __future__ import annotations

import json
import tempfile
from dataclasses import asdict
from pathlib import Path

import pandas as pd
import pydeck as pdk
import streamlit as st

from tracex.fetchers.base import Site
from tracex.fetchers.calfire_fhsz import CalFireFhszFetcher
from tracex.fetchers.fema_nfhl import FemaNfhlFetcher
from tracex.fetchers.icnf_ardidas import IcnfArdidasFetcher
from tracex.fetchers.pt_flood import PortugalFloodStub
from tracex.fetchers.pt_seismic import PortugalSeismicFetcher
from tracex.fetchers.usgs_designmaps import UsgsDesignMapsFetcher
from tracex.matrix.evaluator import (
    EvaluationContext,
    build_requirement_profile,
    evaluate,
    load_rules_for_jurisdiction,
)
from tracex.typologies.ranker import ScoringWeights, load_typologies, rank


REPO_ROOT = Path(__file__).resolve().parents[3]
SITES_DIR = REPO_ROOT / "data" / "sites"
RULES_DIR = REPO_ROOT / "data" / "rules"
TYPS_DIR = REPO_ROOT / "data" / "typologies"


st.set_page_config(page_title="TRACE", layout="wide")
st.title("TRACE — Territorial Requirements for Adaptive Construction Envelopes")
st.caption(
    "Schema-driven middleware: regional hazard data → machine-readable performance "
    "requirements → ranked construction typologies → IFC property set."
)

# ──────────────────────────────────────────────────────────────────────────────
# Sidebar: site selection
# ──────────────────────────────────────────────────────────────────────────────

with st.sidebar:
    st.header("Pilot site")
    sites = sorted([f.stem for f in SITES_DIR.glob("*.json")])
    selected = st.selectbox("Site", sites, index=0 if sites else None)
    if not selected:
        st.error(f"No sites found in {SITES_DIR}")
        st.stop()
    site = Site.from_json(SITES_DIR / f"{selected}.json")
    st.write(f"**{site.name}**")
    st.write(f"Jurisdiction: `{site.jurisdiction}`")
    st.write(f"Lat/Lon: {site.lat:.4f}, {site.lon:.4f}")

    st.divider()
    st.subheader("Scoring weights")
    w_haz = st.slider("Hazard performance", 0.0, 1.0, 0.5, 0.05)
    w_reg = st.slider("Regenerative capacity", 0.0, 1.0, 0.3, 0.05)
    w_sup = st.slider("Supply availability", 0.0, 1.0, 0.2, 0.05)
    weights = ScoringWeights(w_haz, w_reg, w_sup)

# ──────────────────────────────────────────────────────────────────────────────
# Atlas: fetch hazards
# ──────────────────────────────────────────────────────────────────────────────

st.subheader("Atlas — hazard observations")

observations = []
fetch_log = []


def _try_fetch(label: str, fetcher):
    try:
        obs = fetcher.fetch(site)
        observations.append(obs)
        val = obs["value"]
        display = val.get("categorical") or val.get("numeric")
        unit = val.get("unit", "")
        fetch_log.append((label, "ok", f"{display} {unit}".strip()))
    except Exception as e:  # noqa: BLE001
        fetch_log.append((label, f"error: {e}", None))


if site.jurisdiction == "california":
    _try_fetch("CAL FIRE FHSZ", CalFireFhszFetcher())
    _try_fetch("FEMA NFHL", FemaNfhlFetcher())
    _try_fetch("USGS Design Maps (ASCE 7-22)", UsgsDesignMapsFetcher())
elif site.jurisdiction == "portugal":
    _try_fetch("ICNF Áreas Ardidas", IcnfArdidasFetcher())
    _try_fetch("APA SNIAmb (stub)", PortugalFloodStub())
    _try_fetch("NP EN 1998-1 Anexo Nacional", PortugalSeismicFetcher())

col_map, col_log = st.columns([2, 1])
with col_map:
    deck = pdk.Deck(
        map_style="light",
        initial_view_state=pdk.ViewState(latitude=site.lat, longitude=site.lon, zoom=11),
        layers=[
            pdk.Layer(
                "ScatterplotLayer",
                data=[{"lat": site.lat, "lon": site.lon}],
                get_position="[lon, lat]",
                get_fill_color=[200, 30, 0, 180],
                get_radius=400,
            )
        ],
    )
    st.pydeck_chart(deck)

with col_log:
    st.write("**Fetcher log**")
    for source, status, val in fetch_log:
        icon = "✓" if status == "ok" else "⚠"
        st.write(f"{icon} `{source}` — {status} — `{val}`")
    if observations:
        with st.expander("Raw observation JSON"):
            st.json(observations)

st.caption(
    "All three hazards now wired to live data sources, except PT flood (APA / SNIAmb "
    "endpoint requires in-country verification — see `pt_flood.py` docstring)."
)

# ──────────────────────────────────────────────────────────────────────────────
# Requirements Matrix
# ──────────────────────────────────────────────────────────────────────────────

st.subheader("Requirements Matrix — fired rules")

site_dict = {
    "id": site.id,
    "jurisdiction": site.jurisdiction,
    "subjurisdiction": site.subjurisdiction,
    "context": site.context or {},
}

rules = load_rules_for_jurisdiction(RULES_DIR, site.jurisdiction)
ctx = EvaluationContext.build(site_dict, observations)
firings = evaluate(rules, ctx)
profile = build_requirement_profile(site.id, firings)

if firings:
    df = pd.DataFrame(
        [
            {"rule": f.rule_id, "requirements": ", ".join(r["property"] for r in f.requirements)}
            for f in firings
        ]
    )
    st.dataframe(df, use_container_width=True, hide_index=True)
    with st.expander("Full RequirementProfile JSON"):
        st.json(profile)
else:
    st.warning("No rules fired for this site. Check trigger expressions.")

# ──────────────────────────────────────────────────────────────────────────────
# Typology Ranking
# ──────────────────────────────────────────────────────────────────────────────

st.subheader("Ranked typologies")

typologies = load_typologies(TYPS_DIR)
rankings = rank(typologies, profile, jurisdiction=site.jurisdiction, weights=weights)

cards_per_row = 2
for i in range(0, len(rankings), cards_per_row):
    cols = st.columns(cards_per_row)
    for j, r in enumerate(rankings[i:i + cards_per_row]):
        with cols[j]:
            st.markdown(f"### {r.name}")
            st.caption(f"`{r.typology_id}` — {r.category}")
            st.metric("Total score", r.total_score)
            st.write(
                f"hazard {r.component_scores['hazard_performance']} · "
                f"regen {r.component_scores['regenerative']} · "
                f"supply {r.component_scores['supply']}"
            )
            if r.unmet_requirements:
                st.error("Unmet: " + "; ".join(r.unmet_requirements[:3]))
            elif r.caveats:
                st.info(f"{len(r.caveats)} requirement(s) not declared by typology")
            else:
                st.success("All declared requirements satisfied")

# ──────────────────────────────────────────────────────────────────────────────
# IFC Export
# ──────────────────────────────────────────────────────────────────────────────

st.subheader("IFC export — Pset_RegionalRequirements_TRACE")

st.caption("Reference module: 3.6 × 3.6 m bay (minimum-dwelling planning grid).")
module_height = st.radio(
    "Module height",
    [3.0, 2.4],
    format_func=lambda h: f"{h:g} m ({'floor-to-floor' if h == 3.0 else 'clear height'})",
    horizontal=True,
)

if st.button("Generate IFC"):
    try:
        from tracex.ifc_bridge.pset_writer import write_profile_to_ifc

        with tempfile.NamedTemporaryFile(delete=False, suffix=".ifc") as tmp:
            out = write_profile_to_ifc(
                profile, tmp.name, module_dims=(3.6, 3.6, module_height)
            )
        with open(out, "rb") as fh:
            st.download_button(
                "Download .ifc",
                fh,
                file_name=f"trace_{site.id}.ifc",
                mime="application/x-step",
            )
    except RuntimeError as e:
        st.error(str(e))
    except Exception as e:  # noqa: BLE001
        st.error(f"IFC export failed: {e}")
