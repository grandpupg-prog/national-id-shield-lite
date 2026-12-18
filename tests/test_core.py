import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core_lite import find_ids_in_text, validate_id, mask_id  # noqa: E402

# Synthetic numbers only (constructed for tests, not real people).
VALID = "29001010112345"      # 1990-01-01, Cairo
VALID_ARABIC = "٢٩٠٠١٠١٠١١٢٣٤٥"


def test_valid_id_confirmed():
    v = validate_id(VALID)
    assert v is not None and v.status in ("confirmed", "probable")
    assert v.score >= 85


def test_bad_century_rejected():
    assert validate_id("19001010112345") is None


def test_bad_governorate_not_confirmed():
    v = validate_id("29001019912345")  # governorate 99 does not exist
    assert v is None or v.status == "probable"


def test_future_birth_rejected():
    assert validate_id("39901010112345") is None


def test_find_in_text_with_spaces():
    found = find_ids_in_text("الرقم القومي: 2900 1010 1123 45 شكراً")
    assert found and found[0].digits == VALID


def test_find_arabic_indic_digits():
    found = find_ids_in_text(f"رقم قومي {VALID_ARABIC}")
    assert found and found[0].digits == VALID


def test_phone_number_not_flagged():
    assert find_ids_in_text("للتواصل 01012345678 أو 01123456789") == []


def test_masking():
    assert mask_id(VALID) == "290********45"
    assert VALID not in mask_id(VALID)
