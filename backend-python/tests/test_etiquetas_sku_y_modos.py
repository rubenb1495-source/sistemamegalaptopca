from __future__ import annotations

from app.rutas.escaner_etiquetas import _extraer_serial_de_entrada
from app.servicios.etiquetas_pdf import (
    _extraer_specs_etiqueta,
    generar_etiquetas_articulos_pdf,
    generar_etiquetas_pdf,
)


def test_extraer_serial_o_sku_desde_qr():
    assert _extraer_serial_de_entrada("https://megalaptop-web.vercel.app/escaner?serial=ABC1234") == "ABC1234"
    assert _extraer_serial_de_entrada("https://megalaptop-web.vercel.app/escaner?sku=SSD-DISCO-M-2-SATA") == "SSD-DISCO-M-2-SATA"
    assert _extraer_serial_de_entrada("  ram-pc-8gb  ") == "RAM-PC-8GB"


def test_etiquetas_sku_articulos_termica_y_carta():
    datos = [
        {
            "sku": "SSD-DISCO-M-2-SATA",
            "descripcion": "Disco M.2 SATA 128GB SSD",
            "tipo": "COMPONENTE",
            "categoria": "Almacenamiento",
        }
    ]
    pdf_term = generar_etiquetas_articulos_pdf(datos * 3, formato="termica")
    pdf_carta = generar_etiquetas_articulos_pdf(datos * 2, formato="carta")
    assert pdf_term.startswith(b"%PDF")
    assert len(pdf_term) > 1500
    assert pdf_carta.startswith(b"%PDF")
    assert len(pdf_carta) > 1500


def test_etiquetas_equipos_modos_recepcion_y_final():
    eq_pendiente = {
        "serial": "TESTREC01",
        "marca": "Dell",
        "modelo": "Latitude 5420",
        "procesador": "Intel Core i5-1145G7",
        "ram_detectada": "",
        "disco_detectado": "",
        "estado": "REVISION",
        "especificaciones_verificadas": False,
    }
    cpu, ram, disco, franja = _extraer_specs_etiqueta(eq_pendiente)
    assert "i5-1145G7" in cpu
    assert ram == "Sin RAM"
    assert disco == "Sin Disco"
    assert "Sin RAM" in franja and "Sin Disco" in franja

    pdf_rec = generar_etiquetas_pdf([eq_pendiente], formato="termica", tipo="recepcion")
    assert pdf_rec.startswith(b"%PDF")

    eq_listo = {
        "serial": "TESTFIN01",
        "marca": "Lenovo",
        "modelo": "ThinkPad T495",
        "procesador": "AMD Ryzen 5 Pro 3500U",
        "ram_detectada": "16GB DDR4",
        "disco_detectado": "512GB NVMe SSD",
        "estado": "LISTO",
        "especificaciones_verificadas": True,
    }
    _, ram2, disco2, franja2 = _extraer_specs_etiqueta(eq_listo)
    assert ram2 == "16GB RAM"
    assert disco2 == "512GB NVMe"
    assert "16GB RAM" in franja2 and "512GB NVMe" in franja2

    pdf_fin_50 = generar_etiquetas_pdf([eq_listo], formato="termica", tipo="final")
    pdf_fin_carta = generar_etiquetas_pdf([eq_listo], formato="carta", tipo="final")
    assert pdf_fin_50.startswith(b"%PDF")
    assert pdf_fin_carta.startswith(b"%PDF")
