"""Smoke tests — verify the matrix and ranker work end-to-end with stub observations.

Run from repo root:
    python -m pytest tests/ -v
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tracex.fetchers.base import Site
from tracex.matrix.evaluator import (
    EvaluationContext,
    build_requirement_profile,
    evaluate,
    load_rules_for_jurisdiction,
)
from tracex.typologies.ranker import load_typologies, rank


REPO = Path(__file__).resolve().parents[1]


@pytest.fixture
def palisades():
    return Site.from_json(REPO / "data" / "sites" / "palisades.json")


@pytest.fixture
def monchique():
    return Site.from_json(REPO / "data" / "sites" / "monchique.json")


def _ctx_for(site: Site, wildfire_value, seismic_g: float, seismic_cat: str | None = None):
    site_dict = {
        "id": site.id,
        "jurisdiction": site.jurisdiction,
        "subjurisdiction": site.subjurisdiction,
        "context": site.context or {},
    }
    seismic_value: dict = {"numeric": seismic_g, "unit": "g"}
    if seismic_cat:
        seismic_value["categorical"] = seismic_cat
    obs = [
        {
            "site_id": site.id,
            "hazard_type": "wildfire",
            "source": {"agency": "test", "dataset": "test", "url": "http://test"},
            "fetched_at": "test",
            "value": {"categorical": wildfire_value},
        },
        {
            "site_id": site.id,
            "hazard_type": "seismic",
            "source": {"agency": "test", "dataset": "test", "url": "http://test"},
            "fetched_at": "test",
            "value": seismic_value,
        },
        {
            "site_id": site.id,
            "hazard_type": "flood",
            "source": {"agency": "test", "dataset": "test", "url": "http://test"},
            "fetched_at": "test",
            "value": {"categorical": "X"},
        },
    ]
    return EvaluationContext.build(site_dict, obs)


def test_palisades_very_high_fhsz_fires_wui_rules(palisades):
    rules = load_rules_for_jurisdiction(REPO / "data" / "rules", "california")
    ctx = _ctx_for(palisades, wildfire_value="Very High", seismic_g=0.85, seismic_cat="D")
    firings = evaluate(rules, ctx)
    fired_ids = {f.rule_id for f in firings}
    assert "CBC-7A-704A.1" in fired_ids
    assert "CBC-7A-705A.2" in fired_ids
    assert "ASCE7-12-seismic-D" in fired_ids


def test_monchique_residential_fires_scie_rules(monchique):
    rules = load_rules_for_jurisdiction(REPO / "data" / "rules", "portugal")
    ctx = _ctx_for(monchique, wildfire_value="burned", seismic_g=0.35)
    firings = evaluate(rules, ctx)
    fired_ids = {f.rule_id for f in firings}
    assert "SCIE-DL220-art15-residential" in fired_ids
    assert "PMDFCI-faixa-gestao-combustivel" in fired_ids
    assert "EC8-seismic-faro" in fired_ids


def test_ranking_returns_typologies_sorted(palisades):
    rules = load_rules_for_jurisdiction(REPO / "data" / "rules", "california")
    ctx = _ctx_for(palisades, "Very High", 0.85, seismic_cat="D")
    firings = evaluate(rules, ctx)
    profile = build_requirement_profile(palisades.id, firings)

    typs = load_typologies(REPO / "data" / "typologies")
    rankings = rank(typs, profile, jurisdiction="california")

    assert len(rankings) == len(typs)
    assert len(rankings) >= 5  # at least the v0 library
    # Scores should be non-increasing.
    for a, b in zip(rankings, rankings[1:]):
        assert a.total_score >= b.total_score


def test_ranking_differs_by_site(palisades, monchique):
    """The core comparative claim: same library, different sites → different *compliance outcomes*.

    The schema's job is to discriminate between regulatory contexts. We assert that
    at least one typology passes hard checks in one site but not the other.
    """
    typs = load_typologies(REPO / "data" / "typologies")

    rules_ca = load_rules_for_jurisdiction(REPO / "data" / "rules", "california")
    rules_pt = load_rules_for_jurisdiction(REPO / "data" / "rules", "portugal")

    profile_ca = build_requirement_profile(
        palisades.id, evaluate(rules_ca, _ctx_for(palisades, "Very High", 0.85, "D"))
    )
    profile_pt = build_requirement_profile(
        monchique.id, evaluate(rules_pt, _ctx_for(monchique, "burned", 0.20))
    )

    rank_ca = {r.typology_id: r for r in rank(typs, profile_ca, "california")}
    rank_pt = {r.typology_id: r for r in rank(typs, profile_pt, "portugal")}

    # Rammed earth + cork should pass in PT (low Algarve seismic) but fail in CA (high seismic).
    re_ca_unmet = bool(rank_ca["rammed-earth-cork"].unmet_requirements)
    re_pt_unmet = bool(rank_pt["rammed-earth-cork"].unmet_requirements)
    assert re_ca_unmet and not re_pt_unmet, (
        "Expected rammed earth to be disqualified in Palisades and acceptable in Monchique. "
        f"CA unmet: {rank_ca['rammed-earth-cork'].unmet_requirements}; "
        f"PT unmet: {rank_pt['rammed-earth-cork'].unmet_requirements}"
    )


def test_pt_seismic_lookup_monchique():
    """Offline-only check: Monchique resolves to Type-1 zone 1.2 in the Annex table."""
    from tracex.fetchers.pt_seismic import PortugalSeismicFetcher
    from tracex.fetchers.base import Site
    site = Site.from_json(REPO / "data" / "sites" / "monchique.json")
    obs = PortugalSeismicFetcher().fetch(site)
    assert obs["value"]["categorical"] == "EC8-zone-1.2"
    assert obs["value"]["numeric"] is not None
    assert obs["value"]["numeric"] > 0.15  # ~0.2g
    assert obs["raw"]["municipio"] == "monchique"


def test_clt_passes_palisades_with_jurisdiction_tagged_sdc():
    """After the schema fix, CLT should be a viable Palisades option."""
    from tracex.fetchers.base import Site
    palisades = Site.from_json(REPO / "data" / "sites" / "palisades.json")
    rules = load_rules_for_jurisdiction(REPO / "data" / "rules", "california")
    ctx = _ctx_for(palisades, "Very High", 0.85, seismic_cat="D")
    firings = evaluate(rules, ctx)
    profile = build_requirement_profile(palisades.id, firings)
    typs = load_typologies(REPO / "data" / "typologies")
    rankings = rank(typs, profile, "california")
    clt = next(r for r in rankings if r.typology_id == "clt-panel")
    assert not clt.unmet_requirements, f"CLT should pass; unmet: {clt.unmet_requirements}"
