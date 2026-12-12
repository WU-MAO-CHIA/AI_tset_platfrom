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

## 通知管道與模板

每個部署以 `NOTIFICATION_CHANNEL` 選擇一個管道。`webhook` 保留原始 JSON 與選用 HMAC，`slack` 使用 Incoming Webhook，`teams` 使用可接受 URL 驗證的 Teams Workflows，三者的網址設定在 `NOTIFICATION_WEBHOOK_URL`。`line` 使用 Messaging API 與接收者 ID。`email` 使用 STARTTLS 或 SSL SMTP，收件者可設定為團隊的郵件群組地址。完整設定見 `backend/.env.example`。[Slack Incoming Webhooks](https://api.slack.com/messaging/webhooks) · [Teams Workflows](https://learn.microsoft.com/en-us/connectors/teams) · [LINE Messaging API 重試](https://developers.line.biz/en/docs/messaging-api/retrying-api-request/)

可用 `NOTIFICATION_EXECUTION_TEMPLATE` 和 `NOTIFICATION_RUNNER_TEMPLATE` 自訂訊息。例如 `清單 $status，通過 $passed/$total，報告 $report_url` 或 `Runner $runner_name：$status`。管理後台會顯示事件管道、投遞狀態及重試結果。

## 遠端測資資料庫

遠端連接器是選配。從 `backend/` 安裝 `requirements-db-connectors.txt`，SQL Server 另需系統層的 Microsoft ODBC Driver 18。部署時設定 `TEST_DB_ALLOWED_TARGETS`，以逗號分隔資料庫協定、主機及連接埠。管理員可以登記允許的 PostgreSQL、MySQL 或 SQL Server 測試資料庫。請使用僅授權 SELECT 的資料庫使用者。PostgreSQL 與 MySQL 使用唯讀交易及 TLS 主機驗證，SQL Server 使用加密 ODBC 連線及部署提供的唯讀帳號。遠端連線字串在平台資料庫中以密文保存。[PostgreSQL TLS](https://www.postgresql.org/docs/current/libpq-connect.html) · [PyMySQL TLS](https://pymysql.readthedocs.io/en/latest/modules/connections.html) · [SQL Server ODBC 加密](https://learn.microsoft.com/en-us/sql/connect/odbc/major-version-differences)

連線登記後可供手動查詢、案例動態測資或工作流程對帳使用。實機測試使用 `AUTOTEST_QA_POSTGRESQL_DSN`、`AUTOTEST_QA_MYSQL_DSN` 或 `AUTOTEST_QA_MSSQL_DSN`，只執行參數化的 `SELECT`。未提供的引擎會略過實機測試。

本次在隔離 Docker 網路驗證了 PostgreSQL 17、MySQL 8.4 及 SQL Server 2022 搭配 ODBC Driver 18。三種引擎均通過自建測試 CA 的 TLS 驗證、連線探測與具名參數查詢。PostgreSQL 額外確認交易處於唯讀模式。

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

## 腳本版本與定位器修補

案例詳細頁的「Robot Framework 腳本版本」可檢查變更者、差異和內容指紋，也可試跑舊版或回復。回復會保留新版本。先試跑目前儲存的腳本，再填寫失敗步驟所在的公開測試頁面網址，即可重新取得元素與 AI 修補差異。重新探勘使用新的 Chromium 工作階段，只允許 GET 和 HEAD，並沿用既有的公開網址限制。需要操作頁面時也可使用頁面探勘已取得的目錄。AI 可提出單一定位器替換，預覽差異後可先試跑或套用並重跑。若腳本在檢視後被改過，系統會要求重新產生差異。

## 私有化備份與還原

備份涵蓋 SQLite 快照、Robot 腳本、附件及執行報告。從 `backend/` 以專案虛擬環境執行下列命令。停用服務後建立備份，可讓資料庫和執行產物位於同一維護時間點。

```text
python -m scripts.manage_backup create ../autotest-backup.zip
python -m scripts.manage_backup verify ../autotest-backup.zip
python -m scripts.manage_backup restore ../autotest-backup.zip ../autotest-restored
```

還原目的地須是尚未存在的同層目錄。完成後以還原的資料和相容的程式碼版本啟動，再以「部署健檢」驗收。遷移版本顯示在命令輸出。若要一起備份環境設定，可以在建立備份時加入 `--environment-file .env`，並將封存檔放在受控位置。若環境設定由獨立的機密管理系統提供，搬遷時沿用原有的加密金鑰。

## 測試品質趨勢

管理員可在「監控儀表板 → 測試品質趨勢」查看 7、30 或 90 天的案例通過率、清單失敗數和平均耗時。案例通過率與工時估算使用通過或失敗的有效判定。工時估算依輸入的每案例人工時間計算。不穩定案例候選依相同案例版本、腳本指紋與 Runner 比較相鄰結果，避免把更換腳本或環境造成的結果變動混入同一組樣本。

在「監控儀表板 → 排隊中」可逐筆勾選或全選，再按「取消所選排隊」。確認後，系統取消仍處於排隊狀態的項目，回報已取消與已離開佇列的數量，並重新整理剩餘順位。

## 多環境變數與共用 Keyword

管理員可在「管理後台 → 測試資產」維護 DEV、UAT 或 STAGING 變數集及共用 `.resource`。變數在資料庫及佇列中皆以密文保存，管理介面遮罩機密值。設定 `TEST_GLOBAL_PROFILE` 為變數集名稱可提供全域值。手動執行清單時可選擇受測環境並覆寫同名的全域值。案例變數依序套用案例預設、受測環境、資料列、清單覆寫以及流程傳入值。

案例可用 `Resource    ${CURDIR}/../resources/login.resource` 匯入已登記的共用 Keyword。系統會把資源放進 Runner 工作目錄，也會在下載測試包時一併輸出解析到的共用資源。

## 驗收範本

在「測試清單」選擇「從驗收範本建立」。訂單跨系統驗收會建立三個依序執行的案例，從 Web 取得訂單編號，交由 Windows ERP 核准，最後回 Web 確認並對帳。建立時指定 Linux 與 Windows Runner，執行前依範本列出的變數設定測試網址、元素定位器和 ERP 路徑，再選擇對應環境執行。

登入與驗證範本使用測試環境的受控端點。將 `AUTH_TEST_ENDPOINT` 設為 Runner 可達的測試端點。端點接收 JSON 欄位 `scenario`，以 HTTP 200 回傳 JSON 欄位 `status`。四組契約為 `success → verified`、`invalid → rejected`、`expired → expired` 與 `locked → locked`。

訂單範本已驗證案例建立、Runner 分派、輸出宣告與對帳設定。驗證範本以 Robot Framework 對本機模擬端點執行四個情境並全部通過。

## 系統別 AI 政策

管理員在「管理後台 → 系統別管理」可設定沿用全域模型、僅使用私有 Ollama 或停用 AI。使用私有 Ollama 時，部署須設定 `OLLAMA_BASE_URL`，並在政策填入以 `ollama:` 開頭的模型 ID。該系統別套用指定模型，即使請求帶入其他模型。各系統別的既有案例預設沿用原本的模型行為。

政策套用於有系統別的案例草稿、已儲存案例的 AI 對話與程式碼預覽、AI 頁面探勘、失敗試跑分析及定位器修補。建立案例時先選擇系統別，草稿 AI 才能套用對應政策。受政策限制的案例由管理員調整系統別。未指定系統別的草稿與既有的獨立 Runner API 仍使用全域設定。
