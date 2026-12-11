from sqlalchemy import String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TimestampMixin, generate_uuid


class EnvironmentProfile(Base, TimestampMixin):
    __tablename__ = "environment_profiles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    encrypted_variables: Mapped[str] = mapped_column(Text, nullable=False)


class SharedResource(Base, TimestampMixin):
    __tablename__ = "shared_resources"

    name: Mapped[str] = mapped_column(String(100), primary_key=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    saved_by: Mapped[str] = mapped_column(String(100), nullable=False)
