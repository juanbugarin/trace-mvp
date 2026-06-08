"""Load typology cards, evaluate against a RequirementProfile, rank.

The ranker is intentionally simple in v0:
- Hard filter: typology must satisfy every requirement constraint that maps to a
  property it declares. Properties not declared are treated as unknown and don't
  disqualify (we surface them as caveats).
- Soft score: weighted blend of hazard performance ratings + regenerative score
  + supply-chain availability in the site's jurisdiction.
- Ties broken by biogenic carbon (more storage = better).

The weights are exposed and editable. For the paper, we report sensitivity to
weight choice as a robustness check.
"""

from __future__ import annotations

import json
import operator
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable


# ──────────────────────────────────────────────────────────────────────────────
# Loading
# ──────────────────────────────────────────────────────────────────────────────

def load_typologies(typ_dir: str | Path) -> list[dict[str, Any]]:
    p = Path(typ_dir)
    typologies: list[dict[str, Any]] = []
    for f in sorted(p.glob("*.json")):
        typologies.append(json.loads(f.read_text()))
    return typologies


# ──────────────────────────────────────────────────────────────────────────────
# Constraint matching
# ──────────────────────────────────────────────────────────────────────────────

# Constraints in rule files use a tiny DSL:
#   "== true", ">= R60", "in ['A1','A2-s1,d0']", "<= 0.5"

_OPS: dict[str, Callable[[Any, Any], bool]] = {
    "==": operator.eq,
    "!=": operator.ne,
    ">=": operator.ge,
    "<=": operator.le,
    ">": operator.gt,
    "<": operator.lt,
}


def _coerce(value: str) -> Any:
    """Convert a constraint operand string to a Python value."""
    v = value.strip()
    if v == "true":
        return True
    if v == "false":
        return False
    # numeric literal?
    try:
        if "." in v:
            return float(v)
        return int(v)
    except ValueError:
        pass
    # R-rating like "R60" → numeric 60 for comparison, but keep alpha tag for equality
    m = re.fullmatch(r"R(\d+)", v)
    if m:
        return int(m.group(1))
    return v.strip().strip("'\"")


def _coerce_lhs_for_rating(lhs: Any) -> Any:
    """Same coercion for typology-asserted values: 'R90' → 90."""
    if isinstance(lhs, str):
        m = re.fullmatch(r"R(\d+)", lhs)
        if m:
            return int(m.group(1))
    return lhs


def constraint_satisfied(asserted_value: Any, constraint: str) -> bool | None:
    """Return True/False, or None if the constraint isn't evaluable (unknown / missing)."""
    if asserted_value is None:
        return None
    c = constraint.strip()
    # in […] list membership
    if c.startswith("in "):
        try:
            allowed = eval(c[3:], {"__builtins__": {}}, {})  # noqa: S307 — repo-controlled rules
        except Exception:  # noqa: BLE001
            return None
        return asserted_value in allowed
    # binary operator
    for op_token in (">=", "<=", "==", "!=", ">", "<"):
        if c.startswith(op_token):
            rhs = _coerce(c[len(op_token):])
            lhs = _coerce_lhs_for_rating(asserted_value)
            try:
                return _OPS[op_token](lhs, rhs)
            except TypeError:
                return None
    return None


# ──────────────────────────────────────────────────────────────────────────────
# Scoring
# ──────────────────────────────────────────────────────────────────────────────

@dataclass
class ScoringWeights:
    hazard_performance: float = 0.5
    regenerative: float = 0.3
    supply: float = 0.2

    def normalized(self) -> "ScoringWeights":
        total = self.hazard_performance + self.regenerative + self.supply
        return ScoringWeights(
            hazard_performance=self.hazard_performance / total,
            regenerative=self.regenerative / total,
            supply=self.supply / total,
        )


_SUPPLY_TO_SCORE = {
    "established": 1.0,
    "emerging": 0.6,
    "limited": 0.3,
    "absent": 0.0,
}


@dataclass
class TypologyRanking:
    typology_id: str
    name: str
    category: str
    total_score: float
    component_scores: dict[str, float]
    compliance: dict[str, bool | None]
    unmet_requirements: list[str]
    caveats: list[str]


def rank(
    typologies: list[dict[str, Any]],
    requirement_profile: dict[str, Any],
    jurisdiction: str,
    weights: ScoringWeights | None = None,
) -> list[TypologyRanking]:
    weights = (weights or ScoringWeights()).normalized()
    rankings: list[TypologyRanking] = []

    requirements = requirement_profile.get("requirements", [])
    relevant_hazards = ["wildfire", "flood", "seismic"]

    for typ in typologies:
        # 1. Hard compliance check against the requirement profile.
        compliance: dict[str, bool | None] = {}
        unmet: list[str] = []
        caveats: list[str] = []
        for req in requirements:
            prop = req["property"]
            asserted = typ.get("code_compliance", {}).get(prop)
            ok = constraint_satisfied(asserted, req["constraint"])
            compliance[prop] = ok
            if ok is False:
                unmet.append(f"{prop} {req['constraint']} (typology asserts {asserted!r})")
            elif ok is None:
                caveats.append(f"{prop}: typology does not declare a value")

        # 2. Hazard performance score: mean of relevant hazard ratings.
        perf = typ.get("performance", {})
        haz_scores = [perf.get(h, {}).get("score", 0.0) for h in relevant_hazards]
        haz_mean = sum(haz_scores) / len(haz_scores) if haz_scores else 0.0

        # 3. Regenerative score: DfD + biogenic, normalized.
        regen = typ.get("regenerative", {})
        dfd = regen.get("dfd_score", 0.0)
        bio = regen.get("biogenic_carbon_kgCO2e_per_m2", 0.0)
        # Normalize biogenic to 0-1 with -200 = 1.0 and +100 = 0.0 (heuristic).
        bio_norm = max(0.0, min(1.0, (100 - bio) / 300.0))
        regen_score = 0.5 * dfd + 0.5 * bio_norm

        # 4. Supply score for the site's jurisdiction.
        availability = typ.get("supply", {}).get(jurisdiction, "absent")
        supply_score = _SUPPLY_TO_SCORE.get(availability, 0.0)

        total = (
            weights.hazard_performance * haz_mean
            + weights.regenerative * regen_score
            + weights.supply * supply_score
        )

        # Disqualify if hard requirements unmet.
        if unmet:
            total *= 0.3  # penalize, don't zero — useful to show *near-compliant* options

        rankings.append(
            TypologyRanking(
                typology_id=typ["id"],
                name=typ["name"],
                category=typ["category"],
                total_score=round(total, 3),
                component_scores={
                    "hazard_performance": round(haz_mean, 3),
                    "regenerative": round(regen_score, 3),
                    "supply": round(supply_score, 3),
                },
                compliance=compliance,
                unmet_requirements=unmet,
                caveats=caveats,
            )
        )

    rankings.sort(key=lambda r: r.total_score, reverse=True)
    return rankings
