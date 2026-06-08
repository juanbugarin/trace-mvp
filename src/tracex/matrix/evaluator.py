"""Rule loading and evaluation.

A rule has a `trigger` (boolean expression) and `requires` (list of constraints).
Triggers are evaluated against an EvaluationContext containing the site and a
dict of hazard observations keyed by hazard_type.

We use a restricted-eval pattern rather than full eval() for two reasons:
1. Rule files are repo-controlled but we want defense in depth.
2. It documents the variable namespace cleanly for the paper.

For v0 we use `simpleeval` if available, else a minimal subset of eval(). In the
1-month sprint, simpleeval is the right choice — it's a single-file dependency
designed exactly for this use case.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

try:
    from simpleeval import EvalWithCompoundTypes
    _HAS_SIMPLEEVAL = True
except ImportError:
    _HAS_SIMPLEEVAL = False


# ──────────────────────────────────────────────────────────────────────────────
# Loading
# ──────────────────────────────────────────────────────────────────────────────

def load_rules(path: str | Path) -> list[dict[str, Any]]:
    """Load a YAML rule corpus from disk."""
    p = Path(path)
    return yaml.safe_load(p.read_text())


def load_rules_for_jurisdiction(rules_dir: str | Path, jurisdiction: str) -> list[dict[str, Any]]:
    p = Path(rules_dir) / f"{jurisdiction}.yaml"
    return load_rules(p)


# ──────────────────────────────────────────────────────────────────────────────
# Context
# ──────────────────────────────────────────────────────────────────────────────

class _Dotted:
    """Wrap a dict so `obj.attr.subattr` works in eval expressions.

    The rule-language convention is `site.context.utilization`, not `site['context']['utilization']`.
    This keeps the rule files readable to non-programmers.
    """

    def __init__(self, data: dict[str, Any] | None):
        self._data = data or {}

    def __getattr__(self, key: str) -> Any:
        if key.startswith("_"):
            raise AttributeError(key)
        val = self._data.get(key)
        if isinstance(val, dict):
            return _Dotted(val)
        return val

    def __repr__(self) -> str:  # pragma: no cover
        return f"_Dotted({self._data!r})"


@dataclass
class EvaluationContext:
    """The namespace exposed to rule triggers."""
    site: _Dotted
    hazards: _Dotted

    @classmethod
    def build(cls, site_dict: dict[str, Any], observations: list[dict[str, Any]]) -> "EvaluationContext":
        hazards_by_type: dict[str, Any] = {}
        for obs in observations:
            hazards_by_type[obs["hazard_type"]] = obs
        return cls(site=_Dotted(site_dict), hazards=_Dotted(hazards_by_type))


# ──────────────────────────────────────────────────────────────────────────────
# Evaluation
# ──────────────────────────────────────────────────────────────────────────────

@dataclass
class RuleFiring:
    rule_id: str
    trigger_evidence: str
    requirements: list[dict[str, Any]] = field(default_factory=list)


def _eval_trigger(expression: str, ctx: EvaluationContext) -> bool:
    names = {"site": ctx.site, "hazards": ctx.hazards}
    if _HAS_SIMPLEEVAL:
        # EvalWithCompoundTypes (not the base SimpleEval) is required so that list
        # literals like `in ['Moderate', 'High']` are supported.
        evaluator = EvalWithCompoundTypes(names=names)
        return bool(evaluator.eval(expression))
    # Fallback: minimal eval with restricted builtins. Acceptable for v0 since
    # the rule files are repo-controlled.
    return bool(eval(expression, {"__builtins__": {}}, names))  # noqa: S307


def evaluate(
    rules: list[dict[str, Any]],
    ctx: EvaluationContext,
) -> list[RuleFiring]:
    firings: list[RuleFiring] = []
    for rule in rules:
        try:
            triggered = _eval_trigger(rule["trigger"], ctx)
        except (TypeError, KeyError) as e:
            # Legitimate "not fired": a comparison against a missing/None hazard
            # value (e.g. hazard type not observed at this site). Treat as not-fired.
            triggered = False
            evidence = f"trigger not evaluable (missing data): {e}"
        except Exception as e:  # noqa: BLE001
            # Anything else (e.g. a malformed expression, an unsupported feature)
            # is a BUG in the rule corpus, not a data condition. Surface it loudly
            # rather than silently dropping the rule.
            raise RuntimeError(
                f"Rule '{rule.get('id', '?')}' has an unevaluable trigger "
                f"{rule['trigger']!r}: {type(e).__name__}: {e}"
            ) from e
        else:
            evidence = f"trigger '{rule['trigger']}' evaluated true" if triggered else ""
        if triggered:
            firings.append(
                RuleFiring(
                    rule_id=rule["id"],
                    trigger_evidence=evidence,
                    requirements=rule["requires"],
                )
            )
    return firings


def build_requirement_profile(
    site_id: str,
    firings: list[RuleFiring],
) -> dict[str, Any]:
    """Aggregate fired rules into a RequirementProfile dict."""
    requirements: dict[str, dict[str, Any]] = {}
    for f in firings:
        for req in f.requirements:
            key = req["property"]
            if key not in requirements:
                requirements[key] = {
                    "property": req["property"],
                    "bsdd_ref": req.get("bsdd_ref"),
                    "constraint": req["constraint"],
                    "source_rules": [f.rule_id],
                }
            else:
                # Multiple rules touching the same property — record all sources.
                # Constraint conflict detection is a future-work item.
                requirements[key]["source_rules"].append(f.rule_id)

    return {
        "site_id": site_id,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "fired_rules": [
            {"rule_id": f.rule_id, "trigger_evidence": f.trigger_evidence}
            for f in firings
        ],
        "requirements": list(requirements.values()),
    }
