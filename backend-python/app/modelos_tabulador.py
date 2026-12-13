from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import Boolean, DateTime, Integer, Numeric, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.base_datos import Base


class TabuladorPrecioCpu(Base):
    """Tabulador maestro 2026 de precios base por CPU (configuración base: 8GB RAM · 128GB SSD · 14\")."""

    __tablename__ = "tabulador_precios_cpu"
    __table_args__ = (
        UniqueConstraint(
            "marca_cpu",
            "familia",
            "generacion_serie",
            "pantalla_base",
            name="uq_tabulador_cpu_clave",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    marca_cpu: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    familia: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    generacion_serie: Mapped[str] = mapped_column(String(40), nullable=False)
    pantalla_base: Mapped[str] = mapped_column(String(12), default='14"', nullable=False)
    equivalente_intel: Mapped[str | None] = mapped_column(String(80), nullable=True)
    ejemplos: Mapped[str | None] = mapped_column(String(180), nullable=True)
    precio_base_usd: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    activo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class TabuladorPrecioAdicional(Base):
    """Reglas editables por DIRECCION para adicionales de SSD, RAM, pantalla, serie H, táctil, GPU y umbral margen."""

    __tablename__ = "tabulador_precios_adicionales"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    ssd_128: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0.00"), nullable=False)
    ssd_256: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("30.00"), nullable=False)
    ssd_480_512: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("55.00"), nullable=False)
    ssd_1tb: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("120.00"), nullable=False)
    ram_bloque_8gb_ddr3: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("25.00"), nullable=False)
    ram_bloque_8gb_ddr4: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("35.00"), nullable=False)
    pantalla_12_5: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0.00"), nullable=False)
    pantalla_13: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0.00"), nullable=False)
    pantalla_14: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0.00"), nullable=False)
    pantalla_15_6: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("15.00"), nullable=False)
    pantalla_17_3: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("25.00"), nullable=False)
    pantalla_tactil: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("10.00"), nullable=False)
    grafica_dedicada: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("20.00"), nullable=False)
    procesador_serie_h: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("10.00"), nullable=False)
    umbral_alerta_margen_pct: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=Decimal("15.00"), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
