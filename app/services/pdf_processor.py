import pdfplumber
from typing import Dict, Any, Tuple
import json
import re

class PDFProcessor:
    def __init__(self, ranges_file: str = "data/ranges.json"):
        with open(ranges_file) as f:
            self.reference_ranges = json.load(f)
    
    def extract_results(self, pdf_path: str) -> Dict[str, Any]:
        """
        Heuristic extractor:
        - Reads page text
        - For each known test in reference_ranges, tries to find a line containing the name
        - Extracts the first numeric value on that line
        - Falls back to scanning all numbers following the test name
        Returns a mapping: { test_name: {"value": float, "unit": str|None} }
        """
        results: Dict[str, Any] = {}
        patterns = {name: self._compile_test_pattern(name) for name in self.reference_ranges.keys()}
        with pdfplumber.open(pdf_path) as pdf:
            for page in pdf.pages:
                text = page.extract_text() or ""
                if not text:
                    # Some PDFs need table extraction; try extract words
                    words = page.extract_words() or []
                    text = "\n".join([w.get("text", "") for w in words])
                lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
                for ln in lines:
                    for test_name, pat in patterns.items():
                        if test_name in results:
                            continue
                        if pat.search(ln):
                            value, unit = self._extract_value_and_unit(ln)
                            if value is not None:
                                # Prefer unit from ranges if present
                                unit = self.reference_ranges.get(test_name, {}).get("unit") or unit
                                results[test_name] = {"value": value, "unit": unit}
        return results

    def analyze_results(self, results: Dict[str, Any]) -> Dict[str, Any]:
        analyzed: Dict[str, Any] = {}
        for test_name, payload in results.items():
            value = payload.get("value")
            unit = payload.get("unit")
            if test_name in self.reference_ranges and value is not None:
                range_data = self.reference_ranges[test_name]
                status = self._determine_status(value, range_data)
                analyzed[test_name] = {
                    "value": value,
                    "unit": unit or range_data.get("unit"),
                    "status": status,
                    "range": range_data,
                }
        return analyzed

    def _determine_status(self, value: float, range_data: Dict[str, Any]) -> str:
        if value < range_data["min"]:
            return "Low"
        elif value > range_data["max"]:
            return "High"
        return "Normal"

    def _compile_test_pattern(self, name: str) -> re.Pattern:
        # Match test name as separate tokens ignoring case
        escaped = re.escape(name)
        return re.compile(rf"\b{escaped}\b", re.IGNORECASE)

    def _extract_value_and_unit(self, line: str) -> Tuple[Any, Any]:
        # Look for a numeric value possibly with decimals, including commas
        # Example: "Hemoglobin 13.2 g/dL (12-16)"
        number_match = re.search(r"(?<!\w)(?:\d{1,3}(?:,\d{3})*|\d+)(?:\.\d+)?(?!\w)", line)
        if not number_match:
            return None, None
        raw = number_match.group(0).replace(",", "")
        try:
            value = float(raw)
        except ValueError:
            return None, None
        # Unit: take the token immediately after the number
        after = line[number_match.end():].strip()
        unit_match = re.match(r"^[A-Za-z/%µμ\.]+(?:\/[A-Za-z]+)?", after)
        unit = unit_match.group(0) if unit_match else None
        return value, unit
