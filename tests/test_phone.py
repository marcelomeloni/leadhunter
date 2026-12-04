from app.core.phone import classify_br_phone, whatsapp_digits


def test_mobile_with_country_code():
    info = classify_br_phone("+55 (12) 98765-4321")
    assert info.e164 == "+5512987654321"
    assert info.kind == "mobile"
    assert info.ddd == 12
    assert info.corrected is False


def test_mobile_without_country_code():
    info = classify_br_phone("(12) 98765-4321")
    assert info.e164 == "+5512987654321"
    assert info.kind == "mobile"


def test_landline():
    info = classify_br_phone("(12) 3663-1234")
    assert info.e164 == "+551236631234"
    assert info.kind == "landline"
    assert info.ddd == 12


def test_legacy_mobile_corrects_ninth_digit():
    info = classify_br_phone("(12) 8765-4321")
    assert info.e164 == "+5512987654321"
    assert info.kind == "mobile"
    assert info.corrected is True


def test_leading_trunk_zero():
    info = classify_br_phone("012987654321")
    assert info.e164 == "+5512987654321"
    assert info.kind == "mobile"


def test_service_numbers_are_not_contactable():
    for raw in ("0800 123 4567", "0300 123 4567", "4004-1234", "4020-1234"):
        info = classify_br_phone(raw)
        assert info.e164 is None
        assert info.kind == "service"


def test_invalid_ddd_and_length():
    for raw in ("(20) 98765-4321", "123", "", None):
        info = classify_br_phone(raw)
        assert info.e164 is None
        assert info.kind == "invalid"


def test_whatsapp_digits_adds_country_code_and_strips_symbols():
    assert whatsapp_digits("+55 (12) 98765-4321") == "5512987654321"
    assert whatsapp_digits("(12) 98765-4321") == "5512987654321"
    assert whatsapp_digits("12 98765 4321") == "5512987654321"


def test_whatsapp_digits_corrects_legacy_mobile():
    assert whatsapp_digits("(12) 8765-4321") == "5512987654321"


def test_whatsapp_digits_rejects_service_and_invalid():
    for raw in ("0800 123 4567", "123", "", None, "4004-1234"):
        assert whatsapp_digits(raw) is None

