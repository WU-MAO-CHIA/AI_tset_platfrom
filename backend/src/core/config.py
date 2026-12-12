from functools import lru_cache
from typing import Literal
from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_JWT_SECRET = "dev-secret-key-change-in-production"
# 公開出現在程式碼或文件中的範例值：任何人都知道，prod 一律拒絕
KNOWN_PLACEHOLDER_SECRETS = frozenset({
    DEFAULT_JWT_SECRET,
    "change-me-to-a-strong-random-secret-key",  # backend/.env.example
})
DEFAULT_ADMIN_PASSWORD = "admin"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", hide_input_in_errors=True,
    )

    app_env: str = "dev"  # dev | prod (prod 啟用嚴格啟動檢查)

    database_url: str = Field(default="sqlite+aiosqlite:///./data/autotest.db", repr=False)
    test_db_allowed_targets: str = ""
    test_db_ca_file: str = ""
    media_root: str = "./data/media"
    robot_scripts_dir: str = "./robot_scripts"
    execution_reports_dir: str = "./data/execution_reports"
    # 未設定時保留清單報告。此設定只清理檔案和媒體索引，供趨勢報表使用的明細仍保留。
    checklist_report_retention_days: int | None = Field(default=None, ge=1)
    parallel_max_workers: int = 5
    # 每個 Linux Runner 同時可執行的筆數。Windows Runner 固定一次一筆。
    execution_max_concurrent: int = 1
    # 排程（spec 004）：排程時間以此時區解讀；SCHEDULE_ENABLED=false 可整個關閉排程器
    schedule_timezone: str = "Asia/Taipei"
    schedule_enabled: bool = True
    # 執行環境（spec 005）：背景每 60 秒檢查各 runner 是否連線
    runner_health_check_enabled: bool = True
    test_global_profile: str = ""
    # 私有化首跑驗收：固定受測端點，管理介面只能執行預設的診斷腳本。
    deployment_smoke_url: str = ""
    notification_webhook_url: SecretStr = SecretStr("")
    notification_webhook_secret: SecretStr = SecretStr("")
    notification_channel: Literal["webhook", "slack", "teams", "line", "email"] = "webhook"
    notification_execution_statuses: str = "failed,error,interrupted"
    notification_public_base_url: str = ""
    notification_execution_template: str = Field(default="", max_length=1500)
    notification_runner_template: str = Field(default="", max_length=1500)
    notification_line_token: SecretStr = SecretStr("")
    notification_line_to: str = ""
    notification_smtp_host: str = ""
    notification_smtp_port: int = Field(default=0, ge=0, le=65535)
    notification_smtp_security: Literal["starttls", "ssl"] = "starttls"
    notification_smtp_username: str = ""
    notification_smtp_password: SecretStr = SecretStr("")
    notification_email_from: str = ""
    notification_email_to: str = ""

    anthropic_api_key: str = Field(default="", repr=False)
    openai_api_key: str = Field(default="", repr=False)
    default_llm_model: str = "claude-sonnet-4-6"
    # 本地 Ollama 原生 API base URL（空字串＝未啟用本地模型）
    ollama_base_url: str = ""
    # robot 子程序呼叫後端內部 API（驗證碼解碼）用的位址；Docker 內與本機開發都是同一行程的 8000 port
    internal_api_url: str = "http://127.0.0.1:8000"
    # 設定後 robot / pabot 以這個系統使用者執行（需 sudoers 允許），讀不到後端的環境變數與資料庫
    robot_run_as_user: str = ""
    # local：後端自己跑 robot（本機開發）；remote：交給獨立的 runner 容器（docker compose）
    execution_runner: str = "local"
    runner_url: str = "http://runner:9000"
    runner_token: str = Field(default="", repr=False)

    jwt_secret_key: str = Field(default=DEFAULT_JWT_SECRET, repr=False)
    # 閒置逾時（分鐘）：每次通過驗證的請求都會換發新 token，閒置超過此時間才需重新登入
    jwt_expire_minutes: int = 10
    admin_username: str = "admin"
    admin_password: str = Field(default=DEFAULT_ADMIN_PASSWORD, repr=False)

    @field_validator("jwt_secret_key")
    @classmethod
    def _validate_secret(cls, v: str) -> str:
        if len(v) < 32:
            raise ValueError("JWT_SECRET_KEY must be at least 32 characters")
        return v

    @field_validator("schedule_timezone")
    @classmethod
    def _validate_timezone(cls, v: str) -> str:
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError(f"SCHEDULE_TIMEZONE is not a valid IANA time zone: {v}")
        return v

    @field_validator("execution_runner")
    @classmethod
    def _validate_runner(cls, v: str) -> str:
        if v not in ("local", "remote"):
            raise ValueError("EXECUTION_RUNNER must be local or remote")
        return v

    @field_validator("deployment_smoke_url")
    @classmethod
    def _validate_smoke_url(cls, value: str) -> str:
        from urllib.parse import urlsplit

        value = value.strip()
        if value:
            url = urlsplit(value)
            if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password:
                raise ValueError("DEPLOYMENT_SMOKE_URL must be an HTTP(S) URL without credentials")
            _ = url.port
        return value

    @field_validator("notification_webhook_url", "notification_public_base_url")
    @classmethod
    def _validate_notification_url(cls, value: str | SecretStr) -> str | SecretStr:
        from urllib.parse import urlsplit

        target = value.get_secret_value() if isinstance(value, SecretStr) else value
        if target:
            url = urlsplit(target)
            if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password:
                raise ValueError("Notification URL must be an HTTP(S) URL without user information")
        return value

    @field_validator("notification_execution_statuses")
    @classmethod
    def _validate_notification_statuses(cls, value: str) -> str:
        if {part.strip() for part in value.split(",") if part.strip()} - {
            "completed", "failed", "error", "interrupted", "cancelled",
        }:
            raise ValueError("Notification statuses must be terminal execution statuses")
        return value

    @field_validator("notification_email_from", "notification_email_to")
    @classmethod
    def _validate_smtp_address(cls, value: str) -> str:
        from email.headerregistry import Address

        value = value.strip()
        if value:
            try:
                parsed = Address(addr_spec=value)
                if not parsed.domain:
                    raise ValueError
            except (ValueError, IndexError) as exc:
                raise ValueError("SMTP address must be an email address") from exc
        return value

    @field_validator("app_env")
    @classmethod
    def _validate_env(cls, v: str) -> str:
        if v not in ("dev", "prod", "test"):
            raise ValueError("APP_ENV must be one of dev/prod/test")
        return v

    def is_default_secret(self) -> bool:
        return self.jwt_secret_key in KNOWN_PLACEHOLDER_SECRETS

    def is_default_admin_password(self) -> bool:
        return self.admin_password == DEFAULT_ADMIN_PASSWORD


@lru_cache
def get_settings() -> Settings:
    return Settings()
