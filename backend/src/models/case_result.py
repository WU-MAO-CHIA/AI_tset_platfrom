import uuid
from typing import Optional

from sqlalchemy import ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, TimestampMixin


class CaseResult(Base, TimestampMixin):
    __tablename__ = "case_results"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    execution_id: Mapped[str] = mapped_column(String(36), ForeignKey("execution_records.id"), nullable=False, index=True)
    test_case_id: Mapped[str] = mapped_column(String(36), ForeignKey("test_cases.id"), nullable=False, index=True)
    case_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    automation_code_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("automation_codes.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    elapsed_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    failure_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    data_iterations: Mapped[Optional[list[dict]]] = mapped_column(JSON(none_as_null=True), nullable=True)
    script_sha256: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    # 執行當下實際使用的環境；保存名稱，環境之後被刪除仍能顯示
    runner_environment_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    runner_environment_name: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)

    test_case: Mapped[Optional["TestCase"]] = relationship("TestCase", foreign_keys="[CaseResult.test_case_id]", lazy="select")
    media: Mapped[list["ExecutionMedia"]] = relationship(
        "ExecutionMedia", back_populates="case_result", cascade="all, delete-orphan", order_by="ExecutionMedia.step_index"
    )
