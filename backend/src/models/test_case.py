import uuid
from typing import Optional

from sqlalchemy import Boolean, Integer, String, Text, JSON
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, TimestampMixin


class CaseNumberSequence(Base):
    __tablename__ = "case_number_sequences"

    prefix: Mapped[str] = mapped_column(String(100), primary_key=True)
    last_number: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")


class TestCase(Base, TimestampMixin):
    __tablename__ = "test_cases"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    case_number: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    precondition_steps: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    main_steps: Mapped[str] = mapped_column(Text, nullable=False)
    system_category: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, index=True)
    tags: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, default=list)
    db_test_data: Mapped[Optional[dict]] = mapped_column(JSON(none_as_null=True), nullable=True)
    # 預設執行環境（spec 005）；null 表示原本的環境被刪除、需要重新選擇
    runner_environment_id: Mapped[Optional[str]] = mapped_column(
        String(36), nullable=True, default="builtin-linux", server_default="builtin-linux"
    )
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_by: Mapped[str] = mapped_column(String(100), nullable=False)
    modified_by: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    deleted_by: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)

    test_data: Mapped[list["TestData"]] = relationship("TestData", back_populates="test_case", cascade="all, delete-orphan")
    attachments: Mapped[list["MediaAttachment"]] = relationship("MediaAttachment", back_populates="test_case", cascade="all, delete-orphan")
    chat_messages: Mapped[list["CaseChatMessage"]] = relationship("CaseChatMessage", back_populates="test_case", cascade="all, delete-orphan", order_by="CaseChatMessage.created_at")  # type: ignore[name-defined]
    robot_script: Mapped[Optional["RobotScript"]] = relationship("RobotScript", back_populates="test_case", uselist=False, cascade="all, delete-orphan")  # type: ignore[name-defined]
