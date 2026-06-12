from decimal import Decimal

from app.compute.classify_risk import classify_risk

D = Decimal


def test_rule_1_explorer_no_inventory():
    assert classify_risk("explorer", False, D("1e9"), None, None) == ("lottery", 1)


def test_rule_2_explorer_small_cap():
    assert classify_risk("explorer", True, D("149999999"), None, None) == ("lottery", 2)


def test_rule_3_explorer_large_cap():
    assert classify_risk("explorer", True, D("150000000"), None, None) == ("torque", 3)


def test_rule_4_developer():
    assert classify_risk("developer", False, None, None, None) == ("torque", 4)


def test_rule_5_producer_compounder():
    assert classify_risk("producer", True, D("1e9"), D("5000000"), "within") == ("compounder", 5)
    assert classify_risk("producer", True, D("1e9"), D("5000000"), "below") == ("compounder", 5)


def test_rule_6_producer_otherwise():
    assert classify_risk("producer", True, D("1e9"), D("-1"), "within") == ("torque", 6)
    assert classify_risk("producer", True, D("1e9"), D("5000000"), "above") == ("torque", 6)


def test_rule_7_missing_inputs_fallthrough():
    # explorer with inventory but unknown market cap
    assert classify_risk("explorer", True, None, None, None) == ("unclassified", 7)
    # producer missing cfo or guidance verdict
    assert classify_risk("producer", True, D("1e9"), None, "within") == ("unclassified", 7)
    assert classify_risk("producer", True, D("1e9"), D("1"), None) == ("unclassified", 7)
