import base64
import os
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv()

API_KEY = os.getenv("BAIDU_API_KEY", "")
SECRET_KEY = os.getenv("BAIDU_SECRET_KEY", "")

TOKEN_URL = "https://aip.baidubce.com/oauth/2.0/token"
VAT_INVOICE_URL = "https://aip.baidubce.com/rest/2.0/ocr/v1/vat_invoice"

MAX_BYTES = 6 * 1024 * 1024

ERROR_HINTS = {
    6: "服务未开通，或应用没勾选「增值税发票识别」",
    17: "今日免费额度已用完",
    18: "QPS 超限，请求太快",
    110: "access_token 无效",
    111: "access_token 已过期",
    216201: "图片格式错误（只支持 jpg/jpeg/png/bmp）",
    216202: "图片尺寸错误（最长边需 <= 4096px）",
    216203: "图片大小超过限制（base64 后需 <= 8MB）",
    216630: "识别失败，可能是图片质量太差",
    282000: "百度服务内部错误，可重试",
    282810: "图片质量差，无法识别",
}


def get_access_token() -> str:
    """用 AK/SK 换 access_token，有效期 30 天。"""
    if not API_KEY or not SECRET_KEY:
        raise RuntimeError("缺少 BAIDU_API_KEY / BAIDU_SECRET_KEY，请检查 .env 文件")

    resp = requests.post(
        TOKEN_URL,
        params={
            "grant_type": "client_credentials",
            "client_id": API_KEY,
            "client_secret": SECRET_KEY,
        },
        timeout=10,
    )
    data = resp.json()

    if "access_token" not in data:
        raise RuntimeError(f"换取 token 失败：{data}")

    return data["access_token"]


def recognize_invoice(image_path: str | Path) -> dict:
    """把一张发票图片发给百度，返回 words_result 字典。"""
    path = Path(image_path)
    if not path.exists():
        raise FileNotFoundError(f"文件不存在：{path}")

    if path.stat().st_size > MAX_BYTES:
        raise ValueError(f"文件超过 6MB（{path.stat().st_size / 1024 / 1024:.1f}MB）")

    img_b64 = base64.b64encode(path.read_bytes()).decode("utf-8")
    token = get_access_token()

    resp = requests.post(
        VAT_INVOICE_URL,
        params={"access_token": token},
        data={"image": img_b64},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        timeout=30,
    )
    result = resp.json()

    code = result.get("error_code")
    if code:
        hint = ERROR_HINTS.get(code, "未知错误，查百度官方错误码表")
        raise RuntimeError(f"[{code}] {result.get('error_msg')} -> {hint}")

    return result


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("用法：python ocr.py <发票图片路径>")
        sys.exit(1)

    result = recognize_invoice(sys.argv[1])
    fields = result["words_result"]
    for key in [
        "InvoiceNum",
        "InvoiceDate",
        "SellerName",
        "AmountInFiguers",
        "TotalAmount",
        "TotalTax",
        "InvoiceType",
        "InvoiceTag",
    ]:
        print(f"{key:18}: {fields.get(key)}")

