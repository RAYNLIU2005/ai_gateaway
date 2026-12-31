import pytest

from gateway.grants.matcher import InvalidPattern, object_matcher


def test_matches_entire_object_name_case_sensitively():
    matches = object_matcher(r"sales_2026_[0-9]{2}")
    assert matches("sales_2026_01")
    assert not matches("Sales_2026_01")
    assert not matches("archive_sales_2026_01")
    assert not matches("sales_2026_012")
    assert object_matcher(r"^sales_(2025|2026)$")("sales_2026")


@pytest.mark.parametrize("pattern", ["", "[", "(?i)sales", r"(a)\1", "x\x00", "x" * 257])
def test_rejects_invalid_or_unsupported_patterns(pattern: str):
    with pytest.raises(InvalidPattern):
        object_matcher(pattern)
