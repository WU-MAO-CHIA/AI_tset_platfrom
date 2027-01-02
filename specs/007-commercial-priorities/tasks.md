# 開發工作項目

## P0

- [X] 接上唯讀 SQLite 測資綁定、映射驗證、逐筆執行與報告。
- [X] 接上 JSON Webhook 投遞、重試與管理後台紀錄。
- [X] 接上管理員部署健檢及固定首跑案例。
- [X] 通過回歸、遷移與交付驗證。
- [ ] 依試點環境增設 PostgreSQL、MySQL 或 MSSQL 連線。
- [ ] 支援通知模板及 Slack、Teams、LINE 或 Email 投遞。

## P1

- [X] 受限 CI 憑證、清單觸發、執行結果及 JUnit XML。
- [X] 強化 RF 跨系統測試能力
  - [X] Runner 與本機執行支援 RequestsLibrary、DatabaseLibrary。
  - [X] 由 Runner 指定唯讀 SQLite 測試檔，隔離平台資料與憑證。
  - [X] 提供共用 Keyword，支援 Web、API、SQL 混合腳本及測試包匯出。
  - [X] 提供 AI 混合腳本提示與範例，以模擬模型回覆和真實 RF 驗證成功及不一致情境。
- [X] 可攜式 Robot Framework 測試包。
- [ ] 案例版本差異、回復及 AI 修補驗證。
- [X] 私有化備份與還原。

## P2

- [X] 品質趨勢與穩定度分析。
- [X] 多環境變數與共用 Keyword。
- [X] 產業驗收範本、測試環境驗證情境、AI 專案資料政策。
  - [X] 金融付款狀態與零售庫存一致性驗收。
  - [X] 服務就緒及環境識別，驗證錯誤站台會導致測試失敗。
  - [X] 全站模型限制、文字模式、停用 AI 及管理員權限驗證。
