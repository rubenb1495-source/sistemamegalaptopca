from __future__ import annotations

from datetime import datetime
from enum import Enum

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.base_datos import Base


class ModuloAlertaOperativa(str, Enum):
    PRESTAMO = "PRESTAMO"
    GARANTIA = "GARANTIA"
    SERVICIO_TECNICO = "SERVICIO_TECNICO"
    TRASLADO_COMPONENTE = "TRASLADO_COMPONENTE"


class SeveridadAlertaOperativa(str, Enum):
    AMARILLO = "AMARILLO"
    ROJO = "ROJO"


class EstadoAlertaOperativa(str, Enum):
    ACTIVA = "ACTIVA"
    POSPUESTA = "POSPUESTA"
    RESUELTA = "RESUELTA"


class AlertaOperativa(Base):
    """Centro unificado de alarmas y recordatorios operativos con semáforo AMARILLO / ROJO."""

    __tablename__ = "alertas_operativas"
    __table_args__ = (
        Index("ix_alertas_op_dedup", "modulo", "referencia_id", "estado"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    modulo: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    referencia_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    referencia_codigo: Mapped[str] = mapped_column(String(100), default="", nullable=False, index=True)
    severidad: Mapped[str] = mapped_column(
        String(15), default=SeveridadAlertaOperativa.AMARILLO.value, nullable=False, index=True
    )
    titulo: Mapped[str] = mapped_column(String(220), nullable=False)
    descripcion: Mapped[str] = mapped_column(Text, default="", nullable=False)
    sede_id: Mapped[int | None] = mapped_column(ForeignKey("sucursales.id"), nullable=True, index=True)
    rol_destino: Mapped[str] = mapped_column(String(40), default="ALL", nullable=False, index=True)
    estado: Mapped[str] = mapped_column(
        String(20), default=EstadoAlertaOperativa.ACTIVA.value, nullable=False, index=True
    )
    pospuesta_hasta: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resuelta_por_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"), nullable=True)
    resuelta_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    creada_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    actualizada_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    sede = relationship("Sucursal")
    resuelta_por = relationship("Usuario", foreign_keys=[resuelta_por_id])
