# 票据夹 · 发票识别与报销归档

上传一张发票图片，自动识别金额、开票日期、销售方，归档入库，支持一致性校验、按月统计和导出 Excel 报销单。

本地单用户自用工具，不做多用户、不做权限体系，只加一层访问口令用于公网部署。

---

## 功能

- **上传识别** —— 调用百度智能云「增值税发票识别」，返回 60+ 字段，提取其中的结构化信息
- **幂等去重** —— 按文件 SHA256 判重，同一张票传多次只记一笔，第二次不再调用接口（0.02s 返回）
- **六条一致性校验** —— 价税合计自洽、大小写金额一致、个人抬头、金额异常、票号长度、日期范围
- **列表与分页** —— 缩略图 + 金额 + 日期 + 销售方，服务端分页
- **统计** —— 合计金额、本月金额、近 6 个月分布
- **导出 Excel** —— 一行一张票，含合计行，可直接交给财务
- **访问口令** —— HTTP Basic 认证，浏览器自带登录弹窗；接口文档可通过开关关闭

---

## 技术栈

| 层 | 选型 | 说明 |
|---|---|---|
| Web 框架 | FastAPI 0.168 | 自动生成 `/docs`，类型注解即校验 |
| 数据库 | SQLite | 单文件，零安装；表结构按 MySQL 可迁移的方式写 |
| OCR | 百度智能云 增值税发票识别 | 个人认证 1000 次/月 |
| 前端 | 原生 HTML + fetch | 单页，无构建步骤，无 CDN 依赖 |
| Excel | openpyxl | 内存生成，不落临时文件 |
| 访问控制 | HTTP Basic Auth | FastAPI 中间件，`secrets.compare_digest` 防时序攻击 |
| 进程托管 | systemd | 开机自启、崩溃自动重启、日志统一收集 |

---

## 目录结构

```
invoice-app/
├── main.py              # 接口层：路由、认证中间件、请求校验、响应组装
├── ocr.py               # 外部依赖层：百度 OCR 调用与错误码映射
├── db.py                # 数据层：建表、迁移、增删查
├── checks.py            # 业务规则：中文大写金额解析 + 六条校验
├── config.py            # 配置层：环境变量、北京时间
├── static/index.html    # 单页前端
├── tests/test_checks.py # 26 个单元测试
├── docs/踩坑记录.md      # 实际遇到的问题与面试讲法
├── uploads/             # 图片文件（git 忽略）
├── invoice.db           # SQLite 数据库（git 忽略）
├── .env                 # 密钥（git 忽略）
├── .env.example         # 配置模板
├── requirements.txt
└── pytest.ini
```

分层原则：**接口层不写 SQL，数据层不调 OCR，规则层不碰网络和数据库。**

---

## 快速开始

### 1. 环境

Python 3.11（服务器上用 3.12 也已验证）。

```powershell
conda create -n invoice python=3.11 -y
conda activate invoice
```

### 2. 安装依赖

```powershell
pip install -r requirements.txt -i https://mirrors.aliyun.com/pypi/simple/
```

> 清华镜像对部分 wheel 会返回 403，阿里云镜像实测稳定。

### 3. 配置

去 [百度智能云控制台](https://console.bce.baidu.com/ai/#/ai/ocr/overview/index) → 文字识别 → 应用列表，复制 API Key 和 Secret Key。

```powershell
copy .env.example .env
```

编辑 `.env`，五项都要确认：

```ini
BAIDU_API_KEY=你的_API_KEY
BAIDU_SECRET_KEY=你的_SECRET_KEY

APP_USER=admin
APP_PASSWORD=你的访问口令
ENABLE_DOCS=0
```

| 变量 | 说明 |
|---|---|
| `BAIDU_API_KEY` / `BAIDU_SECRET_KEY` | 调 OCR 用，`ocr.py` 拿它们换 `access_token` |
| `APP_USER` / `APP_PASSWORD` | 浏览器登录框的账号密码。**`APP_PASSWORD` 留空 = 完全不验证**，只适合本机调试 |
| `ENABLE_DOCS` | `1` 保留 `/docs`；公网部署必须设 `0` |

注意：等号两边不能有空格，值不要加引号，值里不要出现 `#`（会被当注释）。

先单独验证密钥可用：

```powershell
python ocr.py uploads/某张发票.png
```

能打印出发票号码和金额，说明认证通过。

### 4. 运行

```powershell
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

| 地址 | 用途 |
|---|---|
| http://127.0.0.1:8000 | 主页面 |
| http://127.0.0.1:8000/docs | 接口调试文档（仅 `ENABLE_DOCS=1`） |
| http://127.0.0.1:8000/health | 健康检查，免认证 |

---

## 部署到云服务器

已在腾讯云轻量应用服务器（2 核 2G / 40GB / Ubuntu 24.04 LTS）上完整走通。

### 1. 准备系统

```bash
sudo apt update && sudo apt install -y git python3-venv
```

只装这两个：依赖全是纯 Python wheel，不需要 `build-essential`。

> 不要执行 `do-release-upgrade`。系统提示有新版 LTS 可用是正常的，跨版本升级不是部署的一部分。

### 2. 拉取代码

```bash
cd ~
git clone https://github.com/488552/invoice-app.git
cd invoice-app
```

### 3. 虚拟环境与依赖

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt -i https://mirrors.aliyun.com/pypi/simple/
```

### 4. 写配置

```bash
cp .env.example .env
nano .env
chmod 600 .env
```

`chmod 600` 让密钥文件只对属主可读写。

### 5. 放行端口

腾讯云控制台 → 轻量应用服务器 → 实例 → **防火墙** → 添加规则：

| 字段 | 值 |
|---|---|
| 应用类型 | 自定义 |
| 协议 | TCP |
| 端口 | 8000 |
| 来源 | 全部 IPv4（`0.0.0.0/0`） |

云服务器有两道门：控制台防火墙 + 系统内服务监听。只开一道，外网访问不了。

### 6. 用 systemd 托管

`sudo nano /etc/systemd/system/invoice.service`：

```ini
[Unit]
Description=Invoice Manager Web Service
After=network.target

[Service]
Type=simple
User=ubuntu
WorkingDirectory=/home/ubuntu/invoice-app
ExecStart=/home/ubuntu/invoice-app/.venv/bin/uvicorn main:app --host 0.0.0.0 --port 8000
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```

启用：

```bash
sudo systemctl daemon-reload
sudo systemctl enable invoice
sudo systemctl start invoice
sudo systemctl status invoice
```

三个关键点，写错任何一个都会失败：

- `ExecStart` 必须是**绝对路径**。写 `uvicorn` 会得到 `status=203/EXEC`，因为 systemd 不经过 shell，没有 `PATH`
- `WorkingDirectory` 必须设成项目根目录。否则 `load_dotenv()` 读不到 `.env`，`invoice.db` 也会建到别处
- 改完 unit 文件必须 `daemon-reload`，否则 systemd 用的还是缓存里的旧内容

### 7. 验证

```bash
curl -i http://127.0.0.1:8000/health     # 期望 200
curl -i http://127.0.0.1:8000/           # 期望 401 + www-authenticate

sudo reboot     # 等 40 秒后重连，服务应自动起来
```

### 8. 日常运维

```bash
sudo systemctl status invoice      # 状态
sudo systemctl restart invoice     # 改了代码或 .env 之后
sudo journalctl -u invoice -f      # 实时日志，Ctrl+C 退出
```

更新代码：

```bash
cd ~/invoice-app
git pull
sudo systemctl restart invoice
```

### 9. 安全须知

**HTTP Basic 的凭据只是 base64，不是加密。** 在没有 HTTPS 的情况下直接暴露公网，密码可被链路上的中间人读取。

- 只在自己控制的网络（家里 WiFi、手机热点）使用，风险可接受
- 公共网络下不要登录
- 不要把 URL 和口令一起发给别人
- 真要长期使用，必须上 HTTPS（Nginx + 证书，或 Cloudflare Tunnel）

---

## API

除 `/health` 外，所有接口都需要 HTTP Basic 认证。未携带或凭据错误返回 `401` 并带 `WWW-Authenticate` 头。

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/` | 主页面 |
| GET | `/health` | 健康检查，返回 `{"ok": true}`，免认证 |
| POST | `/upload` | 上传图片，返回识别结果 + 是否重复 |
| GET | `/invoices?limit=20&offset=0` | 分页列表，返回 `total / limit / offset / items` |
| GET | `/stats` | 合计金额、本月金额、近 6 个月分布 |
| GET | `/export.xlsx` | 导出 Excel 报销单（同时响应 HEAD） |
| GET | `/uploads/{file}` | 发票原件（静态文件） |

`limit` 限制在 1–100，超出返回 422。

---

## 设计说明

面试常问的几个决定，记在这里免得忘。

### 金额为什么存整数（分）

`21.09` 存成 `2109`。SQLite 的 `REAL` 是 IEEE 754 双精度，`0.1 + 0.2 = 0.30000000000000004`，`int(0.29 * 100)` 会得到 `28`，直接丢一分。财务对账要求分毫不差，浮点只能保证"大概率没错"。

展示时才除以 100，且固定两位小数。

### 为什么把原始响应整份存进 `raw_json`

解析逻辑会改。存了原始 JSON，改解析规则时可以用 `UPDATE` 重放历史数据，不用重新调接口、不花钱、不重新上传。

实际发生过一次：后来加校验规则时，用 `raw_json` 把存量记录全部重算了一遍。

### 重复上传怎么处理

按 `file_hash`（SHA256）分三段：

```
已存在且识别成功  → 直接返回历史记录，不存文件、不调接口
已存在但识别失败  → 复用已有文件，重试识别，更新记录
不存在            → 存文件 + 调接口 + 插入
```

只靠 UUID 文件名只能保证"文件名不撞"，保证不了"同一张票不重复记账"。

### 为什么先存盘再识别

识别失败时原图还在，可重试；原图也是报销审计的凭证。

代价是会产生"识别失败但有文件"的记录，用 `status='failed'` 标记，不隐藏。

### 为什么只返回白名单字段

百度返回里有 `PassengerIdNum`（身份证号）等隐私字段。全量返回等于把身份证发到前端、写进浏览器缓存。

上传接口返回 10 个字段，列表接口返回 12 个，都是白名单。

### 为什么所有 SQL 都用 `?` 占位

参数化查询让"数据"和"语法"在传输时分开，用户输入永远不可能变成 SQL 语句。同时自动处理引号转义（商户名带单引号不会报错）。

### 为什么用 HTTP Basic 而不是自己写登录页

单用户、自用、只有一个页面。Basic Auth 由浏览器原生实现：不需要登录页、不需要 session、不需要 cookie、不需要在前端存 token，中间件里十几行就完成。

代价是每个请求都要带凭据，且必须配 HTTPS 才安全——这在"已知限制"里写明，没有藏着。

### 为什么用 systemd 而不是 nohup

`nohup ... &` 只能解决"退出终端不退出进程"。它管不了三件事：服务器重启后自动拉起、进程崩溃后自动重启、日志无限增长撑满磁盘。

systemd 用 `Restart=always` + `enable`，把这三件事一起解决，并且 `journalctl` 统一收日志。

---

## 测试

```powershell
pip install pytest
pytest
```

26 个用例，覆盖中文大写金额解析（含「圆/元」「整」「零角分」）和六条校验规则。

---

## 已知限制

| 限制 | 影响 | 计划 |
|---|---|---|
| 只有 HTTP，没有 HTTPS | Basic 凭据可被中间人读取 | 上域名 + Nginx + 证书，或 Cloudflare Tunnel |
| 口令是全局单账号 | 无法区分"谁传的票" | 单用户场景不需要，不做 |
| 每次调用都重取 token | 每次多约 0.2 秒 | 加内存缓存，30 天有效 |
| 只支持增值税发票 | 火车票、出租车票识别不出 | 换「财务票据」混合接口 |
| 文件与记录可能断链 | 手删文件后前端图片 404 | 文件缺失时降级占位图 |
| 单进程单 worker | 并发能力有限 | 自用场景够用，不做扩展 |
| SQLite 单文件 | 多进程写入会锁 | 部署前按计划换 MySQL |

---

## 许可

个人项目，未指定开源许可。使用前请自行评估百度智能云的服务条款。