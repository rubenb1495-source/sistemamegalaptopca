# SPEC INICIAL — Fase 0: Clonación, Limpieza y Configuración Base (`megalaptop-admin`)

**Proyecto:** Sistema Administrativo MegaLaptop C.A. (`megalaptop-admin`)  
**Base de origen:** Clon arquitectónico y funcional 1:1 de `alfa-admin` (alineado con mejoras de `tekio-admin`)  
**Correo operativo de referencia:** `megalaptop.ve@gmail.com`  
**Sedes activas (exactamente 2):** `MegaLaptop Free Market` y `MegaLaptop Gran Bazar` (sin almacén central separado)

---

## 1. Resumen de Fase 0 Ejecutada
1. **Clonación y desvinculación de repositorio:**
   - Clonado 1:1 desde `https://github.com/rubenb1495-source/alfa-admin`.
   - Eliminado `.git` original e inicializado repositorio Git limpio (`main`) sin remoto heredado ni historial de Alfa.
   - Sin datos transaccionales ni usuarios de Alfa o Tekio; base de datos local limpia (`backend-python/datos/megalaptop_desarrollo.db`).
2. **Limpieza de marca a MegaLaptop C.A.:**
   - Eliminados todos los assets PNG de marca de Alfa (`backend-python/assets/*.png`, `frontend/public/brand/*.png`, `frontend/public/alfa-favicon.png`).
   - Eliminados los componentes `LogoAlfa.tsx` y `SplashAlfa.tsx`, reemplazados por `LogoMarca.tsx` y `SplashMarca.tsx` con soporte dual (imagotipo tipográfico limpio por defecto y cambio automático a PNG cuando se active `usarImagenLogo: true`).
   - Actualizados todos los textos de UI, metadatos PWA (`manifest.json`, `sw.js`), encabezados PDF, plantillas de WhatsApp, exportaciones Excel/PDF, respaldos ZIP y scripts de simulación (`[SIM-MEGALAPTOP]` / `ELIMINAR-SIM-MEGALAPTOP`).
3. **Configuración de 2 sedes exclusivas:**
   - `MegaLaptop Free Market` (CC Free Market, Naguanagua, Valencia, Edo. Carabobo)
   - `MegaLaptop Gran Bazar` (CC Gran Bazar, Valencia, Edo. Carabobo)
   - Eliminadas las 3 sedes heredadas (`Almacén Guaparo Norte`, `Local T38`, `Local V30-V31`). El inventario, traslados y cierres diarios (por tienda + consolidado) operan dinámicamente sobre estas 2 sedes.
4. **Módulos y reglas preservados 1:1 desde `alfa-admin`:**
   - Login por nombre de usuario (`username`), bloqueo tras 5 intentos fallidos, cambio obligatorio de clave temporal y registro `last_login`.
   - Personal sin acceso al sistema (sin correo obligatorio) y **mismo esquema de comisiones** de `alfa-admin`.
   - Tasa diaria BCV + regla de recargo matutino, financiamiento **Cashea** (separación de comisiones/fees y control de duplicados) y manejo estándar de errores **HTTP 422**.
   - Módulos activos de **Servicio Técnico** y **Garantías** (formularios de recepción + PDFs).
   - Cierres diarios por sede y consolidado, saldos y movimientos, contabilidad de partida doble, P&L y Dashboard de Dirección.

---

## 2. Inventario de Archivos Modificados, Creados y Eliminados

### Backend (`backend-python/`)
- **Configuración y núcleo:**
  - `backend-python/app/core/brand.py` — Centralización de `MARCA_MEGALAPTOP` y `dibujar_encabezado_y_marca_agua()` con soporte para variables de entorno y fallback tipográfico.
  - `backend-python/app/configuracion.py` — Nombre de app, SQLite local `megalaptop_desarrollo.db`, secreto dev y `APP_WEB_URL`.
  - `backend-python/app/main.py` — Healthcheck `/api/salud` actualizado a `MegaLaptop C.A. API`.
  - `backend-python/app/semilla.py` — Exactamente 2 sedes (`MegaLaptop Free Market`, `MegaLaptop Gran Bazar`) y usuario inicial `DIRECCION` (`usuario="admin"`, `correo="megalaptop.ve@gmail.com"`, configurable por env).
  - `backend-python/app/semilla_finanzas.py` — Catálogo base limpio listo para inyectar los instrumentos exactos de MegaLaptop C.A.
  - `backend-python/app/semilla_contabilidad.py` — Plan de cuentas renombrado a `CUENTAS_BASE_MEGALAPTOP`.
  - `backend-python/pyproject.toml`, `backend-python/.env.example`, `backend-python/README.md`, `backend-python/app/__init__.py`, `backend-python/app/rutas/__init__.py`.
- **Rutas y servicios:**
  - `backend-python/app/rutas/administracion.py` — Encabezados, nombres de archivos P&L (`estado_resultados_megalaptop.*`) y limpieza `[SIM-MEGALAPTOP]` / `ELIMINAR-SIM-MEGALAPTOP`.
  - `backend-python/app/rutas/admin_importacion.py`, `cashea_finanzas.py`, `logistica_avanzada.py`, `operaciones.py`, `usuarios.py` (`Mega-XXXXX!` y URL app).
  - `backend-python/app/servicios/pdf_documentos.py`, `pdf_nota.py`, `pdf_recepcion_tecnica.py`, `pdf_traslado.py`, `app/utils/pdf_branding.py` — Todos centralizados a `MARCA_MEGALAPTOP` y `RUTA_LOGO_MEGALAPTOP` / `RUTA_MARCA_AGUA_MEGALAPTOP`.
  - `backend-python/app/servicios/limpieza_simulacion.py` (`[SIM-MEGALAPTOP]`), `respaldo.py` (`respaldo_megalaptop_*.zip`), `tasas_externas.py` (`MegaLaptopAdmin/1.0`).
- **Scripts y assets:**
  - Renombrados `scripts/simulacion_general_megalaptop.py` y `scripts/limpiar_simulacion_megalaptop.py`.
  - Eliminados todos los PNG heredados de `backend-python/assets/`.

### Frontend (`frontend/`)
- **Marca, estilos y configuración:**
  - `frontend/src/config/brand.ts` — `MARCA_MEGALAPTOP` (single source of truth).
  - `frontend/src/app/globals.css` — Variables `--brand-primary`, `--brand-secondary`, `--brand-surface`, `--brand-ink`, `--brand-bg`.
  - `frontend/src/components/LogoMarca.tsx` y `SplashMarca.tsx` (creados) — Eliminados `LogoAlfa.tsx` y `SplashAlfa.tsx`.
  - `frontend/src/app/layout.tsx`, `page.tsx`, `login/page.tsx`, `dashboard/layout.tsx`.
  - `frontend/public/manifest.json`, `frontend/public/sw.js`, `frontend/package.json`, `frontend/.env.example`, `frontend/.env.local`, `frontend/README.md`.
  - `frontend/src/servicios/api.ts` (`megalaptop_admin_token`).
  - Eliminados los PNG heredados de `frontend/public/brand/` y `frontend/public/alfa-favicon.png`.
- **Páginas y componentes UI:**
  - `dashboard/administracion/page.tsx`, `contabilidad/page.tsx`, `cotizaciones/page.tsx`, `direccion/page.tsx`, `finanzas/cashea/page.tsx`, `taller/casos/page.tsx`, `taller/recepcion/page.tsx`, `usuarios/page.tsx`, `ventas/devoluciones/page.tsx`, `ventas/nueva/page.tsx`.
  - `components/BarraListaPrecios.tsx`, `BotonInstalarPWA.tsx`, `CentroAlertas.tsx`, `ModalAperturaDiaria.tsx`, `PantallaCambioClaveObligatorio.tsx`, `TarjetaRespaldoBD.tsx`.
  - `src/lib/whatsapp.ts` — Todas las plantillas actualizadas a **MEGALAPTOP C.A.** y sede por defecto `MegaLaptop Free Market`.

---

## 3. Puntos Exactos de Inyección para el Siguiente Paso

### Punto de Inyección 1: Identidad Visual (Colores, RIF, Logo y Marca de Agua)
1. **Backend (PDFs y datos corporativos):**
   - Archivo: `backend-python/app/core/brand.py` → diccionario `MARCA_MEGALAPTOP` (`rif`, `direccion_principal`, `telefono_principal`, `colores.primario`, `colores.secundario`, `colores.superficie`).
   - Assets PNG para PDFs (colocar en `backend-python/assets/`):
     - `megalaptop-logo-horizontal.png` (encabezado de Nota de Entrega, Cotización, Devolución, Garantía, Servicio Técnico, Traslado y P&L)
     - `megalaptop-isotipo.png` (fallback de marca de agua)
     - `megalaptop-watermark.png` (marca de agua centrada con ~7% de opacidad)
2. **Frontend (UI, PWA y Splash):**
   - Archivo: `frontend/src/config/brand.ts` → actualizar `MARCA_MEGALAPTOP` (`rif`, `direccionPrincipal`, `colores`) y cambiar `usarImagenLogo: true`.
   - Archivo: `frontend/src/app/globals.css` → actualizar variables CSS `:root` (`--brand-primary`, `--brand-secondary`, `--brand-surface`, `--brand-ink`, `--brand-bg`).
   - Archivo: `frontend/public/manifest.json` → actualizar `theme_color` y `background_color`.
   - Assets PNG para UI (colocar en `frontend/public/brand/` y `frontend/public/icons/`):
     - `frontend/public/brand/megalaptop-logo-horizontal.png`
     - `frontend/public/brand/megalaptop-logo-horizontal-blanco.png`
     - `frontend/public/brand/megalaptop-isotipo.png`
     - `frontend/public/icons/icon-192.png`, `icon-512.png`, `icon-maskable-512.png`

### Punto de Inyección 2: Instrumentos Financieros de MegaLaptop C.A.
- Archivo: `backend-python/app/semilla_finanzas.py` → lista `INSTRUMENTOS_INICIALES`.
- Formato por tupla: `(nombre, moneda, tipo_precio, requiere_verificacion, liquida_en_bs)`.
  - Divisas / Cripto (`USD`/`USDT`, `PROMO`, `liquida_en_bs=False`): cajas efectivo por sede o general, Zelle, Binance USDT, cuentas USD.
  - Bolívares (`BS`, `REGULAR`, `requiere_verificacion=True`, `liquida_en_bs=True`): bancos nacionales, Pago Móvil, puntos de venta.
  - **Conservar sin renombrar** los 3 instrumentos especiales usados por POS, Cashea y Cierres Diarios (`cierre_diario_servicio.py`): `"Cashea · financiado"`, `"Equipo como parte de pago"` y `"Cuenta por cobrar"`.

### Punto de Inyección 3: Arranque Limpio (01/12/2026 — Sin Migración Histórica)
- Se descarta la migración histórica desde Google Sheets; el sistema arranca en cero el **01/12/2026**.
- **Apertura operativa en producción:**
  1. Carga de **saldos iniciales** en los **17 instrumentos financieros** (y cuentas por pagar/cobrar de apertura si aplican).
  2. Carga de **inventario inicial** (masiva por Excel/CSV o manual) distribuido en **MegaLaptop Free Market**, **MegaLaptop Gran Bazar** y **Almacén Cristal**.

### Punto de Inyección 4: Despliegue Producción (GitHub + Vercel + Neon PostgreSQL)
- Backend env (`backend-python/.env.example`): `POSTGRES_URL` (Neon), `JWT_SECRET`, `CORS_ORIGINS`, `APP_WEB_URL`.
- Frontend env (`frontend/.env.example`): `NEXT_PUBLIC_API_URL` apuntando al backend en Vercel.
