# syntax=docker/dockerfile:1@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183
# AutoTest 後端：FastAPI + Robot Framework（Browser library）+ Playwright
FROM node:22-bookworm-slim@sha256:c88745c2d38bc82ba20d2bdfdb18423b1d2b8968dbcfc6dbae140044ed14b31e AS node

FROM python:3.13-slim-bookworm@sha256:e7eb637a371cde6969075753238611dfda78dc9eeea4b5790708ebf4f1addee7

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

# Browser library 以 Node 版 Playwright 驅動瀏覽器：執行期需要 node，建置期另需 npm
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
 && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx

WORKDIR /app

COPY requirements.txt .
# 兩套 Playwright 各自需要對應版本的 chromium：
#   - Python Playwright（頁面探索）：playwright install，--with-deps 一併安裝系統相依套件
#   - Node Playwright（Browser library 執行 RF 腳本）：rfbrowser init
RUN python -m pip install --require-hashes --only-binary=:all: -r requirements.txt \
 && python -m pip check \
 && python -m playwright install --with-deps chromium \
 && rfbrowser init chromium \
 && rm -rf /root/.npm /root/.cache /var/lib/apt/lists/*

# 讓非 root 的 app 使用者能讀取來自私有工作區的程式與啟動腳本。
COPY --chmod=u=rwX,go=rX . .

# 測試腳本能執行任意程式，所以 robot / pabot 以另一個使用者 runner 執行（ROBOT_RUN_AS_USER）：
# 它讀不到後端 app 行程的環境變數（JWT / LLM 金鑰）與只給 app 的 data/（資料庫、附件、報告），
# 也改不到 robot_scripts/。app 只能「以 runner 身分」執行指令，不能反過來提權。
RUN apt-get update && apt-get install -y --no-install-recommends sudo \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --create-home --uid 10001 app \
 && useradd --create-home --uid 10002 runner \
 && echo 'app ALL=(runner) NOPASSWD:SETENV: ALL' > /etc/sudoers.d/robot-runner \
 && chmod 0440 /etc/sudoers.d/robot-runner \
 && mkdir -p data/media data/execution_reports robot_scripts \
 && chown -R app:app data robot_scripts \
 && chmod 0700 data
ENV ROBOT_RUN_AS_USER=runner
USER app

EXPOSE 8000

# 啟動前對應用程式使用的資料庫套用 migration，並建立初始 admin（已存在則略過）。
# 只能跑單一 worker：執行佇列與頁面探索 session 存在 process 記憶體中。
# 只經由 frontend 的 nginx 存取，故信任其 X-Forwarded-For（登入限流才能依實際 client IP 計算）。
CMD ["sh", "scripts/start_container.sh"]
