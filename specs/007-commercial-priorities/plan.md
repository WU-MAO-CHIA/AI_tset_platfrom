# 首波實作與交付

1. 以可空欄位保留既有案例與執行結果，透過 Alembic 新增測資綁定和通知佇列。
2. 沿用 Robot Framework 變數檔與 Runner，讓同一測試的各列獨立輸出報告。
3. 清單寫入終態時一併寫入通知佇列，交由背景任務投遞。
4. 部署健檢重用已登記的 Runner，透過固定腳本驗收環境。

## 啟用與使用

- 升級服務時，從 `backend/` 使用專案虛擬環境執行 `python -m alembic upgrade head`，再啟動服務。
- 在「資料庫連線」登記已存在的外部 SQLite 檔案。從案例詳細頁填入 SQL 和欄位對應，例如 `case_input` 對應 `CASE_INPUT`，並在 `.robot` 以 `${CASE_INPUT}` 讀取。使用 `ORDER BY` 固定資料列順序。查詢筆數須介於 1 筆與設定上限之間，最多 30 筆。結果頁展開「動態測資」可逐筆檢查。
- 設定 `NOTIFICATION_WEBHOOK_URL` 並重啟後端。通知預設涵蓋清單失敗、錯誤、中斷與 Runner 新發生的離線、桌面鎖定。`NOTIFICATION_PUBLIC_BASE_URL` 用於產生前端結果連結。設定 `NOTIFICATION_WEBHOOK_SECRET` 時，接收端可驗證 `X-Autotest-Signature` 中以原始請求內容計算的 HMAC-SHA256。用 `Idempotency-Key` 去除重複投遞。「管理後台 → 執行通知」可查閱紀錄和重試失敗通知。
- 管理員可在「執行環境 → 部署健檢」執行首跑。若設定 `DEPLOYMENT_SMOKE_URL`，首跑會從 Runner 檢查受測端點 TCP 連線。

## CI/CD 首版

管理員在清單詳細頁建立限該清單使用的憑證。明文只在建立時顯示，請存入 CI 的 `AUTOTEST_CI_TOKEN` 機密變數。把平台 URL 設成 `AUTOTEST_URL`，然後在 pipeline 執行下列命令。實際的清單 ID 與 CI 工作識別碼由 pipeline 代入。

```text
python backend/scripts/run_ci_checklist.py CHECKLIST_ID --request-id PIPELINE_JOB_ID --junit junit.xml
```

同一憑證與 `--request-id` 組合會傳回既有的執行。案例全部通過時程式回傳 0，未通過時回傳 1，連線或等待逾時回傳 2。設定 CI 在成功與失敗時都收集 `junit.xml`。

- `POST /api/v1/ci/checklists/{checklist_id}/executions` 接受 `Authorization: Bearer` 及 `Idempotency-Key`，回傳執行 ID。
- `GET /api/v1/ci/executions/{execution_id}` 回傳終態與執行摘要。
- `GET /api/v1/ci/executions/{execution_id}/junit.xml` 提供終態報告。

## 強化 RF 跨系統測試能力

由 RF 腳本負責交易識別、取值、比對及失敗判斷。平台提供混合腳本提示、共用 Keyword、執行環境及匯出支援。第一版由 Runner 管理員指定專用唯讀 SQLite 測試檔。以同一訂單的網頁金額、API 欄位和 SQL 結果驗收，涵蓋一致、不一致與缺值情境。詳見 [操作說明](../../docs/rf-cross-system.md)。

## P2 品質分析與驗收

1. 從已結束的執行紀錄按 UTC 日彙總案例結果，依案例、版本與 Runner 以視窗函式計算通過狀態的切換次數。監控頁按需查詢近 7、30 或 90 天。
2. 沿用加密的 app_settings 與 RF 變數檔。每個 Runner 可獨立設定變數，優先順序從高到低為清單覆寫、SQL 動態測資、Runner 變數和案例預設值。移除 Runner 時清除其設定。
3. 將付款、庫存與環境驗證放進建立案例流程，共用 Acceptance.resource，支援試跑、清單和匯出。
4. 每套平台以一個專案管理 AI 政策。後端在呼叫模型前驗證允許的服務和模型 ID，限制上下文資料，政策無法讀取時停止請求。詳見 [操作與驗收說明](../../docs/quality-and-acceptance.md)。

## 可攜式 Robot Framework 測試包

在清單詳細頁選擇「下載 Robot 測試包」。ZIP 包含 Robot 腳本、本機可解析的資源、平台依賴與變數範本。`manifest.json` 記錄案例版本、檔名、執行平台及需另行提供的依賴。解壓縮後依內附 README 使用標準 `robot` CLI 驗收單一案例。平台儲存的測資值、外部資料庫連線和憑證由執行者另行提供。交付前請檢視腳本內原有的硬編碼資料。
