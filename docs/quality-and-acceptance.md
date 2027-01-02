# 品質趨勢、驗收範本與 AI 資料政策

## 用 QA 和 UAT 驗收同一個服務

1. 管理員在「執行環境」分別開啟兩台 Runner 的「RF 變數」。每台 Runner 可設定一組變數，預設容器也能使用。填入名稱時直接寫 `BASE_URL`，不需要加上 `${}`。
2. 在「測試案例 → 建立測試案例」選擇「服務狀態與環境識別」並按「套用範本」。確認前置條件和步驟。若有既有草稿，套用前會詢問是否覆蓋。
3. 在「測試步驟」依服務實際路徑與欄位調整 RF 腳本，儲存後試跑。驗收範本可直接使用，不需要 AI 金鑰。
4. 把案例加入清單，分別選擇 QA 與 UAT 的 Runner 執行。若選擇 UAT 卻收到 QA 的健康檢查結果，報告會顯示「受測環境不符」。

下列網址僅供示範，請替換成 Runner 可存取的測試站台。

| 變數 | QA Runner | UAT Runner |
| --- | --- | --- |
| `BASE_URL` | `https://qa.example.test` | `https://uat.example.test` |
| `EXPECTED_ENV` | `qa` | `uat` |

環境變數由實際執行的 Runner 決定。平台在工作開始時讀取設定，透過 RF 變數檔套用，支援試跑、清單與排程。若同名，優先順序從高到低為清單覆寫、動態 SQL 測資、Runner 變數、案例測資、腳本預設值。RF 忽略名稱大小寫與底線。每個環境最多 50 個變數，每個值最多 2048 字元。移除所有列再儲存可清空設定。

設定值在平台資料庫加密儲存，僅管理員可透過管理 API 檢視與修改。**任何能在該 Runner 上執行的腳本都能讀取這些值**，執行報告也可能記錄內容。請只放非機密的測試設定。匯出的測試包需要另行提供變數，例如用 `robot --variable EXPECTED_ENV:qa --variable BASE_URL:https://qa.example.test` 加上腳本檔名。

## 範本與共用 Keyword

| 範本 | 除 BASE_URL 外的設定 | 驗收條件 |
| --- | --- | --- |
| 服務狀態與環境識別 | `EXPECTED_ENV` | GET `/health` 回傳 HTTP 200、`status` 為 `ok` 且 `environment` 符合指定環境 |
| 金融付款狀態驗收 | `PAYMENT_ID`、`EXPECTED_STATUS` | GET `/payments/{付款編號}` 的 `status` 符合既有測試付款紀錄的預期狀態 |
| 零售庫存一致性驗收 | `SKU`、[唯讀 SQLite 測試檔](rf-cross-system.md) | GET `/inventory/{SKU}` 的 `quantity` 與資料表 `inventory` 中同一 SKU 的數量相同 |

三種範本只會讀取資料，請使用不含敏感資訊的測試資料。腳本可載入 [Acceptance.resource](../backend/libs/Acceptance.resource) 自行組合驗證。該資源也包含跨系統比對 Keyword。以測試包匯出時，平台會附上引用的共用檔案與依賴清單。

```robotframework
*** Settings ***
Resource    ${CURDIR}/../libs/Acceptance.resource

*** Test Cases ***
驗收環境和付款狀態
    Verify Service Environment    ${BASE_URL}/health    ${EXPECTED_ENV}
    Check API Field    ${BASE_URL}/payments/${PAYMENT_ID}    status    ${EXPECTED_STATUS}
```

庫存比對使用 `Check API Against Database`。參數依序為網址、JSON 欄位、參數化 SELECT 查詢和各個綁定值。範本原始碼在 [frontend/src/templates](../frontend/src/templates)。

## 查看趨勢與反覆失敗的案例

管理員開啟「監控 → 品質趨勢」，選擇近 7、30 或 90 天及來源。移到每日長條或用鍵盤聚焦，可查看通過率、次數、失敗、錯誤及平均耗時。點「更新分析」可取得最新結果。

- 以案例結果建立時間按 UTC 日分組，包含今天。只計入已結束執行中的通過、失敗及錯誤。動態測資多列合計為一次案例結果。沒有紀錄的日期留白。
- 通過率以通過次數除以總次數。失敗及執行錯誤都算未通過。平均耗時只使用有耗時的紀錄。
- 同一案例、版本及 Runner 至少有三次結果，且通過和未通過之間切換至少兩次，才列入反覆變動清單。例如「通過 → 失敗 → 通過」符合條件。依切換次數顯示前 20 組，可點擊案例編號查看案例。這個指標協助找出要調查的案例，測資差異也可能造成結果變動。

## 管理模型與外送資料

目前每套平台視為一個專案。管理員在「管理後台 → AI 資料政策」設定，套用至全站後續請求。已啟動的探索工作會繼續執行。未設定時沿用既有 AI 行為。

- 可選擇已設定服務、僅限指定 Ollama 服務或停用 AI。Ollama 的實際位置取決於管理員設置的服務網址。
- 模型清單每行輸入一個完整 ID，留空時允許所選服務的所有模型。後端也會檢查直接指定的模型。若原模型被排除，請到「LLM 設定」切換允許的模型，再重新載入案例頁。
- 「只傳送本次輸入的文字」會排除自動附加的歷史對話、RF 腳本、頁面元素和附件，並停用 AI 頁面探索、驗證碼辨識及試跑失敗分析。平台仍會傳送功能所需的系統提示和本次請求提供的描述、步驟或訊息。這項設定不會刪除平台已儲存的資料，也不會自動遮蔽輸入中的機密。
- 政策無法解密或內容損毀時暫停 AI 請求。此政策管理平台內建 AI 功能。執行自訂腳本的網路權限需另由 Runner 部署環境限制。
