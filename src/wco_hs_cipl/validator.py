"""Zero-dependency validator for WCO 6-digit HS codes and B2B CIPL manifests."""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Sequence

INCOTERMS_2020 = frozenset({
    "EXW", "FCA", "CPT", "CIP", "DAP", "DPU", "DDP", "FAS", "FOB", "CFR", "CIF",
})

ISO_CURRENCIES = frozenset({
    "USD", "GBP", "EUR", "JPY", "IDR", "CAD", "AUD", "SGD", "HKD", "CNY",
    "CHF", "KRW", "TWD", "MYR", "THB", "VND", "PHP", "INR", "NZD", "SEK",
    "NOK", "DKK", "AED", "SAR",
})

VAGUE_DESCRIPTIONS = frozenset({
    "gift", "gifts", "sample", "samples", "accessories", "merchandise",
    "goods", "items", "clothes", "clothing", "electronics", "parts",
    "misc", "miscellaneous", "general cargo",
})

_HS6_RE = re.compile(r"^(?:(\d{4})\.(\d{2})|(\d{4})(\d{2}))$")
_ISO2_RE = re.compile(r"^[A-Z]{2}$")
_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
_VALUE_TOLERANCE = Decimal("0.01")
_WEIGHT_TOLERANCE = Decimal("0.001")


@dataclass(frozen=True)
class ValidationIssue:
    """Single schema, customs, or arithmetic validation issue."""

    path: str
    code: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


@dataclass(frozen=True)
class ValidationResult:
    """Structured result emitted by manifest validation."""

    valid: bool
    shipment_id: str | None
    item_count: int
    normalized_hs_codes: list[str]
    issues: list[ValidationIssue]

    def to_dict(self) -> dict[str, Any]:
        return {
            "valid": self.valid,
            "shipment_id": self.shipment_id,
            "item_count": self.item_count,
            "normalized_hs_codes": self.normalized_hs_codes,
            "issues": [issue.to_dict() for issue in self.issues],
        }


def normalize_hs6(code: str) -> str:
    """Normalize a 6-digit WCO HS code (`XXXX.XX` or `XXXXXX`) and verify chapter bounds."""
    if not isinstance(code, str):
        raise ValueError("WCO HS code must be a string.")
    cleaned = code.strip()
    match = _HS6_RE.fullmatch(cleaned)
    if not match:
        raise ValueError(f"Invalid 6-digit WCO HS format: {code!r}")
    head = match.group(1) or match.group(3)
    tail = match.group(2) or match.group(4)
    chapter = int(head[:2])
    if chapter < 1 or chapter > 97:
        raise ValueError(f"WCO HS chapter {chapter:02d} is outside valid range 01..97.")
    if chapter == 77:
        raise ValueError("WCO HS chapter 77 is reserved and invalid for commercial declarations.")
    return f"{head}.{tail}"


def _require_nonempty_str(
    mapping: dict[str, Any], key: str, path: str, issues: list[ValidationIssue]
) -> str | None:
    value = mapping.get(key)
    if not isinstance(value, str) or not value.strip():
        issues.append(ValidationIssue(path, "required_string", f"{path} must be a non-empty string."))
        return None
    return value.strip()


def _parse_positive_decimal(
    value: Any, path: str, issues: list[ValidationIssue]
) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        issues.append(ValidationIssue(path, "invalid_number", f"{path} must be a positive number."))
        return None
    try:
        dec = Decimal(str(value))
    except InvalidOperation:
        issues.append(ValidationIssue(path, "invalid_number", f"{path} is not a valid decimal."))
        return None
    if not dec.is_finite() or dec <= 0:
        issues.append(ValidationIssue(path, "non_positive_number", f"{path} must be greater than 0."))
        return None
    return dec


def _validate_party(party: Any, prefix: str, issues: list[ValidationIssue]) -> None:
    if not isinstance(party, dict):
        issues.append(ValidationIssue(prefix, "invalid_object", f"{prefix} must be an object."))
        return
    _require_nonempty_str(party, "legal_name", f"{prefix}.legal_name", issues)
    country = _require_nonempty_str(party, "country", f"{prefix}.country", issues)
    if country is not None and not _ISO2_RE.fullmatch(country):
        issues.append(ValidationIssue(f"{prefix}.country", "invalid_country", "Expected ISO-3166-1 alpha-2 country code."))
    _require_nonempty_str(party, "city", f"{prefix}.city", issues)
    _require_nonempty_str(party, "postal_code", f"{prefix}.postal_code", issues)


def _validate_header(
    manifest: dict[str, Any], issues: list[ValidationIssue]
) -> tuple[str | None, Decimal | None]:
    shipment_id = _require_nonempty_str(manifest, "shipment_id", "shipment_id", issues)
    _require_nonempty_str(manifest, "corridor", "corridor", issues)

    incoterms = _require_nonempty_str(manifest, "incoterms", "incoterms", issues)
    if incoterms is not None and incoterms not in INCOTERMS_2020:
        issues.append(ValidationIssue("incoterms", "invalid_incoterms", f"Unsupported Incoterms 2020 code: {incoterms!r}."))

    currency = _require_nonempty_str(manifest, "currency", "currency", issues)
    if currency is not None and (not _CURRENCY_RE.fullmatch(currency) or currency not in ISO_CURRENCIES):
        issues.append(ValidationIssue("currency", "invalid_currency", f"Unsupported ISO-4217 currency code: {currency!r}."))

    for field in ("origin_country", "destination_country"):
        code = _require_nonempty_str(manifest, field, field, issues)
        if code is not None and not _ISO2_RE.fullmatch(code):
            issues.append(ValidationIssue(field, "invalid_country", "Expected ISO-3166-1 alpha-2 country code."))

    _validate_party(manifest.get("shipper"), "shipper", issues)
    _validate_party(manifest.get("consignee"), "consignee", issues)
    declared_total = _parse_positive_decimal(manifest.get("declared_total"), "declared_total", issues)
    return shipment_id, declared_total


def _validate_item(
    item: Any, index: int, issues: list[ValidationIssue]
) -> tuple[str | None, Decimal | None, Decimal | None]:
    prefix = f"items[{index}]"
    if not isinstance(item, dict):
        issues.append(ValidationIssue(prefix, "invalid_object", "Line item must be an object."))
        return None, None, None

    _require_nonempty_str(item, "sku", f"{prefix}.sku", issues)
    _require_nonempty_str(item, "source_title", f"{prefix}.source_title", issues)

    desc = _require_nonempty_str(item, "english_cipl_description", f"{prefix}.english_cipl_description", issues)
    if desc is not None:
        normalized_desc = re.sub(r"[^a-z0-9\s]", " ", desc.lower()).strip()
        if normalized_desc in VAGUE_DESCRIPTIONS:
            issues.append(ValidationIssue(f"{prefix}.english_cipl_description", "vague_description", f"Description {desc!r} is too vague for customs clearance."))
        elif len(desc) < 8:
            issues.append(ValidationIssue(f"{prefix}.english_cipl_description", "description_too_short", "English CIPL description must be at least 8 characters."))

    normalized_hs: str | None = None
    hs_raw = item.get("wco_hs6")
    try:
        normalized_hs = normalize_hs6(hs_raw)
    except ValueError as exc:
        issues.append(ValidationIssue(f"{prefix}.wco_hs6", "invalid_hs6", str(exc)))

    origin = _require_nonempty_str(item, "country_of_origin", f"{prefix}.country_of_origin", issues)
    if origin is not None and not _ISO2_RE.fullmatch(origin):
        issues.append(ValidationIssue(f"{prefix}.country_of_origin", "invalid_country", "Expected ISO-3166-1 alpha-2 country code."))

    qty = item.get("quantity")
    if isinstance(qty, bool) or not isinstance(qty, int) or qty < 1:
        issues.append(ValidationIssue(f"{prefix}.quantity", "invalid_quantity", "quantity must be an integer >= 1."))
        qty_dec = None
    else:
        qty_dec = Decimal(qty)

    unit_weight = _parse_positive_decimal(item.get("unit_weight_kg"), f"{prefix}.unit_weight_kg", issues)
    unit_value = _parse_positive_decimal(item.get("unit_value"), f"{prefix}.unit_value", issues)
    line_total = _parse_positive_decimal(item.get("line_total"), f"{prefix}.line_total", issues)

    if qty_dec is not None and unit_value is not None and line_total is not None:
        expected_line = qty_dec * unit_value
        if abs(expected_line - line_total) > _VALUE_TOLERANCE:
            issues.append(ValidationIssue(
                f"{prefix}.line_total",
                "line_total_mismatch",
                f"quantity * unit_value ({expected_line}) differs from line_total ({line_total}).",
            ))

    item_weight = qty_dec * unit_weight if (qty_dec is not None and unit_weight is not None) else None
    return normalized_hs, line_total, item_weight


def _validate_packing(
    packing: Any, total_item_weight: Decimal, all_weights_valid: bool, issues: list[ValidationIssue]
) -> None:
    if not isinstance(packing, dict):
        issues.append(ValidationIssue("packing", "invalid_object", "packing must be an object."))
        return
    cartons = packing.get("carton_count")
    if isinstance(cartons, bool) or not isinstance(cartons, int) or cartons < 1:
        issues.append(ValidationIssue("packing.carton_count", "invalid_carton_count", "carton_count must be an integer >= 1."))
    gross_kg = _parse_positive_decimal(packing.get("gross_weight_kg"), "packing.gross_weight_kg", issues)
    net_kg = _parse_positive_decimal(packing.get("net_weight_kg"), "packing.net_weight_kg", issues)
    if gross_kg is not None and net_kg is not None and gross_kg < net_kg:
        issues.append(ValidationIssue("packing.gross_weight_kg", "weight_inversion", "gross_weight_kg must be >= net_weight_kg."))
    if net_kg is not None and all_weights_valid and net_kg + _WEIGHT_TOLERANCE < total_item_weight:
        issues.append(ValidationIssue(
            "packing.net_weight_kg",
            "net_weight_underflow",
            f"net_weight_kg ({net_kg}) is lower than total line weight ({total_item_weight}).",
        ))


def validate_manifest(manifest: dict[str, Any]) -> ValidationResult:
    """Validate a B2B CIPL manifest dict and normalize 6-digit WCO HS codes."""
    if not isinstance(manifest, dict):
        return ValidationResult(
            valid=False,
            shipment_id=None,
            item_count=0,
            normalized_hs_codes=[],
            issues=[ValidationIssue("$", "invalid_root", "Manifest root must be a JSON object.")],
        )

    issues: list[ValidationIssue] = []
    shipment_id, declared_total = _validate_header(manifest, issues)

    raw_items = manifest.get("items")
    if not isinstance(raw_items, list) or not raw_items:
        issues.append(ValidationIssue("items", "empty_items", "items must be a non-empty array."))
        _validate_packing(manifest.get("packing"), Decimal("0"), False, issues)
        return ValidationResult(False, shipment_id, 0, [], issues)

    normalized_codes: list[str] = []
    line_sum = Decimal("0")
    weight_sum = Decimal("0")
    all_totals_valid = True
    all_weights_valid = True

    for idx, item in enumerate(raw_items):
        hs_norm, line_total, item_weight = _validate_item(item, idx, issues)
        if hs_norm is not None:
            normalized_codes.append(hs_norm)
        if line_total is not None:
            line_sum += line_total
        else:
            all_totals_valid = False
        if item_weight is not None:
            weight_sum += item_weight
        else:
            all_weights_valid = False

    if declared_total is not None and all_totals_valid and abs(line_sum - declared_total) > _VALUE_TOLERANCE:
        issues.append(ValidationIssue(
            "declared_total",
            "declared_total_mismatch",
            f"Sum of item line_total ({line_sum}) differs from declared_total ({declared_total}).",
        ))

    _validate_packing(manifest.get("packing"), weight_sum, all_weights_valid, issues)
    return ValidationResult(
        valid=len(issues) == 0,
        shipment_id=shipment_id,
        item_count=len(raw_items),
        normalized_hs_codes=normalized_codes,
        issues=issues,
    )


def validate_file(path: Path | str) -> ValidationResult:
    """Load a JSON manifest file and validate it."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    return validate_manifest(payload)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for `wco-cipl-validate`."""
    parser = argparse.ArgumentParser(
        prog="wco-cipl-validate",
        description="Validate a B2B CIPL manifest JSON file against 6-digit WCO HS and invoice rules.",
    )
    parser.add_argument("manifest", help="Path to the CIPL manifest JSON file.")
    args = parser.parse_args(argv)
    try:
        result = validate_file(args.manifest)
    except (OSError, json.JSONDecodeError) as exc:
        print(json.dumps({"valid": False, "error": str(exc)}, indent=2))
        return 1
    print(json.dumps(result.to_dict(), indent=2))
    return 0 if result.valid else 1


if __name__ == "__main__":
    sys.exit(main())
