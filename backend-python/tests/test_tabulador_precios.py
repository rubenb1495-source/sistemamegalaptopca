from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.main  # noqa: F401
from app.base_datos import Base
from app.modelos import RolUsuario, Sucursal, TasaDiaria, Usuario
from app.modelos_admin import AuditLog
from app.modelos_logistica import Compra, Equipo, EstadoCompra, EstadoEquipo, OrigenCompra
from app.rutas.escaner_etiquetas import FichaTecnicaEquipoEntrada, actualizar_ficha_tecnica_equipo
from app.rutas.logistica import serializar_equipo
from app.rutas.operaciones import _construir_lista_precios
from app.rutas.tabulador_precios import (
    AjustePorcentualEntrada,
    PrecioManualEntrada,
    aplicar_ajuste_porcentual_tabulador,
    editar_precio_manual_equipo,
    restaurar_precio_tabulador_equipo,
)
from app.servicios.tabulador_precios import (
    asegurar_semilla_tabulador,
    calcular_precio_tabulador,
)


@pytest.fixture()
def entorno_tab():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine)
    bd = SessionLocal()
    try:
        asegurar_semilla_tabulador(bd)
        suc = Sucursal(nombre="MegaLaptop Free Market")
        bd.add(suc)
        bd.flush()

        bd.add(
            TasaDiaria(
                fecha=date(2026, 12, 13),
                tasa_bcv=Decimal("940.00"),
                tasa_usdt=Decimal("1090.00"),
                recargo_porcentaje=Decimal("30.00"),
            )
        )

        director = Usuario(
            nombre="Director Tabulador",
            correo="dir@megalaptop.com",
            clave_hash="x",
            rol=RolUsuario.DIRECCION.value,
            activo=True,
        )
        asesora = Usuario(
            nombre="Asesora Ventas",
            correo="ase@megalaptop.com",
            clave_hash="x",
            rol=RolUsuario.ASESORA.value,
            sucursal_id=suc.id,
            telefono="0414-5522210",
            activo=True,
        )
        bd.add_all([director, asesora])
        bd.flush()

        c1 = Compra(
            numero_compra="CMP-TAB-001",
            origen=OrigenCompra.IMPORTACION.value,
            fecha=date(2026, 12, 13),
            estado=EstadoCompra.RECIBIDA.value,
            creado_por_id=director.id,
        )
        c2 = Compra(
            numero_compra="CMP-TAB-002",
            origen=OrigenCompra.IMPORTACION.value,
            fecha=date(2026, 12, 13),
            estado=EstadoCompra.RECIBIDA.value,
            creado_por_id=director.id,
        )
        bd.add_all([c1, c2])
        bd.flush()

        eq_t495_a = Equipo(
            serial="T495-SN-001",
            compra_id=c1.id,
            modelo="Lenovo T495",
            configuracion="Ryzen 5 PRO 3500U / 16GB / 256GB",
            ubicacion_id=suc.id,
            estado=EstadoEquipo.LISTO.value,
            costo_compra_usd=Decimal("310.00"),
            primer_costo_usd=Decimal("310.00"),
            costo_final_usd=Decimal("310.00"),
        )
        eq_t495_b = Equipo(
            serial="T495-SN-002",
            compra_id=c1.id,
            modelo="Lenovo T495",
            configuracion="Ryzen 5 PRO 3500U / 16GB / 256GB",
            ubicacion_id=suc.id,
            estado=EstadoEquipo.LISTO.value,
            costo_compra_usd=Decimal("200.00"),
        )
        eq_t495_otra_compra = Equipo(
            serial="T495-SN-999",
            compra_id=c2.id,
            modelo="Lenovo T495",
            configuracion="Ryzen 5 PRO 3500U / 16GB / 256GB",
            ubicacion_id=suc.id,
            estado=EstadoEquipo.LISTO.value,
            costo_compra_usd=Decimal("200.00"),
            precio_promo_usd=Decimal("325.00"),
        )
        bd.add_all([eq_t495_a, eq_t495_b, eq_t495_otra_compra])
        bd.commit()

        yield {
            "bd": bd,
            "suc": suc,
            "director": director,
            "asesora": asesora,
            "eq_t495_a": eq_t495_a,
            "eq_t495_b": eq_t495_b,
            "eq_t495_otra_compra": eq_t495_otra_compra,
        }
    finally:
        bd.close()


def test_casos_exactos_tabulador_2026(entorno_tab):
    bd = entorno_tab["bd"]

    # 1. Lenovo T495 (Ryzen 5 3000, 16GB DDR4, 256GB SSD, 14") = $260 + $35 + $30 = $325
    r1 = calcular_precio_tabulador(
        bd,
        marca_cpu="AMD",
        familia_cpu="RYZEN_5",
        generacion_cpu="3000",
        ram_gb=16,
        tipo_ram="DDR4",
        ssd_gb=256,
        pantalla_pulgadas='14"',
    )
    assert r1["encontrado"] is True
    assert r1["precio_tabulador_usd"] == 325.0

    # 2. Ryzen 5 5600H (H, 16GB DDR4, 512GB SSD, 15.6", GPU Dedicada) = $320 + $35 + $55 + $15 + $10 + $20 = $455
    r2 = calcular_precio_tabulador(
        bd,
        marca_cpu="AMD",
        familia_cpu="RYZEN_5",
        generacion_cpu="5000",
        ram_gb=16,
        tipo_ram="DDR4",
        ssd_gb=512,
        pantalla_pulgadas='15.6"',
        procesador_texto="AMD Ryzen 5 5600H",
        tiene_grafica_dedicada=True,
    )
    assert r2["es_serie_h"] is True
    assert r2["precio_tabulador_usd"] == 455.0

    # 3. Ryzen 7 5700U (32GB DDR4, 1TB SSD, 15.6") = $350 + $105 + $120 + $15 = $590
    r3 = calcular_precio_tabulador(
        bd,
        marca_cpu="AMD",
        familia_cpu="RYZEN_7",
        generacion_cpu="5000",
        ram_gb=32,
        tipo_ram="DDR4",
        ssd_gb=1000,
        pantalla_pulgadas='15.6"',
        procesador_texto="AMD Ryzen 7 5700U",
    )
    assert r3["es_serie_h"] is False
    assert r3["precio_tabulador_usd"] == 590.0

    # 4. Ryzen 7 5800H (H, 24GB DDR4, 1TB SSD, 15.6", GPU Dedicada) = $350 + $70 + $120 + $15 + $10 + $20 = $585
    r4 = calcular_precio_tabulador(
        bd,
        marca_cpu="AMD",
        familia_cpu="RYZEN_7",
        generacion_cpu="5000",
        ram_gb=24,
        tipo_ram="DDR4",
        ssd_gb=1000,
        pantalla_pulgadas='15.6"',
        procesador_texto="AMD Ryzen 7 5800H",
        tiene_grafica_dedicada=True,
    )
    assert r4["es_serie_h"] is True
    assert r4["precio_tabulador_usd"] == 585.0

    # 5. Pantalla 12.5" = $0 y Celeron 15.6" sin doble cobro (+$0 adicional pantalla)
    r5 = calcular_precio_tabulador(
        bd,
        marca_cpu="INTEL",
        familia_cpu="CORE_I5",
        generacion_cpu="8va",
        ram_gb=8,
        ssd_gb=128,
        pantalla_pulgadas='12.5"',
    )
    assert r5["desglose"]["adicional_pantalla"] == 0.0
    assert r5["precio_tabulador_usd"] == 220.0

    r6 = calcular_precio_tabulador(
        bd,
        marca_cpu="INTEL",
        familia_cpu="CELERON_PENTIUM",
        generacion_cpu='15.6"',
        ram_gb=8,
        ssd_gb=128,
        pantalla_pulgadas='15.6"',
    )
    assert r6["desglose"]["adicional_pantalla"] == 0.0
    assert r6["precio_tabulador_usd"] == 160.0


def test_ficha_tecnica_lote_aislado_alerta_pasiva_y_lista_precios(entorno_tab):
    bd = entorno_tab["bd"]
    director = entorno_tab["director"]
    asesora = entorno_tab["asesora"]
    eq_a = entorno_tab["eq_t495_a"]
    eq_b = entorno_tab["eq_t495_b"]
    eq_otro = entorno_tab["eq_t495_otra_compra"]

    # 1. Guardar ficha técnica -> calcula $325 automáticamente, conserva modelo "Lenovo T495" y activa alerta margen bajo ($310 vs $325 = 4.62% < 15%)
    res_ficha = actualizar_ficha_tecnica_equipo(
        id_o_serial=eq_a.serial,
        datos=FichaTecnicaEquipoEntrada(
            modelo="Modelo Incorrecto Sin Confirmar",
            marca_cpu="AMD",
            familia_cpu="RYZEN_5",
            generacion_cpu="3000",
            ram_gb=16,
            tipo_ram="DDR4",
            ssd_gb=256,
            pantalla_pulgadas='14"',
        ),
        usuario_actual=asesora,
        bd=bd,
    )
    assert res_ficha["modelo"] == "Lenovo T495"  # candado anti-cambio intacto
    assert res_ficha["precio_venta_usd"] == 325.0
    # Asesora NO ve alerta pasiva ni costos
    assert "alerta_margen_bajo" not in res_ficha

    # Serialización inventario: oculto para asesora, visible para Dirección
    ser_ase = serializar_equipo(eq_a, incluir_costos=False)
    ser_dir = serializar_equipo(eq_a, incluir_costos=True)
    assert "alerta_margen_bajo" not in ser_ase
    assert ser_dir["alerta_margen_bajo"] is True
    assert ser_dir["tipo_alerta_margen"] == "MARGEN_BAJO"

    # 2. Edición LOTE_MISMO_MODELO aislada a compra_id=c1 (afecta eq_a y eq_b, NO eq_otro de c2)
    res_man = editar_precio_manual_equipo(
        id_o_serial=eq_a.serial,
        datos=PrecioManualEntrada(
            precio_venta_usd=360.0,
            motivo="Ajuste comercial lote T495",
            alcance="LOTE_MISMO_MODELO",
        ),
        bd=bd,
        usuario_actual=director,
    )
    assert res_man["equipos_afectados"] == 2
    bd.refresh(eq_a)
    bd.refresh(eq_b)
    bd.refresh(eq_otro)
    assert Decimal(eq_a.precio_promo_usd) == Decimal("360.00")
    assert Decimal(eq_b.precio_promo_usd) == Decimal("360.00")
    assert Decimal(eq_otro.precio_promo_usd) == Decimal("325.00")  # otra compra intacta

    aud = bd.query(AuditLog).filter(AuditLog.accion == "CAMBIO_PRECIO_MANUAL").first()
    assert aud is not None

    # 3. Ajuste porcentual preserva manuales
    res_aj = aplicar_ajuste_porcentual_tabulador(
        datos=AjustePorcentualEntrada(tipo_ajuste="MONTO_USD", monto_usd=10.0, marca_cpu="AMD"),
        bd=bd,
        usuario_actual=director,
    )
    assert res_aj["equipos_manuales_preservados"] >= 1
    bd.refresh(eq_a)
    assert Decimal(eq_a.precio_promo_usd) == Decimal("360.00")

    # 4. Restaurar al tabulador ($325 + $10 ajuste = $335)
    res_rest = restaurar_precio_tabulador_equipo(
        id_o_serial=eq_a.serial,
        bd=bd,
        usuario_actual=director,
    )
    assert res_rest["precio_personalizado"] is False
    assert res_rest["precio_venta_usd"] == 335.0

    # 5. Lista de Precios: mantiene condiciones refurbished + 6 meses garantía + 2h batería + teléfono asesoras
    lista = _construir_lista_precios(bd=bd, usuario_actual=asesora)
    cond = lista["condiciones_comerciales"]
    assert "refurbished" in cond["condicion"].lower()
    assert "6 meses" in cond["garantia"].lower()
    assert "2 horas" in cond["bateria"].lower()
    assert lista["telefono_asesoras"] == "0414-5522210"
