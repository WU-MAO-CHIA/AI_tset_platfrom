# 用 RF 比對網頁、API 和資料庫

一筆訂單在三個系統的金額都應為 `125`。從網頁讀取訂單編號 `0007` 後，用該編號查詢 API 和測試資料庫。若資料庫回傳 `999`，RF 會在 `Check Cross System Value` 回報「資料庫與畫面值不一致」。完整腳本見 [cross_system.robot](../backend/examples/cross_system.robot)。

## 在案例中使用

1. 在新案例的「測試步驟」開啟空白 AI 對話，點「帶入 Web、API、SQL 比對範例」。按鈕只填入草稿。
2. 把 `https://shop.example.test` 換成 Runner 可連線的測試網站，修改畫面定位器、API 路徑、JSON 欄位和查詢條件。範例假設網頁和 API 在同一網站。
3. 送出後檢查產生的 RF 程式碼。管理員完成下方設定後，選擇該 Runner 試跑。也可以直接使用範例腳本，將 `BASE_URL` 設成測試網站網址，結尾不加斜線。

```robotframework
*** Settings ***
Library    Browser
Resource    ${CURDIR}/../libs/CrossSystem.resource

*** Keywords ***
比對目前訂單
    ${id}=    Get Text    css=#order-id
    ${web}=    Get Text    css=#amount
    ${api}=    Get API Field    ${BASE_URL}/orders/${id}    amount
    ${db}=    Query Test Value    SELECT amount FROM orders WHERE id = ?    ${id}
    Check Cross System Value    ${web}    ${api}    ${db}
```

| Keyword | 行為 |
| --- | --- |
| `Get API Field` | 透過 RequestsLibrary 發出 GET，要求 HTTP 200，讀取 JSON 物件的頂層欄位。逾時設定為 10 秒，不跟隨重新導向。 |
| `Query Test Value` | 透過 DatabaseLibrary 在唯讀 SQLite 連線執行單一 SELECT。以 `?` 依序綁定參數，結果必須剛好一列一欄。 |
| `Check Cross System Value` | 拒絕空白和 null。以畫面為準，先比 API 再比資料庫，第一個不一致即失敗。逐字比對會保留前導零，`125` 與 `125.00` 也會視為不同。 |

若金額有幣別或千分位，請先在 RF 統一格式。若後端非同步入帳，可用 `Wait Until Keyword Succeeds` 重試讀取及比對，建立訂單的動作只做一次。平台的「資料庫連線」可在執行前載入多筆測資。這裡的 SQL 則在腳本執行到該步驟時才查詢，可用剛取得的訂單編號。

## 設定執行環境

第一版每台 Runner 可指定一個測試用 SQLite 檔案。所有在該 Runner 上執行的腳本都可能讀到整份檔案。請使用去識別化測試資料，放在專案和掛載的應用程式資料目錄之外。切勿提供平台資料庫、正式資料或連線密碼。RF 報告與 HTTP 記錄可能包含參數、標頭與回應內容，請勿在 AI 對話或腳本填入機密。

**Docker Compose** 請先完成 [平台設定](../README.md)，再於專案根目錄指定主機上的檔案。請確認路徑指向已存在的單一檔案，且容器使用者 UID 10002 可讀取。

```bash
export RF_TEST_DB_FILE=/srv/autotest-fixtures/orders.sqlite
test -f "$RF_TEST_DB_FILE" && docker compose -f docker-compose.yml -f docker-compose.rf-sqlite.yml up -d --build
```

額外的 Compose 設定只將該檔案唯讀掛載到 Runner 的 `/run/autotest/test.sqlite`。日後重新建立服務時要持續使用這兩份 Compose 檔案。單檔掛載適合一致的資料快照，不會包含 SQLite WAL 等附屬檔案。若用新檔案取代快照，請重建 Runner 以重新掛載。靜態快照只能驗證已包含的資料。

**獨立 Runner 或本機開發** 請在啟動 Runner 的程序環境設定 `AUTOTEST_RF_SQLITE_PATH` 為絕對路徑。本機由後端直接執行 RF 時，請在啟動後端前設定。用作業系統權限限制測試帳號只能讀取檔案，且不能更換檔案。RF 可執行自訂程式碼，單靠 Keyword 無法限制其他程式碼的權限。未使用 SQL 的腳本無須配置檔案。

**匯出測試包** 包內附共用資源與套件清單。執行端需按包內 README 安裝依賴並自行設定測試檔路徑。平台不會自動附上測試資料庫或路徑，請另外檢查腳本中的硬編碼內容。

## 在 Docker Runner 重現 TC-001

[TC-001.robot](../backend/examples/TC-001.robot) 使用 [OrderDemo.py](../backend/examples/OrderDemo.py) 在 Runner 的 `127.0.0.1` 啟動兩個臨時服務，分別提供示範網頁和 API。兩者都回傳訂單 `0007` 的金額 `125`，測試結束時自動關閉。

1. 依前節設定專用的唯讀 SQLite 掛載。可用下列 SQL 在新的空白測試檔建立範例資料。

   ```sql
   CREATE TABLE orders (id TEXT PRIMARY KEY, amount INTEGER NOT NULL);
   INSERT INTO orders VALUES ('0007', 125);
   ```

2. 在 `docker-compose.rf-sqlite.yml` 的 `services.runner.volumes` 保留原有的資料庫掛載，再加入下列項目。確認 Runner 能讀取檔案後，依前節指令重建 Runner。

   ```yaml
   - type: bind
     source: ./backend/examples/OrderDemo.py
     target: /run/autotest/OrderDemo.py
     read_only: true
     bind:
       create_host_path: false
   ```

3. 將 `TC-001.robot` 內容存為網頁案例的 RF 程式碼，加入測試清單並執行。腳本在金額斷言前寫入報告摘要、案例說明與 LOG，三處都能看到 `訂單 0007 · Web=125 · API=125 · SQL=125`。

若要驗證失敗報告，可另建測試檔，將上述 INSERT 的金額改為 `999`，掛載到隔離的 Runner。此時報告與 LOG 應顯示 `Web=125 · API=125 · SQL=999`，失敗的 Keyword 為 `Check Cross System Value`。

## 用隔離資料驗收

在 `backend/` 啟用已安裝測試依賴的虛擬環境。以下 Linux 範例使用已安裝的 Chromium，測試會自行建立暫時的 HTTP 服務和 SQLite 檔案，並執行匯出的測試包。

```bash
rfbrowser init --skip-browsers
RF_E2E_CHROMIUM=/usr/bin/chromium python -m pytest tests/integration/test_cross_system.py -q
```

未設定 `RF_E2E_CHROMIUM` 時，測試仍會執行真實 HTTP 和 SQL 查詢，以固定值代替網頁取值。兩種模式都模擬模型回覆，無須 AI 金鑰。
