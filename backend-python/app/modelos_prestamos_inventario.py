from __future__ import annotations

from datetime import date, datetime
from enum import Enum

from sqlalchemy import Date, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.base_datos import Base


class TipoDestinatarioPrestamo(str, Enum):
    EMPLEADO_TECNICO = "EMPLEADO_TECNICO"
    CLIENTE = "CLIENTE"
    ALIADO_CONSIGNACION = "ALIADO_CONSIGNACION"
    SEDE_INTERNA = "SEDE_INTERNA"


class EstadoPrestamoInventario(str, Enum):
    ACTIVO = "ACTIVO"
    DEVUELTO_PARCIAL = "DEVUELTO_PARCIAL"
    DEVUELTO = "DEVUELTO"
    CONVERTIDO_PRENOTA = "CONVERTIDO_PRENOTA"
    CONVERTIDO_VENTA = "CONVERTIDO_VENTA"
    VENCIDO = "VENCIDO"
    ANULADO = "ANULADO"


class TipoItemPrestamo(str, Enum):
    EQUIPO = "EQUIPO"
    COMPONENTE = "COMPONENTE"


class PrestamoInventario(Base):
    """Préstamo controlado de equipos (por serial) y componentes/accesorios (por SKU y cantidad)."""

    __tablename__ = "prestamos_inventario"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    codigo: Mapped[str] = mapped_column(String(30), unique=True, index=True, nullable=False)
    tipo_destinatario: Mapped[str] = mapped_column(
        String(30), default=TipoDestinatarioPrestamo.CLIENTE.value, nullable=False, index=True
    )
    destinatario_nombre: Mapped[str] = mapped_column(String(180), nullable=False, index=True)
    destinatario_documento: Mapped[str] = mapped_column(String(60), default="", nullable=False)
    destinatario_telefono: Mapped[str] = mapped_column(String(60), default="", nullable=False)
    sede_origen_id: Mapped[int] = mapped_column(ForeignKey("sucursales.id"), index=True, nullable=False)
    responsable_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id"), index=True, nullable=False)
    fecha_prestamo: Mapped[date] = mapped_column(Date, index=True, nullable=False)
    fecha_estimada_devolucion: Mapped[date] = mapped_column(Date, index=True, nullable=False)
    fecha_devolucion_real: Mapped[date | None] = mapped_column(Date, nullable=True)
    estado: Mapped[str] = mapped_column(
        String(30), default=EstadoPrestamoInventario.ACTIVO.value, nullable=False, index=True
    )
    mensaje: Mapped[str] = mapped_column(Text, default="", nullable=False)
    nota: Mapped[str] = mapped_column(Text, default="", nullable=False)
    prenota_id: Mapped[int | None] = mapped_column(ForeignKey("cotizaciones.id"), nullable=True, index=True)
    nota_venta_id: Mapped[int | None] = mapped_column(ForeignKey("ventas.id"), nullable=True, index=True)
    creado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    actualizado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    sede_origen = relationship("Sucursal")
    responsable = relationship("Usuario", foreign_keys=[responsable_id])
    prenota = relationship("Cotizacion")
    nota_venta = relationship("Venta")
    items = relationship(
        "PrestamoItem",
        back_populates="prestamo",
        cascade="all, delete-orphan",
        order_by="PrestamoItem.id.asc()",
    )


class PrestamoItem(Base):
    """Ítem individual de un préstamo (equipo serializado o componente/accesorio por cantidad)."""

    __tablename__ = "prestamo_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    prestamo_id: Mapped[int] = mapped_column(
        ForeignKey("prestamos_inventario.id"), index=True, nullable=False
    )
    tipo_item: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    equipo_id: Mapped[int | None] = mapped_column(ForeignKey("equipos.id"), index=True, nullable=True)
    serial: Mapped[str] = mapped_column(String(120), default="", nullable=False, index=True)
    componente_id: Mapped[int | None] = mapped_column(
        ForeignKey("catalogo_articulos.id"), index=True, nullable=True
    )
    sku: Mapped[str] = mapped_column(String(80), default="", nullable=False, index=True)
    descripcion: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    cantidad_prestada: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    cantidad_devuelta: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cantidad_convertida: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    estado_previo_equipo: Mapped[str] = mapped_column(String(30), default="LISTO", nullable=False)
    estado_entrega: Mapped[str] = mapped_column(String(40), default="OPERATIVO", nullable=False)
    estado_devolucion: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    nota_devolucion: Mapped[str] = mapped_column(Text, default="", nullable=False)

    prestamo = relationship("PrestamoInventario", back_populates="items")
    equipo = relationship("Equipo")
    componente = relationship("CatalogoArticulo")
