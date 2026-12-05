"""Unit tests for WCO 6-digit HS and CIPL manifest validation."""

from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from wco_hs_cipl.validator import main, normalize_hs6, validate_manifest

_EXAMPLE_PATH = Path(__file__).resolve().parents[1] / "examples" / "synthetic_jp_uk_manifest.json"


def _load_example() -> dict[str, Any]:
    return json.loads(_EXAMPLE_PATH.read_text(encoding="utf-8"))


class ValidatorTests(unittest.TestCase):
    def test_valid_example_manifest_passes(self) -> None:
        result = validate_manifest(_load_example())
        self.assertTrue(result.valid, msg=result.issues)
        self.assertEqual(result.shipment_id, "SP-SYN-2026-0001")
        self.assertEqual(result.item_count, 3)
        self.assertEqual(result.normalized_hs_codes, ["3304.99", "8517.62", "6204.43"])
        self.assertEqual(result.issues, [])

    def test_compact_six_digit_hs_normalizes(self) -> None:
        self.assertEqual(normalize_hs6("330499"), "3304.99")
        manifest = _load_example()
        manifest["items"][0]["wco_hs6"] = "330499"
        result = validate_manifest(manifest)
        self.assertTrue(result.valid, msg=result.issues)
        self.assertEqual(result.normalized_hs_codes[0], "3304.99")

    def test_reserved_wco_chapter_77_fails(self) -> None:
        manifest = _load_example()
        manifest["items"][0]["wco_hs6"] = "7701.00"
        result = validate_manifest(manifest)
        self.assertFalse(result.valid)
        self.assertTrue(any(i.code == "invalid_hs6" and "77" in i.message for i in result.issues))

    def test_out_of_range_chapters_fail(self) -> None:
        for bad_hs in ("0001.00", "9801.00"):
            manifest = _load_example()
            manifest["items"][1]["wco_hs6"] = bad_hs
            result = validate_manifest(manifest)
            self.assertFalse(result.valid, msg=bad_hs)
            self.assertTrue(any(i.code == "invalid_hs6" for i in result.issues))

    def test_malformed_hs_formats_fail(self) -> None:
        for bad_hs in ("3304.9", "ABCD.12"):
            manifest = _load_example()
            manifest["items"][0]["wco_hs6"] = bad_hs
            result = validate_manifest(manifest)
            self.assertFalse(result.valid, msg=bad_hs)
            self.assertTrue(any(i.code == "invalid_hs6" for i in result.issues))

    def test_vague_cipl_description_fails(self) -> None:
        for vague in ("Gift", "Electronics"):
            manifest = copy.deepcopy(_load_example())
            manifest["items"][0]["english_cipl_description"] = vague
            result = validate_manifest(manifest)
            self.assertFalse(result.valid, msg=vague)
            self.assertTrue(any(i.code == "vague_description" for i in result.issues))

    def test_line_total_and_declared_total_mismatch_fail(self) -> None:
        manifest_line = _load_example()
        manifest_line["items"][0]["line_total"] = 999.00
        res_line = validate_manifest(manifest_line)
        self.assertFalse(res_line.valid)
        self.assertTrue(any(i.code == "line_total_mismatch" for i in res_line.issues))

        manifest_decl = _load_example()
        manifest_decl["declared_total"] = 900.00
        res_decl = validate_manifest(manifest_decl)
        self.assertFalse(res_decl.valid)
        self.assertTrue(any(i.code == "declared_total_mismatch" for i in res_decl.issues))

    def test_weight_inversion_and_net_underflow_fail(self) -> None:
        manifest_inv = _load_example()
        manifest_inv["packing"]["gross_weight_kg"] = 4.50
        res_inv = validate_manifest(manifest_inv)
        self.assertFalse(res_inv.valid)
        self.assertTrue(any(i.code == "weight_inversion" for i in res_inv.issues))

        manifest_under = _load_example()
        manifest_under["packing"]["net_weight_kg"] = 4.50
        res_under = validate_manifest(manifest_under)
        self.assertFalse(res_under.valid)
        self.assertTrue(any(i.code == "net_weight_underflow" for i in res_under.issues))

    def test_invalid_incoterms_and_country_code_fail(self) -> None:
        manifest = _load_example()
        manifest["incoterms"] = "XYZ"
        manifest["origin_country"] = "JPN"
        result = validate_manifest(manifest)
        self.assertFalse(result.valid)
        codes = {i.code for i in result.issues}
        self.assertIn("invalid_incoterms", codes)
        self.assertIn("invalid_country", codes)

    def test_cli_exit_codes(self) -> None:
        self.assertEqual(main([str(_EXAMPLE_PATH)]), 0)

        bad_manifest = _load_example()
        bad_manifest["declared_total"] = 1.00
        with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8", delete=False) as tmp:
            json.dump(bad_manifest, tmp)
            tmp_path = Path(tmp.name)
        try:
            self.assertEqual(main([str(tmp_path)]), 1)
        finally:
            tmp_path.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
