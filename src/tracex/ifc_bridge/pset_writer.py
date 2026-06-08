"""Write Pset_RegionalRequirements to an IFC reference module.

The proposed property set name is `Pset_RegionalRequirements_TRACE`. In a mature
version this would be registered as a buildingSMART Data Dictionary (bSDD) entry
and proposed for inclusion in IFC. For v0 we attach it as a custom Pset on an
`IfcBuildingElementProxy` representing the reference module.

The function works in two modes:
1. If `template_ifc_path` is provided, load that file and add the Pset.
2. If not, synthesize a minimal IFC4 file with one IfcSite, IfcBuilding,
   IfcBuildingStorey, and a 3.6 × 3.6 m IfcBuildingElementProxy reference module.

Run as a script:
    python -m tracex.ifc_bridge.pset_writer --profile /tmp/profile.json --out /tmp/site.ifc
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

try:
    import ifcopenshell
    import ifcopenshell.api
    _HAS_IFC = True
except ImportError:
    _HAS_IFC = False


PSET_NAME = "Pset_RegionalRequirements_TRACE"


def _coerce_value(v: Any) -> Any:
    """IFC property values must be primitives — coerce lists/dicts to strings."""
    if isinstance(v, (list, dict)):
        return json.dumps(v, ensure_ascii=False)
    return v


def write_profile_to_ifc(
    profile: dict[str, Any],
    out_path: str | Path,
    template_ifc_path: str | Path | None = None,
    module_dims: tuple[float, float, float] = (3.6, 3.6, 3.0),
) -> Path:
    """Serialize a RequirementProfile dict as an IFC property set.

    module_dims: (x, y, z) of the reference module in metres. Default 3.6 x 3.6 x 3.0,
    a single bay of a 3.6 m planning grid based on minimum-dwelling module studies
    (Existenzminimum tradition). Height may be set to 2.4 m for clear-height variant.
    """
    if not _HAS_IFC:
        raise RuntimeError(
            "ifcopenshell is not installed. Run `pip install ifcopenshell` and retry."
        )

    if template_ifc_path:
        ifc = ifcopenshell.open(str(template_ifc_path))
    else:
        ifc = _synthesize_reference_module(dims=module_dims)

    # Find the element to attach the Pset to. We pick the first IfcBuildingElementProxy
    # by convention — the reference module.
    candidates = ifc.by_type("IfcBuildingElementProxy")
    if not candidates:
        candidates = ifc.by_type("IfcBuilding")
    if not candidates:
        raise RuntimeError("No suitable element in IFC to attach Pset to.")
    target = candidates[0]

    # Build the property dictionary.
    properties: dict[str, Any] = {
        "TRACE_SiteId": profile.get("site_id", ""),
        "TRACE_GeneratedAt": profile.get("generated_at", ""),
        "TRACE_FiredRules": ", ".join(f["rule_id"] for f in profile.get("fired_rules", [])),
        "TRACE_ModuleGridX_m": module_dims[0],
        "TRACE_ModuleGridY_m": module_dims[1],
        "TRACE_ModuleHeight_m": module_dims[2],
    }
    for req in profile.get("requirements", []):
        key = f"Req__{req['property'].replace('.', '__')}"
        properties[key] = _coerce_value(f"{req['constraint']} | from: {','.join(req['source_rules'])}")

    ifcopenshell.api.run(
        "pset.add_pset",
        ifc,
        product=target,
        name=PSET_NAME,
    )
    # Find the just-added pset and populate it.
    pset = next(
        (rel.RelatingPropertyDefinition for rel in target.IsDefinedBy
         if rel.is_a("IfcRelDefinesByProperties")
         and rel.RelatingPropertyDefinition.Name == PSET_NAME),
        None,
    )
    if pset is None:
        raise RuntimeError("Failed to create Pset on element.")

    ifcopenshell.api.run(
        "pset.edit_pset",
        ifc,
        pset=pset,
        properties=properties,
    )

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    ifc.write(str(out))
    return out


def _synthesize_reference_module(dims: tuple[float, float, float] = (3.6, 3.6, 3.0)):
    """Create a minimal IFC4 file with a visible reference module.

    dims = (x, y, z) in metres. Default is one bay of a 3.6 m planning grid
    (3.6 x 3.6 footprint, 3.0 m floor-to-floor), per minimum-dwelling module studies.
    """
    x, y, z = dims
    ifc = ifcopenshell.api.run("project.create_file", version="IFC4")
    project = ifcopenshell.api.run("root.create_entity", ifc, ifc_class="IfcProject", name="TRACE Reference Project")
    ifcopenshell.api.run("unit.assign_unit", ifc)
    model_ctx = ifcopenshell.api.run("context.add_context", ifc, context_type="Model")
    body_ctx = ifcopenshell.api.run(
        "context.add_context",
        ifc,
        context_type="Model",
        context_identifier="Body",
        target_view="MODEL_VIEW",
        parent=model_ctx,
    )
    site = ifcopenshell.api.run("root.create_entity", ifc, ifc_class="IfcSite", name="TRACE Site")
    building = ifcopenshell.api.run("root.create_entity", ifc, ifc_class="IfcBuilding", name="TRACE Building")
    storey = ifcopenshell.api.run("root.create_entity", ifc, ifc_class="IfcBuildingStorey", name="Storey 0")
    module = ifcopenshell.api.run(
        "root.create_entity",
        ifc,
        ifc_class="IfcBuildingElementProxy",
        name=f"Reference Module {x:g}x{y:g}",
    )
    # Visible solid: x by y footprint, z height.
    rep = ifcopenshell.api.run(
        "geometry.add_wall_representation",
        ifc,
        context=body_ctx,
        length=x,
        height=z,
        thickness=y,
    )
    ifcopenshell.api.run("geometry.assign_representation", ifc, product=module, representation=rep)

    ifcopenshell.api.run("aggregate.assign_object", ifc, products=[site], relating_object=project)
    ifcopenshell.api.run("aggregate.assign_object", ifc, products=[building], relating_object=site)
    ifcopenshell.api.run("aggregate.assign_object", ifc, products=[storey], relating_object=building)
    ifcopenshell.api.run("spatial.assign_container", ifc, products=[module], relating_structure=storey)
    return ifc


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Write a RequirementProfile to IFC as Pset_RegionalRequirements_TRACE.")
    p.add_argument("--profile", required=True, help="Path to a RequirementProfile JSON.")
    p.add_argument("--out", required=True, help="Output IFC path.")
    p.add_argument("--template", default=None, help="Optional template IFC to extend.")
    args = p.parse_args(argv)

    profile = json.loads(Path(args.profile).read_text())
    out = write_profile_to_ifc(profile, args.out, template_ifc_path=args.template)
    print(f"Wrote IFC to {out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
