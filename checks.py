"""发票字段校验：纯函数，不依赖数据库和网络。"""

import re
from datetime import date

from db import parse_date, yuan_to_cents

DIGITS = {
    "零": 0, "〇": 0,
    "壹": 1, "贰": 2, "叁": 3, "肆": 4, "伍": 5, "陆": 6, "柒": 7, "捌": 8, "玖": 9,
    "一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
}
UNITS = {"拾": 10, "佰": 100, "仟": 1000}
SECTIONS = {"万": 10_000, "亿": 100_000_000}
MARKERS = "元圆整正"


def _parse_int_part(text: str) -> int:
    total = 0
    section = 0
    number = 0
    for ch in text:
        if ch in DIGITS:
            number = DIGITS[ch]
        elif ch in UNITS:
            section += number * UNITS[ch]
            number = 0
        elif ch in SECTIONS:
            section = (section + number) * SECTIONS[ch]
            total += section
            section = 0
            number = 0
        elif ch in MARKERS:
            continue
        else:
            raise ValueError(f"无法识别的大写字符：{ch}")
    return total + section + number


def _parse_decimal_part(text: str) -> int:
    """'零玖分' -> 9 分；'伍角' -> 50 分；'陆角柒分' -> 67 分。"""
    cents = 0
    for index, ch in enumerate(text):
        if ch in ("角", "分"):
            if index == 0 or text[index - 1] not in DIGITS:
                raise ValueError(f"「{ch}」前面缺少数字：{text}")
            value = DIGITS[text[index - 1]]
            cents += value * (10 if ch == "角" else 1)
        elif ch in DIGITS or ch in MARKERS:
            continue
        else:
            raise ValueError(f"无法识别的大写字符：{ch}")
    return cents


def parse_upper_amount(text: str) -> int:
    """中文大写金额 -> 分。'贰拾壹圆零玖分' -> 2109"""
    if not text:
        raise ValueError("大写金额为空")

    cleaned = text.strip().replace(" ", "")
    match = re.match(r"^(.*?)[元圆](.*)$", cleaned)
    if match:
        int_part, dec_part = match.group(1), match.group(2)
    else:
        int_part, dec_part = cleaned, ""

    return _parse_int_part(int_part) * 100 + _parse_decimal_part(dec_part)


def validate(fields: dict) -> list[str]:
    """返回警告列表。空列表 = 全部检查通过。"""
    warnings: list[str] = []

    total = yuan_to_cents(fields.get("AmountInFiguers", ""))
    ex_tax = yuan_to_cents(fields.get("TotalAmount", ""))
    tax = yuan_to_cents(fields.get("TotalTax", ""))

    # 1. 价税合计 = 不含税 + 税额（容差 1 分）
    if total is not None and ex_tax is not None and tax is not None:
        if abs(ex_tax + tax - total) > 1:
            warnings.append(
                f"价税合计不自洽：{ex_tax / 100:.2f} + {tax / 100:.2f} 不等于 {total / 100:.2f}"
            )

    # 2. 大写金额与小写一致
    words = (fields.get("AmountInWords") or "").strip()
    if words and total is not None:
        try:
            if parse_upper_amount(words) != total:
                warnings.append(f"大小写金额不一致：大写为「{words}」")
        except ValueError:
            warnings.append(f"大写金额无法解析：「{words}」")

    # 3. 个人抬头：无购买方税号
    buyer_tax = (fields.get("PurchaserRegisterNum") or "").strip()
    buyer_name = (fields.get("PurchaserName") or "").strip()
    if not buyer_tax:
        hint = f"购买方为个人抬头「{buyer_name}」，多数公司不可报销" if "个人" in buyer_name else "购买方无税号，多数公司不可报销"
        warnings.append(hint)

    # 4. 金额必须大于 0
    if total is not None and total <= 0:
        warnings.append("价税合计不大于 0，可能是红冲票或识别错误")

    # 5. 发票号码长度
    invoice_num = (fields.get("InvoiceNum") or "").strip()
    if invoice_num and len(invoice_num) not in (8, 20):
        warnings.append(f"发票号码长度异常：{len(invoice_num)} 位（应为 8 或 20）")

    # 6. 开票日期范围
    iso = parse_date(fields.get("InvoiceDate", ""))
    if iso:
        try:
            day = date.fromisoformat(iso)
        except ValueError:
            warnings.append(f"开票日期无效：{iso}")
        else:
            today = date.today()
            if day > today:
                warnings.append("开票日期晚于今天")
            elif day < date(today.year - 5, 1, 1):
                warnings.append("开票日期早于 5 年前")

    return warnings
