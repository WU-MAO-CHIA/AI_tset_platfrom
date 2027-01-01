# Docker Compose 備份與還原

## 備份

資料庫在 `autotest_postgres-data`，附件和報告在 `autotest_backend-data`，腳本在 `autotest_robot-scripts`。以下腳本使用 `pg_dump` 備份資料庫，並另外打包附件、報告和腳本。

將以下腳本存成 `~/backup.sh`，並依實際位置調整專案路徑。腳本會保留最近 14 天的備份，建議另存一份到其他主機。

```bash
#!/bin/sh
set -e
umask 077
cd ~/AI_tset_platfrom
STAMP=$(date +%Y%m%d-%H%M)
mkdir -p ~/backups
dump=$(mktemp "$HOME/backups/.autotest-$STAMP.XXXXXX")
trap 'rm -f "$dump"' EXIT
docker compose exec -T postgres sh -c 'pg_dump -Fc -U "$POSTGRES_USER" -d "$POSTGRES_DB"' > "$dump"
mv "$dump" "$HOME/backups/autotest-$STAMP.dump"
docker run --rm -v autotest_backend-data:/data:ro -v autotest_robot-scripts:/scripts:ro alpine \
  tar czf - --exclude=autotest.db --exclude=autotest.db-wal --exclude=autotest.db-shm /data /scripts \
  > "$HOME/backups/autotest-$STAMP.tar.gz"
find ~/backups \( -name 'autotest-*.tar.gz' -o -name 'autotest-*.dump' \) -mtime +14 -delete
```

```bash
chmod +x ~/backup.sh
crontab -e   # 加入：0 3 * * * "$HOME/backup.sh"
```

## 還原

已登記額外 Runner 時，先從獨立的機密管理服務取回備份當時的 `RUNNER_ENCRYPTION_KEY`。若當時未設定，請依下方的輪替方式處理。請勿將金鑰和資料庫備份放在一起。

還原時先啟動 PostgreSQL，將 `.dump` 還原到空的資料庫，再將壓縮檔中的附件、報告與腳本放回各自的 volume，最後啟動後端。

```bash
docker compose up -d --wait postgres
docker compose exec -T postgres sh -c 'pg_restore --exit-on-error -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < ~/backups/autotest-YYYYMMDD-HHMM.dump
```

## 從 SQLite 版本升級

更新前確認專案根目錄的 `.env` 已設定 `RUNNER_TOKEN` 和 `POSTGRES_PASSWORD`。先備份舊版 SQLite 資料庫，既有紀錄需要另外匯入 PostgreSQL。上面的 `pg_dump` 指令只會備份 PostgreSQL。

## Runner 金鑰與 JWT 輪替

- 新安裝請分別執行兩次 `openssl rand -hex 32`，將不同的結果存為 `JWT_SECRET_KEY` 與 `RUNNER_ENCRYPTION_KEY`。額外登記的 Runner 使用後者加密。內建容器的 `RUNNER_TOKEN` 維持原設定。
- 舊安裝未設定獨立金鑰時，既有權杖仍依賴原本的 JWT 金鑰。若原金鑰保密且符合強度要求，可在同一次更新將原值移至 `RUNNER_ENCRYPTION_KEY`，並將 `JWT_SECRET_KEY` 改為新產生的隨機值。請先備份，更新後重建後端容器，重新登入並確認各 Runner 連線狀態。
- 原金鑰有外洩疑慮、曾使用範例值或要更換 Runner 加密金鑰時，應產生全新金鑰，輪替各 Runner 的權杖並在管理介面重新輸入。設定獨立金鑰後不會再以 JWT 金鑰嘗試解密。
- 只變更 JWT 金鑰會使登入階段失效。已使用獨立金鑰的 Runner 不受影響。
