"""集中读取配置。全项目只在这里读环境变量一次。"""

import os
from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv

load_dotenv()

# 中国不实行夏令时，固定 UTC+8 永远正确，且不依赖 tzdata
CST = timezone(timedelta(hours=8))

BAIDU_API_KEY = os.getenv("BAIDU_API_KEY", "")
BAIDU_SECRET_KEY = os.getenv("BAIDU_SECRET_KEY", "")

APP_USER = os.getenv("APP_USER", "admin")
APP_PASSWORD = os.getenv("APP_PASSWORD", "")
ENABLE_DOCS = os.getenv("ENABLE_DOCS", "1") == "1"


def now_cst() -> datetime:
    """当前北京时间。"""
    return datetime.now(CST)
