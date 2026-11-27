# Catálogo Funcional de Módulos — `megalaptop-admin`

Detalle funcional alineado 1:1 con `alfa-admin` / `tekio-admin` para **MegaLaptop C.A.** (operando sobre **MegaLaptop Free Market** y **MegaLaptop Gran Bazar**).

---

## 1. Autenticación, Roles y Seguridad
- **Inicio de sesión:** Por `username` (correo no obligatorio).
- **Protección contra fuerza bruta:** Bloqueo automático tras **5 intentos fallidos** de contraseña.
- **Primer acceso y auditoría:** Cambio obligatorio de **clave temporal** en el primer login y actualización automática de `last_login`.
- **Roles:** `Director`, `Administrador`, `Líder Comercial`, `Asesor`, `Técnico`.
- **Personal sin acceso al sistema:** Registro de colaboradores sin credenciales ni correo obligatorio para cálculo y pago de comisiones.

---

## 2. Inventario Multi-Sede y Transferencias
- **Sedes:** **MegaLaptop Free Market** y **MegaLaptop Gran Bazar** (sin almacén central separado).
- **Convención de SKUs:**
  - Equipos: Laptops (`LEN-...`, `DEL-...`) y CPUs (`CPU-...`).
  - Componentes: prefijo `CO-` (`CO-BAT-...`, `CO-DISCO-...`).
  - Accesorios: prefijo `AC-` (`AC-CARG-...`, `AC-MOUSE-...`, `AC-CABLE-...`, `AC-FUNDA`).
- **Operaciones:** Control de stock y costo unitario por sede, carga masiva de inventario (incluyendo migración inicial desde *MegaLaptop Sistema Administrativo*) y transferencias trazables entre Free Market y Gran Bazar.

---

## 3. Compras, Proveedores y Cuentas por Pagar (CxP)
- **Proveedores nacionales a crédito:** Despachos a crédito con control de vencimiento (ej. proveedor **Alfa**, folios `DESP-XXXX`, plazo 30 días).
- **Compras históricas e inventario inicial:** Soporte para compras `C-XXXX` marcadas como *"Pagada antes del sistema"* junto con cuentas por pagar activas.
- **Pagos y abonos:** Aplicación de pagos contra despachos/facturas de proveedores y actualización inmediata de saldos e instrumentos financieros.

---

## 4. Ventas (POS), Tasas y Cashea
- **POS y Ventas:** Registro de ventas en tienda (Free Market / Gran Bazar), cotizaciones, recibos PDF y actualización inmediata de inventario y saldos.
- **Tasas BCV / USDT:** Tasa diaria BCV automática/configurable con regla de **recargo matutino sobre la brecha BCV–USDT (10%–12%)**.
- **Financiamiento Cashea:** Cálculo de cuotas, separación explícita de **comisiones/fees de Cashea** y verificación de duplicados durante la conciliación.
- **Validaciones:** Respuestas estandarizadas **HTTP 422** en endpoints FastAPI y manejo consistente en formularios Next.js.

---

## 5. Personal y Comisiones
- **Esquema heredado de `alfa-admin`:** Cálculo automático de comisiones por vendedor y rol (incluyendo personal sin acceso al sistema).
- **Liquidación:** Reportes detallados por periodo y módulo de liquidación/pago de comisiones.

---

## 6. Servicio Técnico y Garantías
- **Recepción de equipos:** Formularios dedicados para **garantía** y **servicio técnico** (mismo flujo de `alfa-admin` y `tekio-admin`).
- **Seguimiento:** Estados de diagnóstico, reparación, entrega y repuestos aplicados.
- **Comprobantes PDF:** Generación de constancias de recepción de garantía y órdenes de servicio técnico con identidad visual de **MegaLaptop C.A.**

---

## 7. Cierres Diarios, Tesorería, Contabilidad y Dashboards
- **Cierres Diarios:** Cierre individual por tienda (**Free Market** y **Gran Bazar**) y **cierre general consolidado**.
- **Instrumentos Financieros:** Panel de saldos y movimientos por cuenta bancaria, caja en efectivo, Pago Móvil, Zelle/Binance y puntos de venta.
- **Contabilidad de Partida Doble:** Asientos automáticos y manuales, balance y **Estado de Resultados (P&L)** con generador de **resumen listo para WhatsApp**.
- **Dashboard de Dirección:** Indicadores ejecutivos en tiempo real y alertas operativas/financieras.
