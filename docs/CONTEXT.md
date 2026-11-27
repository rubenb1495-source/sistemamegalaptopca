# CONTEXT.md — Sistema Administrativo MegaLaptop C.A.

## 1. Identidad del Proyecto
- **Nombre del sistema:** Sistema Administrativo MegaLaptop C.A. (`megalaptop-admin`)
- **Razón social:** MegaLaptop C.A.
- **Rubro:** Venta de laptops corporativas/remanufacturadas, CPUs, componentes, accesorios y servicio técnico.
- **Correo operativo de referencia:** `megalaptop.ve@gmail.com`
- **Repositorio GitHub:** `[POR DEFINIR — ej. megalaptop-admin]`
- **URL Producción (Vercel):** `[POR DEFINIR — ej. megalaptop-admin-web.vercel.app]`
- **Base de origen:** Clon arquitectónico y funcional 1:1 de `alfa-admin` (alineado con mejoras de `tekio-admin`).
- **Idioma del sistema:** 100% Español (UI, validaciones, reportes, PDFs y lógica de negocio).

---

## 2. Stack Tecnológico e Infraestructura
- **Frontend:** Next.js + TypeScript (desplegado en Vercel).
- **Backend:** Python + FastAPI + SQLAlchemy (desplegado en Vercel).
- **Base de Datos:** Neon PostgreSQL (producción) con migraciones idempotentes.
- **Flujo de trabajo:** `SPEC` → Implementación en Antigravity → Simulación `[SIM-MEGALAPTOP]` / Regresión → Reset a cero → Despliegue en Vercel.

---

## 3. Estructura Operativa y Catálogo

### 3.1. Ubicaciones Operativas (3 en total)
1. **MegaLaptop Free Market** (Tienda) — Telf: `0414-5522210`
2. **MegaLaptop Gran Bazar** (Tienda / Centro) — Telf: `0424-4525072`
3. **Almacén Cristal** (Almacén y Taller) — Telf: `0424-6251263`

*(Administración General: `0424-2576444`. El stock, las transferencias de inventario y las recepciones de taller/garantías operan sobre las 3 ubicaciones; los cierres diarios por tienda aplican a Free Market y Gran Bazar, y el cierre consolidado engloba toda la operación).*

### 3.2. Categorías y Convención de SKUs
- **Equipos:** Laptops (ej. `LEN-TP11E-CEL-8-128`, `LEN-TP11EYOG-M3-8-256`, `DEL-LAT5401-I5G9-8-256`, `DEL-PRE3551-I5G10-8-256`) y CPUs (`CPU-I3G2-8-256`, `CPU-GAMING-R7-32-1T`).
- **Componentes (`CO-`):** Baterías (`CO-BAT-...`), discos SSD/HDD (`CO-DISCO-...`).
- **Accesorios (`AC-`):** Cargadores (`AC-CARG-...`), mouse (`AC-MOUSE-...`), cables (`AC-CABLE-...`), fundas (`AC-FUNDA`).

### 3.3. Estrategia de Arranque Limpio (01/12/2026 — Sin Migración Histórica)
- **Sin migración histórica desde Google Sheets:** El sistema sale a producción en cero el **01/12/2026**.
- **Apertura inicial:**
  1. Carga de **saldos iniciales** en los **17 instrumentos financieros** (y cuentas por pagar/cobrar de apertura si aplican).
  2. Carga de **inventario inicial** (masiva por Excel/CSV o manual) distribuido en **MegaLaptop Free Market**, **MegaLaptop Gran Bazar** y **Almacén Cristal**.
- **Proveedores nacionales a crédito:** Soporte activo para despachos a crédito con vencimiento (ej. despachos `DESP-XXXX`, plazo 30 días).

---

## 4. Módulos y Reglas de Negocio (Heredados de `alfa-admin` / `tekio-admin`)

### 4.1. Autenticación, Roles y Seguridad
- Inicio de sesión por **nombre de usuario** (sin requerir correo obligatorio).
- Bloqueo automático tras **5 intentos fallidos** de contraseña.
- Cambio obligatorio de **clave temporal** en el primer inicio de sesión y registro de último acceso (`last_login`).
- Control de acceso granular por roles (Director, Administrador, Líder Comercial, Asesor, Técnico).
- Soporte para **personal sin acceso al sistema** (sin correo obligatorio para cálculo y pago de comisiones).

### 4.2. Inventario Multi-Sede y Transferencias
- Control de stock y costo unitario por sede (**MegaLaptop Free Market** y **MegaLaptop Gran Bazar**).
- Carga masiva de inventario y transferencias entre sedes con trazabilidad completa.

### 4.3. Ventas (POS), Tasas y Cashea
- Tasa diaria BCV automática/configurable con regla de recargo matutino sobre la brecha BCV-USDT (10%–12%).
- **Financiamiento Cashea activo:** Cálculo de cuotas, separación clara de comisiones/fees de Cashea y verificación de duplicados en conciliación.
- Manejo estandarizado de validaciones y errores **HTTP 422** en formularios y endpoints.

### 4.4. Personal y Comisiones
- **Mismo esquema de comisiones de `alfa-admin`:** Cálculo automatizado por vendedor/rol, reportes detallados y módulo de liquidación de pagos.

### 4.5. Servicio Técnico y Garantías (Activo)
- Formularios de recepción de equipos para **garantía** y **servicio técnico** (mismo flujo de `alfa-admin` y `tekio-admin`).
- Generación de comprobantes **PDF** de recepción de garantía y orden de servicio técnico con identidad visual de MegaLaptop C.A.

### 4.6. Cierres Diarios, Contabilidad y Dashboards
- **Cierres diarios por tienda** (Free Market y Gran Bazar) y **cierre general consolidado**.
- Panel de **saldos y movimientos** por instrumento financiero.
- Contabilidad de partida doble, estados financieros (P&L con resumen para WhatsApp) y Dashboard de Dirección con alertas.

---

## 5. Pendientes Mínimos antes de Producción
- **Identidad visual:** Color principal, logotipo y marca de agua para la UI y PDFs (recibos, cotizaciones, garantías y servicio técnico).
- **Instrumentos financieros:** Lista exacta de cuentas bancarias, cajas en efectivo, Pago Móvil, Zelle/Binance y puntos de venta propios de MegaLaptop C.A.
- **Credenciales de despliegue:** Repositorio GitHub, proyecto en Vercel y base de datos Neon PostgreSQL de MegaLaptop.
