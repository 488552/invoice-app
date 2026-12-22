import pytest

from checks import parse_upper_amount, validate


# ---------- 大写金额解析 ----------

@pytest.mark.parametrize("text,expected", [
    ("贰拾壹圆零玖分", 2109),          # 真实票据：滴滴 21.09
    ("壹拾万圆整", 10_000_000),   # 100000 元 = 10000000 分
    ("壹万贰仟叁佰肆拾伍元陆角柒分", 1_234_567),
    ("壹佰元整", 10_000),
    ("叁拾圆整", 3_000),
    ("玖仟玖佰玖拾玖元玖角玖分", 999_999),
    ("壹元零壹分", 101),
    ("壹亿圆整", 100_000_000_00),
    ("零元整", 0),
    ("贰佰元零伍角", 20_050),
])
def test_parse_upper_amount(text, expected):
    assert parse_upper_amount(text) == expected


@pytest.mark.parametrize("text", ["", "壹佰abc元整", "角伍分"])
def test_parse_upper_amount_invalid(text):
    with pytest.raises(ValueError):
        parse_upper_amount(text)


# ---------- 规则校验 ----------

def clean_fields(**overrides):
    fields = {
        "InvoiceNum": "26437000000431813843",
        "InvoiceDate": "2026-12-18",
        "InvoiceType": "电子发票(普通发票)",
        "SellerName": "湖南滴滴出行科技有限公司",
        "PurchaserName": "某某科技有限公司",
        "PurchaserRegisterNum": "91430100MA4Q93MR6Q",
        "TotalAmount": "20.48",
        "TotalTax": "0.61",
        "AmountInFiguers": "21.09",
        "AmountInWords": "贰拾壹圆零玖分",
    }
    fields.update(overrides)
    return fields


def test_clean_invoice_has_no_warning():
    assert validate(clean_fields()) == []


def test_personal_buyer_is_flagged():
    warnings = validate(clean_fields(PurchaserName="谭磊（个人）", PurchaserRegisterNum=""))
    assert len(warnings) == 1
    assert "个人" in warnings[0]


def test_missing_buyer_tax_number_is_flagged():
    warnings = validate(clean_fields(PurchaserRegisterNum=""))
    assert any("无税号" in w for w in warnings)


def test_tax_sum_mismatch_is_flagged():
    warnings = validate(clean_fields(TotalAmount="20.48", TotalTax="0.61", AmountInFiguers="21.20"))
    assert any("价税合计不自洽" in w for w in warnings)


def test_upper_lower_mismatch_is_flagged():
    warnings = validate(clean_fields(AmountInWords="贰拾壹圆零捌分"))
    assert any("大小写金额不一致" in w for w in warnings)


def test_unparsable_upper_amount_is_flagged():
    warnings = validate(clean_fields(AmountInWords="二十一元九分"))
    # 小写数字也能解析，这里用真正非法的字符
    warnings = validate(clean_fields(AmountInWords="贰拾壹圆零玖分X"))
    assert any("无法解析" in w for w in warnings)


def test_zero_amount_is_flagged():
    warnings = validate(clean_fields(TotalAmount="0", TotalTax="0", AmountInFiguers="0"))
    assert any("不大于 0" in w for w in warnings)


def test_negative_amount_is_flagged():
    warnings = validate(clean_fields(TotalAmount="-20.48", TotalTax="-0.61", AmountInFiguers="-21.09"))
    assert any("不大于 0" in w for w in warnings)


def test_wrong_invoice_number_length_is_flagged():
    warnings = validate(clean_fields(InvoiceNum="1234567890"))
    assert any("长度异常" in w for w in warnings)


def test_future_date_is_flagged():
    warnings = validate(clean_fields(InvoiceDate="2099-01-01"))
    assert any("晚于今天" in w for w in warnings)


def test_too_old_date_is_flagged():
    warnings = validate(clean_fields(InvoiceDate="2015-01-01"))
    assert any("早于 5 年前" in w for w in warnings)


def test_empty_fields_do_not_crash():
    assert isinstance(validate({}), list)


def test_missing_amounts_skip_sum_check():
    warnings = validate(clean_fields(TotalAmount="", TotalTax="", AmountInFiguers="", AmountInWords=""))
    assert not any("不自洽" in w for w in warnings)
