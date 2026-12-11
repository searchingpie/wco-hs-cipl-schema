# wco-hs-cipl-schema

[![SPONSORED BY E2B FOR STARTUPS](https://img.shields.io/badge/SPONSORED%20BY-E2B%20FOR%20STARTUPS-ff3001?style=for-the-badge&labelColor=black)](https://e2b.dev/startups)

JSON Schema (Draft 2020-12) and zero-dependency Python 3.10+ validator for B2B Commercial Invoice & Packing List (CIPL) manifests and 6-digit WCO Harmonized System (`HS6`) declarations.

Maintained by **SEARCHINGPIE LTD** (England & Wales CRN `16206508`, [https://searchingpie.com](https://searchingpie.com)) for cross-border freight forwarding and multi-corridor customs clearance workflows.

## What It Validates

1. **6-digit WCO HS normalization (`normalize_hs6`):** Accepts dotted (`3304.99`) or compact (`330499`) codes, normalizes to `XXXX.XX`, enforces WCO chapter bounds (`01`..`97`), and rejects reserved Chapter `77`.
2. **Customs description quality:** Rejects overly brief (<8 chars) or vague English CIPL line descriptions (`gift`, `sample`, `electronics`, `goods`, `clothing`, `parts`, `misc`, `general cargo`) that trigger broker holds.
3. **B2B Incoterms & ISO codes:** Verifies Incoterms 2020 (`EXW`..`CIF`), uppercase ISO-3166-1 alpha-2 country codes, and ISO-4217 currency codes.
4. **Decimal invoice & weight integrity:** Verifies `quantity * unit_value == line_total` (`+-0.01`), `sum(line_total) == declared_total` (`+-0.01`), `gross_weight_kg >= net_weight_kg`, and `net_weight_kg >= sum(quantity * unit_weight_kg)` (`+-0.001` kg).

## Quickstart

```bash
PYTHONPATH=src python3 -m wco_hs_cipl examples/synthetic_jp_uk_manifest.json
```

Optional editable install:

```bash
pip install -e .
wco-cipl-validate examples/synthetic_jp_uk_manifest.json
```

Run tests:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

## License

MIT License. Copyright (c) 2025-2026 SEARCHINGPIE LTD.
