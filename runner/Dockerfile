# syntax=docker/dockerfile:1@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183
# AutoTest runner：在獨立容器執行 Robot Framework 測試，容器裡沒有後端的金鑰與資料庫。
FROM node:22-bookworm-slim@sha256:c88745c2d38bc82ba20d2bdfdb18423b1d2b8968dbcfc6dbae140044ed14b31e AS node

FROM python:3.13-slim-bookworm@sha256:e7eb637a371cde6969075753238611dfda78dc9eeea4b5790708ebf4f1addee7

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

# Browser library 以 Node 版 Playwright 驅動瀏覽器
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
 && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx

WORKDIR /opt/runner
COPY requirements.txt requirements-build.txt ./
# rfbrowser init 需要 Chromium 的系統相依套件：借用 Python Playwright 的 install-deps 安裝後移除
RUN python -m pip install --require-hashes --only-binary=:all: -r requirements.txt -r requirements-build.txt \
 && python -m playwright install-deps chromium \
 && rfbrowser init chromium \
 && pip uninstall -y playwright \
 && python -m pip check \
 && rm -rf /root/.npm /root/.cache /var/lib/apt/lists/*

COPY agent.py .

# agent 以 root 執行（才能降權、結束整組行程），測試腳本以 runner 使用者執行：
# 讀不到 agent 的環境變數（RUNNER_TOKEN），也沒有後端的任何金鑰或資料。
RUN useradd --create-home --uid 10002 runner
ENV RUNNER_RUN_AS=runner

EXPOSE 9000
HEALTHCHECK --interval=10s --timeout=5s --retries=6 --start-period=10s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:9000/health', timeout=3)"
CMD ["python", "agent.py"]
