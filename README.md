# TRACE — Territorial Requirements for Adaptive Construction Envelopes

A schema-driven middleware that translates regional hazard data into IFC property sets, enabling early-design specification of industrialized construction systems against site-specific multi-hazard performance requirements.

**Pilot scope (v0):** two sites — Pacific Palisades (California) and Monchique (Algarve, Portugal). Three hazards — wildfire, flood, seismic. Six live fetchers (one stub). Four construction typologies (vernacular and industrialized).

**Status:** beta / month-1 demonstrator. 6 tests passing.

---

## What this is and what it isn't

This is *not* another wildfire risk map. It is a **data architecture** for translating regional context into machine-readable building-performance requirements, with a working demonstrator. The map UI is the visible artifact; the schema, the rule corpus, and the IFC property-set extension are the contribution.

Position relative to existing work:
- **ReMED** (Moro et al., 2025) provides a hierarchical Hazard → Risk Category → Criteria → Indicator structure for urban climate-risk assessment. TRACE extends this lineage *downstream* into construction-system specification and BIM/IFC.
- **CAL FIRE FHSZ** and **ICNF Áreas Ardidas** provide hazard layers. TRACE consumes them.
- **buildingSMART Data Dictionary (bSDD)** provides standardized property URIs. TRACE references them.

---

## Architecture

```
   Atlas Layer (data fetchers)
   ┌────────────────────────────────────────────────────┐
   │  CAL FIRE FHSZ   ICNF Ardidas   FEMA NFHL   USGS   │
   │       ↓               ↓              ↓        ↓     │
   │            normalized HazardObservation             │
   └────────────────────────────────────────────────────┘
                          ↓
   Requirements Matrix (rule evaluation)
   ┌────────────────────────────────────────────────────┐
   │   CBC Ch.7A     SCIE     Eurocodes     ASCE 7      │
   │       (encoded as YAML rules, jurisdiction-tagged) │
   │                          ↓                          │
   │            evaluated against site context           │
   │                          ↓                          │
   │        RequirementProfile (set of constraints)      │
   └────────────────────────────────────────────────────┘
                          ↓
   Typology Matcher
   ┌────────────────────────────────────────────────────┐
   │   library of typology cards (JSON, bSDD-anchored)  │
   │                          ↓                          │
   │        scored, ranked, filtered by requirements    │
   └────────────────────────────────────────────────────┘
                          ↓
   IFC Bridge (IfcOpenShell)
   ┌────────────────────────────────────────────────────┐
   │   write Pset_RegionalRequirements onto reference   │
   │   IfcBuildingElementProxy on a 3.6×3.6 m module    │
   └────────────────────────────────────────────────────┘
                          ↓
   Streamlit UI — map, hazard panel, ranked typologies,
                  IFC download.
```

---

## Repo layout

```
trace-mvp/
├── schemas/                JSON Schemas — the durable IS contribution
│   ├── site.schema.json
│   ├── hazard_observation.schema.json
│   ├── rule.schema.json
│   ├── typology.schema.json
│   └── requirement_profile.schema.json
├── data/
│   ├── sites/              Pilot site definitions (lat/lon, jurisdiction)
│   ├── rules/              Code rules in YAML, by jurisdiction
│   └── typologies/         Construction system cards
├── src/tracex/             (package — named tracex to avoid stdlib `trace` collision)
│   ├── fetchers/           Hazard data ingestion (one module per source)
│   ├── matrix/             Rule loader + evaluator
│   ├── typologies/         Scoring + ranking
│   ├── ifc_bridge/         IFC property-set writer
│   └── app/                Streamlit demo UI
└── tests/                  Smoke tests
```

---

## Quickstart

```bash
# 1. Clone, create venv
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate

# 2. Install
pip install -e .

# 3. Test the fetchers (writes raw responses; hits live public endpoints)
python -m tracex.fetchers.calfire_fhsz     --site palisades
python -m tracex.fetchers.fema_nfhl        --site palisades
python -m tracex.fetchers.usgs_designmaps  --site palisades
python -m tracex.fetchers.icnf_ardidas     --site monchique
python -m tracex.fetchers.pt_seismic       --site monchique
python -m tracex.fetchers.pt_flood         --site monchique   # stub

# 4. Run the test suite
python -m pytest tests/ -v

# 5. Run the demo
streamlit run src/tracex/app/streamlit_app.py
```

Open http://localhost:8501. Pick a site. Inspect the hazard panel, the requirement profile, and the ranked typologies. Click "download IFC" to get the reference module tagged with `Pset_RegionalRequirements`.

---

## Data sources, all open

| Source | Endpoint | Region | License |
|---|---|---|---|
| CAL FIRE FHSZ | `services.gis.ca.gov/arcgis/rest/services/Environment/Fire_Severity_Zones/MapServer` | CA | public |
| ICNF Áreas Ardidas | `sigservices.icnf.pt/server/rest/services/BDG/areas_ardidas/MapServer` | PT | public |
| FEMA NFHL (flood) | `hazards.fema.gov/gis/nfhl/rest/services/public/NFHL/MapServer` | US | public |
| EU Floods Directive | Copernicus / national platforms | EU | public |
| USGS Seismic Hazard | `earthquake.usgs.gov/ws/designmaps/` | US | public |
| EFEHR | `efehr.org` | EU | public |
| OpenStreetMap | Overpass API | global | ODbL |

---

## License

MIT for code. Schemas released CC-BY-4.0 to encourage adoption.
