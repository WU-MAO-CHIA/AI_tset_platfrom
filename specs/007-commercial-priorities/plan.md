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

## 跨 Runner 流程

在清單詳細頁啟用「跨 Runner 流程」。案例依清單順序及各自的 Runner 設定執行，清單可由手動、排程或 CI 觸發。前一階段未通過時，後續階段會在結果中標為略過。執行一旦排入佇列就使用當時的階段順序與輸出名稱。

例如在 Web 建單案例設定輸出 `ORDER_ID`，並從 `.robot` 使用下列方法。後續 Windows ERP 或 Web 查詢案例可讀取 `${ORDER_ID}`，並以此值回查交易。流程傳入的值會覆蓋同名的測資變數。

```robotframework
*** Settings ***
Library    ${CURDIR}/../libs/WorkflowOutputLibrary.py

*** Keywords ***
傳遞訂單編號
    [Arguments]    ${order_id}
    Set Workflow Output    ORDER_ID    ${order_id}
```

如果有輸出變數的階段使用資料庫動態測資，查詢必須回傳一筆。報告會排除用於交換變數的 `workflow_outputs.json`。

## 可攜式 Robot Framework 測試包

在清單詳細頁選擇「下載 Robot 測試包」。ZIP 包含 Robot 腳本、本機可解析的資源、平台依賴與變數範本。`manifest.json` 記錄案例版本、檔名、執行平台及需另行提供的依賴。解壓縮後依內附 README 使用標準 `robot` CLI 驗收單一案例。平台儲存的測資值、外部資料庫連線和憑證由執行者另行提供。交付前請檢視腳本內原有的硬編碼資料。

## 交易對帳

在跨 Runner 流程定義交易與欄位輸出，例如 `ORDER_ID`、`WEB_AMOUNT` 和 `ERP_STATE`。交易對帳可以比對不同階段提供的欄位，也可經登記的唯讀 SQLite 連線比對資料庫欄位。資料庫查詢以 `:id` 等具名參數綁定交易識別碼，每次查詢須回傳一筆資料。數值比對會把 `42.00` 與 `42` 視為相同金額。欄位不一致會使清單執行判定失敗，結果頁和離線報告會保留欄位差異，CI 的 JUnit XML 也會回報對帳失敗。
