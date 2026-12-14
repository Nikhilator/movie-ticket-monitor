from backend.app.notifications import safe_header_value


def test_ntfy_header_values_are_ascii_safe():
    assert safe_header_value("Ticket monitor — हिंदी") == "Ticket monitor"
    assert safe_header_value("正常") == "Ticket monitor"
    assert safe_header_value("", "fallback") == "fallback"
