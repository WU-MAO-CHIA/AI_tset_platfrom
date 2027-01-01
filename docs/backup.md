# Docker Compose 備份與還原

在專案根目錄使用 Python 3.11 以上版本與 Docker Compose v2。執行前先用 `docker compose ps` 確認專案名稱和服務，沿用部署時的 `COMPOSE_PROJECT_NAME`、`COMPOSE_FILE` 和環境設定。請將備份放在儲存庫與應用程式資料卷以外的私人目錄。

## 備份與驗證

```bash
snapshot=$(python3 scripts/backup.py backup "$HOME/backups") || exit 1
python3 scripts/backup.py verify "$snapshot"
```

每次備份建立一個 UTC 時間命名的私人目錄，內含 PostgreSQL 自訂格式傾印、附件與報告所在的 data 目錄、robot_scripts 及 SHA-256 校驗值。舊版 SQLite 檔案不在備份範圍內。備份程式先檢查校驗值、資料庫目錄清單與壓縮檔路徑，再一次將整個目錄改名。驗證通過後，仍應定期在隔離環境實際還原。

資料庫和檔案分開讀取，兩者沒有共同的快照時間。需要一致性時，請在維護時段暫停排程和外部寫入，等待執行中的測試結束，並維持 backend 與 postgres 運作。備份可能含測試帳密和報告，請加密後異地保存。校驗值可偵測意外損毀，還原來源必須可信。

在 Linux 使用 `crontab -e` 安排每日凌晨 3 點備份。下例適用於使用預設專案名稱與 .env 的部署。請依實際安裝路徑調整，並在備份儲存端設定保留 14 天及失敗通知。

```cron
0 3 * * * cd "$HOME/AI_tset_platfrom" && flock -n "$HOME/.autotest-backup.lock" python3 scripts/backup.py backup "$HOME/backups"
```

## 還原到新專案

準備與備份版本相同的映像及獨立設定，從機密管理服務取回原本的 Runner 加密金鑰。請使用全新的專案名稱與未使用的前端連接埠。確認目標沒有共用既有的外部 volume、掛載路徑或資料庫。演練時先在目標 backend 的環境中關閉排程與外部通知，避免觸發真實工作。

```bash
set -eu
export COMPOSE_PROJECT_NAME=autotest-recovery
export FRONTEND_PORT=127.0.0.1:8181
docker compose build
docker compose up -d --wait postgres
python3 scripts/backup.py restore "$snapshot"
docker compose up -d --wait --no-build
```

還原時只允許 PostgreSQL 運作。程式拒絕覆寫 public schema 中的既有資料表，以及附件和腳本卷中的既有檔案。檔案由後端應用程式使用者解壓，資料庫以單一交易還原。若中途失敗，檔案可能已寫入，請保留原始備份並改用新的空白目標重試。完成後請登入，確認案例、清單、附件、報告與 Runner 狀態。

## CI 演練

`python3 scripts/check_stack.py` 會建置三個應用映像，使用隨機名稱、臨時憑證與獨立資料卷啟動四個服務。它透過 nginx 登入並建立案例和清單，直接查詢 PostgreSQL 後備份，再重建空白資料卷並驗證還原結果。結束時清除這次演練的容器、資料卷和專案映像。

## 從 SQLite 版本升級

更新前確認專案根目錄的 `.env` 已設定 `RUNNER_TOKEN` 和 `POSTGRES_PASSWORD`。先備份舊版 SQLite 資料庫，既有紀錄需要另外匯入 PostgreSQL。上面的 `pg_dump` 指令只會備份 PostgreSQL。

## Runner 金鑰與 JWT 輪替

- 新安裝請分別執行兩次 `openssl rand -hex 32`，將不同的結果存為 `JWT_SECRET_KEY` 與 `RUNNER_ENCRYPTION_KEY`。額外登記的 Runner 使用後者加密。內建容器的 `RUNNER_TOKEN` 維持原設定。
- 舊安裝未設定獨立金鑰時，既有權杖仍依賴原本的 JWT 金鑰。若原金鑰保密且符合強度要求，可在同一次更新將原值移至 `RUNNER_ENCRYPTION_KEY`，並將 `JWT_SECRET_KEY` 改為新產生的隨機值。請先備份，更新後重建後端容器，重新登入並確認各 Runner 連線狀態。
- 原金鑰有外洩疑慮、曾使用範例值或要更換 Runner 加密金鑰時，應產生全新金鑰，輪替各 Runner 的權杖並在管理介面重新輸入。設定獨立金鑰後不會再以 JWT 金鑰嘗試解密。
- 只變更 JWT 金鑰會使登入階段失效。已使用獨立金鑰的 Runner 不受影響。
