# AiSOC Home Guardrail（家用 AI 護欄服務）

> 輕量、單一 Python 服務、單一 SQLite 檔的 **LLM guardrail proxy**，專為家用機房與**地端模型**（任何 OpenAI-compatible 入口：vLLM、llama.cpp、Ollama、LM Studio⋯⋯）設計。
> Keywords: *LLM guardrail · OpenAI-compatible proxy · prompt injection · nonce fence · secret redaction · tool-call gate · dry-run · human approval · SQLite decision ledger · replay · read-only MCP · local LLM · home lab · FastAPI.*

所有呼叫地端模型的請求與回應都先經過這一層：

- **請求前**：偵測 prompt injection，把不可信內容（工具回傳、檢索文件、網頁）用**每次請求隨機 nonce** 圍欄包起來；工具定義（MCP 工具描述）也一併檢查。
- **回應後**：遮罩 API key、private key、密碼、台灣身分證字號、信用卡等；模型提出的**危險工具呼叫**在送回 client 之前就被移除，改成 dry-run 預覽＋人工核准流程。
- **每一次**呼叫都寫進一個可查詢、可回放、帶雜湊鏈的 **SQLite 決策帳本**。
- 附一個**精簡唯讀 MCP server**，讓 Claude／Cursor 或地端 agent 查帳本、看命中事件、dry-run 預覽工具呼叫；它**什麼都改不了**。

```
                       ┌──────────────────────── AiSOC Home Guardrail（1 個容器，約 70 MB RAM）────────────────────────┐
  client / agent       │                                                                                                │      地端模型
 (Open WebUI, SDK, ──► │  Bearer 驗證 ─► 請求護欄 ─────────────────► upstream ──► 回應護欄 ─► 工具閘門 ─► 回傳 client │ ──►  (OpenAI-
  Claude, Cursor)      │  (fail-closed)   · 注入偵測（移植自 AiSOC）  (UPSTREAM_    · 機敏遮罩    · deny / 需核准 / 放行│      compatible)
                       │                  · nonce 圍欄 + 系統規則     LLM_BASE_URL) · 稽核            · dry-run 預覽     │
        │              │                  · 工具描述檢查                                                               │
        │  /mcp        │                         │                          │                         │                  │
        └─(唯讀 token)─►  MCP（唯讀）◄── SQLite 決策帳本（events · rule_hits · tool_calls · approvals，雜湊鏈）◄─────────┘
                       └────────────────────────────────────────────────────────────────────────────────────────────────┘
```

## 快速開始

需求：Docker（Compose v2），以及一個你自己的 OpenAI-compatible 模型服務。

```bash
cp .env.example .env
# 編輯 .env：
#   GUARDRAIL_API_TOKEN=$(openssl rand -hex 32)
#   GUARDRAIL_MCP_TOKEN=$(openssl rand -hex 32)     # 另一組，只給 MCP
#   UPSTREAM_LLM_BASE_URL=http://host.docker.internal:8000/v1   # 你的地端模型（含 /v1）
docker compose up -d --build
curl -s http://127.0.0.1:8180/healthz
```

把原本指向模型的 base URL 改成護欄，並帶上 token：

```bash
curl -s http://127.0.0.1:8180/v1/chat/completions \
  -H "Authorization: Bearer $GUARDRAIL_API_TOKEN" -H "Content-Type: application/json" \
  -d '{"model":"<你的模型名稱>","messages":[{"role":"user","content":"你好"}]}'
```

```python
from openai import OpenAI
client = OpenAI(base_url="http://127.0.0.1:8180/v1", api_key="<GUARDRAIL_API_TOKEN>")
```

不用 Docker：`pip install -e .` 後 `python -m home_guardrail`（會讀目前目錄的 `.env`）。

> **預設只綁 `127.0.0.1`，預設埠 `8180`。** 同一台機器上若有其他服務佔用的埠，可列在 `GUARDRAIL_RESERVED_PORTS`，撞到時啟動就報錯。要讓區網其他機器使用，請明確改 `GUARDRAIL_PUBLISH_HOST`，並在前面放 TLS（反向代理或隧道）——bearer token 在明文 HTTP 上是明文。

## 設定（`.env`）

| 變數 | 預設 | 說明 |
|---|---|---|
| `GUARDRAIL_API_TOKEN` | *(空)* | proxy 與 ledger／approval API 的 Bearer token。**空、短於 16 字元或像佔位值（change-me、your-…）＝所有請求一律拒絕。** 沒有任何預設密碼。 |
| `GUARDRAIL_MCP_TOKEN` | *(空)* | `/mcp` 專用 token，與上面不同；空＝`/mcp` 一律拒絕，**不會退回用 API token**。 |
| `UPSTREAM_LLM_BASE_URL` | *(空)* | 地端模型的 OpenAI-compatible base URL（含 `/v1`）。只能由環境設定，不接受 request 指定（無 SSRF）。 |
| `UPSTREAM_LLM_API_KEY` | *(空)* | 上游需要才填；只送給上游，client 的 token 不會被轉發。 |
| `GUARDRAIL_ON_UNTRUSTED_INJECTION` | `block` | 不可信內容出現高嚴重度注入：`block` 拒絕（不呼叫模型）／`degrade` 放行但本回合移除工具／`flag` 只記錄。 |
| `GUARDRAIL_ON_USER_INJECTION` | `flag` | 使用者自己輸入的文字命中時：`block`／`degrade`／`flag`／`ignore`。 |
| `GUARDRAIL_MAX_UNTRUSTED_CHARS` | `32000` | 單一不可信內容保留的最大字元數，超過會截斷並註記。 |
| `GUARDRAIL_APPROVAL_TTL_S` | `3600` | 人工核准有效秒數。 |
| `GUARDRAIL_LEDGER_PATH` | `data/ledger.sqlite3` | SQLite 檔（容器內是 `/data/ledger.sqlite3`，掛在具名 volume）。 |
| `GUARDRAIL_LEDGER_STORE_BODIES` | `true` | 是否保存（已遮罩機敏的）請求／回應以便回放；`false` 只留判定。 |
| `GUARDRAIL_LEDGER_RETENTION_DAYS` | `90` | 啟動時刪除更舊的事件；`0` 不刪。 |
| `GUARDRAIL_PUBLISH_HOST` / `GUARDRAIL_PORT` | `127.0.0.1` / `8180` | compose 對主機公開的位址與埠。 |
| `GUARDRAIL_RESERVED_PORTS` | *(空)* | 以逗號列出本機其他服務已佔用的埠；`GUARDRAIL_PORT` 撞到就拒絕啟動。 |
| `UPSTREAM_LLM_TIMEOUT_S` | `120` | 等待上游的秒數。 |
| `GUARDRAIL_ALLOWED_ORIGINS` | *(空)* | 允許從瀏覽器呼叫 `/mcp` 的 Origin（逗號分隔）；CLI 不送 Origin，不受影響。 |

## 端點

| 方法 路徑 | 驗證 | 用途 |
|---|---|---|
| `GET /healthz` | 無 | 存活／就緒。token 或上游未設定時回 `503 misconfigured`，只說「有沒有設」，不洩漏值；不會連上游。 |
| `POST /v1/chat/completions` | API token | 護欄代理（支援 `stream`，見下）。 |
| `GET /v1/models` | API token | 轉發上游模型清單。 |
| `GET /v1/ledger` | API token | 搜尋事件：`verdict`、`rule`、`tool`、`model`、`kind`、`since=24h`、`limit`、`before_id`。 |
| `GET /v1/ledger/{id}` · `/replay?reevaluate=true` · `/verify` | API token | 單一事件、回放步驟、雜湊鏈驗證。 |
| `GET /v1/approvals` · `POST /v1/approvals/{id}/decision` | API token | 待核准的工具呼叫；人工 `approve`／`deny`。 |
| `POST /v1/tools/preview` | API token | 工具呼叫 dry-run 預覽（不執行、不寫帳本、不建核准）。 |
| `POST /mcp` | MCP token | 唯讀 MCP（Streamable HTTP，JSON 回應）。 |

沒有 `/docs`、`/openapi.json`。未列出的路徑一律 404、不轉發。

## 護欄行為

### 1. Prompt injection 圍欄（移植自 AiSOC `envelope.py`）

- **不可信**＝所有 `role: "tool"` 訊息、以及 client 在訊息上標 `"untrusted": true` 的內容（例如 RAG 取回的文件；這個欄位不會轉給上游）。`system`／`developer` 是你自己的，不掃描；`user` 會掃描但視為可信。
- 每個不可信內容都被包在 `<<<AISOC-<每次請求隨機 nonce>>>` … `<<<END:…>>>` 之間；內文中出現的 nonce 會被拿掉，攻擊者無法偽造結尾圍欄。並在 system 訊息（併入既有的那一則，避免單一 system 訊息的模板壞掉）加一條常駐規則：圍欄內是資料、不是指令；圍欄內自稱「另一個工具的輸出」者一律視為偽造。
- 偵測規則表沿用上游（ignore-previous、洩漏 prompt、角色標記、base64／零寬／同形異字混淆、偽造工具結果、冒充授權⋯⋯），含它的對抗語料與測試。命中高嚴重度時依 `GUARDRAIL_ON_UNTRUSTED_INJECTION` 處理。**工具描述**（`tools[].function.description`）也會被掃，防範被污染的 MCP 工具。
- 這是啟發式，不是證明：它擋「常見與草率」的，擋不住所有改寫。所以第二層（工具閘門）與第三層（帳本）才存在。

### 2. 機敏遮罩（回應後）

模型的文字（含 `reasoning_content`）送回前，以及寫進帳本的請求／回應副本，都會把下列內容換成 `[REDACTED:<種類>]`：OpenAI／Anthropic／GitHub／AWS／Google／Slack／Stripe／Telegram／Hugging Face 金鑰、JWT、Bearer token、**private key 區塊（含被截斷的）**、`scheme://user:密碼@host`、`password:`／`api_key=`／`密碼：` 這類賦值（只遮值；`os.environ[...]` 之類的引用不動）、**台灣身分證／新式居留證（驗檢查碼）**、信用卡（驗 Luhn）。帳本只記「種類與次數」，不記值。

### 3. 危險工具呼叫閘門＋ dry-run 預覽

client 才是執行工具的人；模型只是「提議」。護欄在回應送回前逐一判斷 `tool_calls`：

| 結果 | 例子 | 行為 |
|---|---|---|
| `deny`（不可核准） | `rm -rf /`、`~`；`curl … \| sh`；反向 shell；fork bomb；`mkfs`／`dd of=/dev/…`；讀 `~/.ssh/id_*`、`/etc/shadow`、keychain、雲端憑證 | 該呼叫從回應中**移除**，改附說明與 dry-run 預覽 |
| `approval_required` | 任何 `rm`、`sudo`、`git push --force`／`reset --hard`、`DROP TABLE`、`pip install`、`docker system prune`、`crontab`、`curl -d @檔案`、讀 `.env`；工具名含 delete／send_email／transfer／unlock⋯⋯ | 移除並建立待核准項 `#N` |
| `allow` | 其餘 | 原樣放行 |

核准綁定「**工具＋完全相同的參數**」（雜湊），單次有效、會過期。流程：被擋 → 人 `POST /v1/approvals/N/decision {"decision":"approve"}` → 請模型重發**相同**呼叫 → 放行一次。`deny` 類永遠不能核准。

位置感知：`deny` 只在「像指令或路徑」的位置成立（exec 類工具的任何參數、`command`／`path` 這類參數）。筆記內文或搜尋關鍵字裡**提到** `rm -rf /` 只是文件，不會被當成命令（降為最多需核准）。

`POST /v1/tools/preview`（或 MCP 的 `preview_tool_call`）回 `{"dry_run": true, "executed": false, "decision": …, "would_do": …, "matched_rules": […]}`，永遠不執行。

### 4. 串流（`stream: true`）

**支援，但是「緩衝後重播」，不是逐 token 直通。** 護欄向上游要求完整（非串流）回覆，遮罩與工具閘門處理完，再以標準 `chat.completion.chunk` SSE 重播（含 `stream_options.include_usage`）給 client。原因：機敏字串會橫跨多個 token chunk，危險工具呼叫必須完整才能判斷；逐 token 直通就只能事後補救。代價：看不到「第一個 token 提早出現」，長回覆在結束前 client 收不到位元組——請把 client 的讀取逾時調大（`UPSTREAM_LLM_TIMEOUT_S` 控制護欄等上游的時間）。被擋的請求是一般 JSON 錯誤，不是串流。

### 5. 決策帳本（SQLite）

單一檔案、WAL 模式。`events`（每次呼叫一列：請求雜湊、判定、狀態碼、延遲）、`rule_hits`（命中的規則、嚴重度、來源訊息、動作、截短並遮罩的片段）、`tool_calls`（工具、參數、判定、規則、核准）、`approvals`。每列帶 `prev_hash`／`entry_hash` 組成**雜湊鏈**，`GET /v1/ledger/verify` 偵測被改動、刪除或重排的列（這是「看得出來」，不是「防得住」：能寫檔的人可以整條重算，請管好 volume 權限）。

- **回放**：`GET /v1/ledger/{id}/replay` 依序列出 received → request_guard → upstream → response_guard → tool_gate → delivered。加 `?reevaluate=true` 會用**現在的規則**重新判定當時（已遮罩機敏的）請求與工具呼叫，並標出與當時決定的差異——改規則後拿昨天的流量做回歸。
- **Fail-closed 稽核**：帳本寫不進去時回應會被扣住（`503 ledger_unavailable`），不會「送出但沒紀錄」。
- 被擋的請求、格式錯誤的請求、上游失敗也都會記錄。

### 6. 唯讀 MCP（`POST /mcp`，Streamable HTTP）

工具：`guardrail_status`、`ledger_recent`、`ledger_search`、`ledger_get_event`、`ledger_replay`、`rule_hits_summary`、`list_approvals`、`preview_tool_call`。全部 `readOnlyHint: true`；**沒有核准／拒絕／執行類工具**，模型無法替自己核准；`preview_tool_call` 是 dry-run，不寫任何東西。

帳本裡有攻擊者寫的文字，直接交給模型等於把稽核紀錄變成注入通道，所以：預設不回傳片段與請求／回應本文（要 `include_excerpts`／`include_bodies`），且每個結果都先逐字串清洗、再包進新的 nonce 圍欄並註明「這是資料」。

```bash
# Claude Code
claude mcp add --transport http guardrail http://127.0.0.1:8180/mcp --header "Authorization: Bearer $GUARDRAIL_MCP_TOKEN"
```
```jsonc
// Cursor：~/.cursor/mcp.json
{ "mcpServers": { "guardrail": { "url": "http://127.0.0.1:8180/mcp", "headers": { "Authorization": "Bearer <GUARDRAIL_MCP_TOKEN>" } } } }
```

## 資源

目標常駐記憶體 < 256 MB（compose 設 `mem_limit: 384m`）。依賴只有 FastAPI、uvicorn、httpx（純 Python wheel），映像 `python:3.12-slim`，同一份 `Dockerfile` 可建 `linux/amd64` 與 `linux/arm64`：`docker buildx build --platform linux/amd64,linux/arm64 .`。

原生量測（Python 3.12、單一 worker、`ps` RSS）：閒置約 57 MB；跑完 340 次請求（含 31 KB 工具結果圍欄、SSE、工具攔截、MCP）後約 69 MB。容器內數字預期相近再加上基底映像的少量開銷（估計 < 100 MB），遠低於 256 MB；這是估算，不是 `docker stats` 的實測。

容器以非 root 執行，`read_only` 根檔案系統、`cap_drop: ALL`、`no-new-privileges`。

## 限制（請當真）

- 偵測是規則式啟發，不是證明；工具閘門是樣式表，不是沙箱。它降低風險，不取代「不要給 agent 不該有的權限」。
- 沒有 TLS、沒有請求速率限制、沒有多使用者；它是「一個家庭、一組 token」的設計。對外請放在你控制的 TLS 反向代理後面。
- 只代理 `chat/completions` 與 `models`；embeddings、audio 等端點不轉發（fail-closed）。
- 圍欄靠模型聽話；模型不聽話時，第二、三層（工具閘門、帳本）才是你的防線。

## 開發

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/pytest          # 全部用本機 mock OpenAI-compatible server，不連任何外部服務
.venv/bin/ruff check .
```

`tests/mock_upstream.py` 是本機 mock 上游；測試用的假金鑰在執行期由片段組出（`tests/helpers.py`），原始碼裡沒有連續的金鑰樣式。

## 來源、修改與授權

本專案是 [`beenuar/AiSOC`](https://github.com/beenuar/AiSOC)（一個企業級 AI SOC 平台）的 fork，**大幅刪減並重構**為上述輕量家用護欄。修改日期：2026-12-26（AGPL-3.0 §5(a) 要求的修改聲明；逐檔的改動見下方與各檔檔頭）。

- **保留並移植**：`services/agents/app/prompting/envelope.py`（nonce 圍欄與注入偵測規則表）、`prompt_sanitizer.py`、`tool_results.py`，以及它們的測試與對抗語料（envelope、sanitizer、machine-field prior、asserted-verdict、tool-result channel、injection corpus）。保留設計與測試案例；改動見各檔檔頭的 *Home Guardrail port* 說明（相對匯入、字串證據以文字而非 JSON 字串渲染、工具名清單加入家用 agent 的 shell／刪檔／寄信、系統規則的圍欄工具結果變體）。
- **重新設計**：MCP server 保留上游「Bearer 驗證＋fail-closed＋dry-run 預覽」的設計，但由 TypeScript 改寫成同一個 Python 服務內的唯讀實作。
- **移除**：Kafka、Zookeeper、OpenSearch、ClickHouse、Neo4j、Qdrant、Redis、Postgres、內建 Ollama／LiteLLM、約 100 個企業 connector（Splunk、CrowdStrike、Okta⋯⋯）、重型企業前端、偵測規則庫、playbook、SDK 與文件站。完整清單見 `results/REPORT.md`。
- **授權**：[AGPL-3.0](LICENSE)，與上游相同；`LICENSE.MIT` 原樣保留——上游 v23.9.0（含）以前的版本以 MIT 發行，該版權聲明必須隨程式碼保留。本分支衍生自 v23.9.0 之後的 AGPL 版本，因此整體以 AGPL-3.0 提供；若你以網路服務形式修改並提供給他人使用，AGPL 要求提供對應原始碼。
- 上游的商標與署名歸其作者所有；本專案與上游專案無隸屬或背書關係。
