"""Lab tables: experiments and founder notes recorded from the dashboard."""

import uuid
from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from out_engine.db import Base

NOTE_KINDS = ("observation", "challenge", "idea", "decision")
NOTE_STATUSES = ("open", "resolved")
EXPERIMENT_KINDS = ("single", "batch", "calibration")


class LabExperiment(Base):
    __tablename__ = "lab_experiments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    title: Mapped[str] = mapped_column(String(300))
    kind: Mapped[str] = mapped_column(String(20))
    author: Mapped[str | None] = mapped_column(String(100))
    engine_version: Mapped[str] = mapped_column(String(40))
    bundle_version: Mapped[str] = mapped_column(String(80))
    request: Mapped[dict] = mapped_column(JSON)
    params: Mapped[dict] = mapped_column(JSON)
    summary: Mapped[dict] = mapped_column(JSON)
    tags: Mapped[list] = mapped_column(JSON, default=list)


class LabNote(Base):
    __tablename__ = "lab_notes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    author: Mapped[str | None] = mapped_column(String(100))
    kind: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="open")
    tags: Mapped[list] = mapped_column(JSON, default=list)
    experiment_id: Mapped[str | None] = mapped_column(ForeignKey("lab_experiments.id", ondelete="SET NULL"))
