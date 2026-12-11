# CONTEXT.md — Sistema Administrativo MegaLaptop C.A.

## 1. Identidad del Proyecto
- **Nombre del sistema:** Sistema Administrativo MegaLaptop C.A. (`megalaptop-admin`)
- **Razón social:** MegaLaptop C.A.
- **Rubro:** Venta de laptops corporativas/remanufacturadas, CPUs, componentes, accesorios y servicio técnico.
- **Correo operativo de referencia:** `megalaptop.ve@gmail.com`
- **Repositorio GitHub:** `https://github.com/rubenb1495-source/sistemamegalaptopca` (rama `main`)
- **URL Producción (Vercel):**
  - Frontend: `https://megalaptop-web.vercel.app`
  - Backend API: `https://megalaptop-api.vercel.app`
- **Identidad visual oficial:** Azul marino `#1F3673` / `#152652` y acento cian `#0FA8E0`.
- **Zona horaria oficial:** `America/Caracas` (`UTC-4`).
- **Base de origen:** Clon arquitectónico y funcional 1:1 de `alfa-admin` (alineado con mejoras de `tekio-admin`).
- **Idioma del sistema:** 100% Español (UI, validaciones, reportes, PDFs y lógica de negocio).

---

## 2. Stack Tecnológico e Infraestructura
- **Frontend:** Next.js + TypeScript (desplegado en Vercel).
- **Backend:** Python + FastAPI + SQLAlchemy (desplegado en Vercel).
- **Base de Datos:** Neon PostgreSQL (producción) con migraciones idempotentes.
- **Flujo de trabajo obligatorio (Staging primero):** Todo cambio nuevo se desarrolla, prueba (`pytest` + `npm run build`) y sube primero a la rama **`staging`** (Preview de Vercel). Solo tras la aprobación explícita del usuario se hace `merge` de `staging` → `main` (Producción).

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

## 5. Paquete de Nivelación para Producción (01/12/2026) — 100% Implementado y Verificado
1. **Alerta obligatoria de cargador en POS:** `sin_cargador` + `motivo_sin_cargador` en `VentaCrearEntrada` y tabla `ventas`, bloqueo HTTP 422 sin desbloqueo explícito, banner/sonido en `/dashboard/ventas/nueva` y nota en PDF de Nota de Entrega.
2. **Compras Internacionales → Primer Costo → Costo Final → Trazabilidad:** `GET/POST /api/importaciones/lotes`, `POST /api/importaciones/lotes/{id}/recibir`, `/dashboard/logistica/importaciones` y `/dashboard/logistica/trazabilidad` (costos ocultos para roles operativos).
3. **Recuperación / Regeneración de clave olvidada:** `POST /api/auth/solicitar-recuperacion` (desde `/login`, sin revelar existencia), `GET /api/auth/solicitudes-recuperacion` y `POST /api/usuarios/{id}/regenerar-clave` (solo `DIRECCION`/`ADMINISTRACION`, genera clave temporal, activa `debe_cambiar_clave` / `debe_cambiar_password`, desbloquea cuenta y permite compartir por WhatsApp/portapapeles).
4. **Vueltos en Bs por Pago Móvil (Tasa USDT):** Tabla `vueltos_pago_movil`, campo `vuelto_pago_movil` en `VentaCrearEntrada`, `GET /api/administracion/vueltos` y `POST /api/administracion/vueltos/{id}/pagar` con cálculo automático a tasa USDT, plazo al próximo día hábil en la mañana (lunes si cae fin de semana) y asientos contables balanceados (`1.1.01` ↔ `2.1.01`).
5. **Tasa BCV del próximo día hábil directo desde `bcv.org.ve`:** `consultar_tasa_bcv_oficial()` en `app/servicios/tasas_externas.py` con parser de `#dolar` y `Fecha Valor` (fallback automático a `ve.dolarapi.com`), propagado en `GET /api/tasas/hoy` y `POST /api/tasas/sincronizar`.
6. **Rol `LIDER_VENTAS`, 2 Equipos con Metas, Reporte Excel y Ventas en Vivo:** Rol `LIDER_VENTAS` (sin acceso a costos), 2 equipos (`EQUIPO_A` Free Market + `EQUIPO_B` Gran Bazar, meta global inicial `$20,000.00`), `GET /api/ventas/equipos-metas`, `PUT /api/ventas/equipos-metas/{id}`, `GET /api/ventas/dashboard-vivo`, `GET /api/ventas/reporte-excel` (`.xlsx`) y vista TV `/dashboard/ventas-en-vivo`.
7. **N° de Orden Cashea obligatorio + Conciliación + Edición ADMIN:** `numero_orden_cashea` obligatorio en `POST /api/ventas` con Cashea (HTTP 422 si falta), filtro `GET /api/finanzas/cashea?orden_cashea=...` con 1 fila única por nota, `PATCH /api/finanzas/cashea/{id}/orden` exclusivo para `DIRECCION`/`ADMINISTRACION` e interfaz en `/dashboard/finanzas/cashea` y `/dashboard/ventas/nueva`.
8. **Verificación Contable y Arranque Limpio:** Migraciones idempotentes en Neon PostgreSQL / SQLite, suite `pytest` 100% verde (`73/73`), `npm run build` sin errores y Balance General cuadrado (`ecuacion_cuadrada: true`, diferencia `$0.00`).
9. **Generación automática de SKU desde la descripción (Componentes, Repuestos y Accesorios):** Utilidad centralizada `utils/sku.py` (`generar_sku_desde_descripcion`), prefijos limpios por categoría sin tildes/conectores y unicidad con sufijos `-02`, `-03`; vista previa en tiempo real `GET /api/inventario/componentes/sugerir-sku` y `POST /api/inventario/componentes`; SKU opcional en catálogo, compras uno a uno, cargas masivas `.xlsx`/`.csv` y plantilla `03_inventario_componentes_megalaptop.xlsx`; autocompletado en vivo con etiqueta *"Automático"* en frontend (`/dashboard/catalogo` y `/dashboard/logistica/compras`).
10. **Inicio de sesión "Continuar con Google" (OAuth 2.0 / GIS sin auto-registro):** `POST /api/auth/google` verificando `GOOGLE_CLIENT_ID` (`google-auth`), columnas `usuarios.google_sub` y `usuarios.ultimo_acceso_en`, rechazo `403` para correos no registrados/sin acceso, `423` para cuentas bloqueadas, `401` para tokens inválidos/no verificados, auditoría `LOGIN_GOOGLE` en `audit_logs` y botón en `/login` con `NEXT_PUBLIC_GOOGLE_CLIENT_ID` (oculto limpiamente si no está definido). Validado con `tests/test_auth_google.py`.
11. **Carga Masiva de Revisión y Preparación de Equipos (28 columnas CSV/Excel) + Requisiciones por Serial:** `GET /api/preparacion/carga-masiva/plantilla`, `POST /api/preparacion/carga-masiva/preview`, `POST /api/preparacion/carga-masiva/confirmar` (transacción atómica con limpieza automática de mojibake y discos USB, descuento de almacén, suma a COGS con asiento cuadrado `$0.00`, estado `POR_INCIDENCIA` o `LISTO`), tabla `requisiciones_repuestos`, `GET/PATCH /api/compras/requisiciones-repuestos` con vista por serial y agrupada para comprar, exportación Excel/WhatsApp y alertas al área técnica al marcar `RECIBIDO`. Validado con `tests/test_carga_masiva_preparacion.py`.
12. **Lista de Precios Comercial (WhatsApp, PDF y Excel `.xlsx`) con Condiciones Refurbished y Teléfono de Asesora:** Nota fija visible en todas las salidas (*Equipos Refurbished usados certificados, 6 meses de garantía, batería con aval mínimo de 2 horas*) y resolución automática del contacto comercial de la `ASESORA` / `LIDER_VENTAS` (o selector *"Asesora de contacto"* para `DIRECCION`/`ADMINISTRACION` en `BarraListaPrecios.tsx`), sin exponer nunca el teléfono de Administración ni Depósito/Taller. Endpoints `GET /api/catalogo/lista-precios`, `/api/catalogo/lista-precios-pdf` (`/api/inventario/lista-precios/pdf`) y `/api/catalogo/lista-precios-excel` (`/api/inventario/lista-precios/excel`) con `?asesora_id=`. Validado con `tests/test_lista_precios_asesora.py`.
13. **Paridad Tekio (POS Asesor, Préstamos Mensuales con 3 Modalidades y Recepción GT/ST para Asesoras):** Selector de Asesor en POS (`/dashboard/ventas/nueva`) filtrado solo a roles comerciales (`ASESORA`, `ENCARGADO_TIENDA`, `LIDER`, `LIDER_VENTAS`, `TECNICO`); préstamos en `contabilidad.py` y `/dashboard/contabilidad` con captura/vista de tasa `% mensual`, interés mensual sugerido y modal de pago en 3 modalidades (`SOLO_INTERES`, `CUOTA_COMPLETA`, `ABONO_CAPITAL` con botón *"Liquidar saldo total"*); y permisos de Recepción Técnica GT/ST habilitados para `ASESORA` y `LIDER_VENTAS` en `recepcion_tecnica.py` y menú lateral. Validado con `tests/test_paridad_tekio_prestamos_y_recepcion.py`.
14. **Paridad Final con Tekio (Vueltos PM Multi-Tasa, Cierre Diario, Nómina Rápida + Préstamos Personal y Fix Doble Comisión ST):**
    - **Vueltos Pago Móvil (`USDT` / `BCV` / `Bs Exacto`):** Selector de tasa en POS (`/dashboard/ventas/nueva`) y recálculo en vivo (`ORIGINAL`, `USDT`, `BCV`, `BS_EXACTO`) en `PanelVueltosBs.tsx`, `esquemas_finanzas.py`, `ventas.py` y `vueltos_y_metas.py` (devolviendo `tasa_bcv_hoy` y `tasa_usdt_hoy`).
    - **Cierre Diario (`cierre_diario.py` y `cierre_diario_servicio.py`):** Exclusión de `APERTURA` y `TRASLADO_CAJA_ADMIN` de los ingresos de cierre por tienda, endpoint `POST /api/cierre-diario/recibir-caja` para entrega de caja tienda → administración, y visualización de **Ventas a Precio Regular** (`cantidad_ventas_regular`, `total_ventas_regular_usd`) en UI y mensaje WhatsApp.
    - **Nómina Rápida, Adelantos y Préstamos al Personal:** Tabla `prestamos_personal`, endpoints `GET /api/admin/nominas/personal-rapido` (búsqueda por nombre/cédula con quincena sugerida y deudas pendientes) y `POST /api/admin/nominas/pago-rapido` (`QUINCENA` con descuento FIFO total/parcial de deudas, `ADELANTO` y `PRESTAMO`) con asientos contables balanceados (`$0.00`) y componente `PanelNominaPagoRapido.tsx` montado en `/dashboard/administracion`.
    - **Fix Doble Comisión 50% Técnico:** Omisión de `CasoPostventa` ya vinculado a venta POS (`venta_id`) en `finanzas.py` y `taller.py`. Validado con `tests/test_paridad_tekio_final.py` (`86/86` pytest verdes, `38/38` páginas Next.js).
15. **Paridad Integral de Administración, Finanzas y Logística con Tekio (`89/89` pytest, `41/41` Next.js):**
    - **Socios y Reparto de Utilidades (`/dashboard/finanzas/utilidades`):** Tablas `socios`, `repartos_utilidades`, `repartos_utilidades_detalle`; endpoints `GET/POST/PUT /api/contabilidad/socios`, `GET /api/contabilidad/utilidades/simular`, `GET/POST /api/contabilidad/utilidades/repartos` (asiento automático `3.2.01` ↔ `1.1.01`) y `GET /api/contabilidad/utilidades/repartos/{id}/pdf` (Acta PDF con branding MegaLaptop `#1F3673`).
    - **Resumen Ejecutivo P&L WhatsApp + Exportaciones Contables/Fiscales/Auditoría:** `GET /api/admin/estado-resultados/resumen-ejecutivo` + `ModalResumenEjecutivoPL.tsx`, `GET /api/contabilidad/balance-general/export?formato=xlsx|pdf`, `GET /api/admin/auditoria/exportar/{xlsx|csv}`, `GET /api/admin/conciliacion/pdf`, y vistas dedicadas `/dashboard/finanzas/vueltos` y `/dashboard/finanzas/auditoria`.
    - **Menú Lateral Reorganizado (Paridad Tekio):** Accesos directos en Finanzas para `Depto. Administración`, `Contabilidad y Balance`, `Reparto Utilidades`, `Vueltos Pago Móvil`, `Fiscal · SENIAT`, `Nómina y Laboral`, `Préstamos`, `Auditoría Interna`, `Tesorería`, `Pagos y CxC`, `Cashea`, `Conciliación`, `Comisiones y Cierre` y `Apertura`.
    - **Logística, Ventas y UX:** `recepcion_compras.py` (plantilla `.xlsx`, `preview` y `confirmar` masivo de compras), cambio de estado masivo de equipos (`POST/PATCH /api/logistica/equipos/estado-masivo`), alias `/api/ventas/{id}/etiqueta-envio-pdf`, y componentes `ModalRecargoDiario.tsx`, `ModalCompartirAcceso.tsx` e `InstaladorPwa.tsx`. Validado con `tests/test_paridad_tekio_completa.py`.
16. **Auditoría Contable y de Tesorería de Cashea (CxC Dedicada y Doble Momento Contable — `91/91` pytest):**
    - **Instrumentos No Líquidos (`es_liquido` / `activo_tesoreria`):** Columnas idempotentes en `instrumentos_financieros` marcando `Cashea · financiado`, `Cuenta por cobrar` y `Equipo como parte de pago` como no líquidos; guard centralizado `app/servicios/tesoreria_guard.py` que bloquea con **HTTP `400 Bad Request`** su uso en gastos, CxP, nómina, comisiones, reparto de utilidades y traslados/cambios de tesorería; y exclusión automática de la Disponibilidad Líquida (`1.1.01`, Dirección, Tesorería y Cierre Diario).
    - **Plan de Cuentas y Doble Momento Contable:** Cuenta dedicada `1.1.02.02 Cuentas por Cobrar — Cashea` separada de `1.1.02 Cuentas por Cobrar — Clientes`.
      - *Momento 1 (Venta POS):* Debe `1.1.01` (solo inicial líquida) + Debe `1.1.02.02` (100% financiado) = Haber `4.1.01` (sin registrar comisiones Cashea aún).
      - *Momento 2 (Liquidación/Conciliación Cashea):* Debe `1.1.01` (depósito neto real) + Debe `8.1.01` (descuento real de comisiones/cargos) = Haber `1.1.02.02` (cancela 100% de CxC Cashea).
    - **Frontend:** `?solo_liquidos=true` en todos los selectores de pago/egreso/destino (manteniendo Cashea solo en POS), línea informativa separada **`Financiado Cashea (CxC)`** en Cierre Diario y conciliación exacta contra `1.1.02.02` del Balance General (`$0.00`). Validado con `tests/test_cashea_contabilidad_y_tesoreria.py`.
17. **Módulo de Inventario de Activos Fijos por Tienda y Almacén (`96/96` pytest, `42/42` Next.js):**
    - **Modelo y Migración Segura (`modelos_admin.py`, `main.py`):** Extensión idempotente de `activos_fijos` (`ubicacion_interna`, `marca`, `modelo`, `serial`, `cantidad`, `costo_unitario_usd`, `valor_total_usd`, `es_apertura_inicial`, `observaciones`, `actualizado_en`, autogeneración `AF-0001`...) y nueva tabla de auditoría `activos_fijos_movimientos` (`ALTA`, `TRASLADO`, `CAMBIO_ESTADO`, `DESINCORPORACION`, `EDICION`), usando dinámicamente las sedes y almacenes reales de `sucursales`.
    - **Contabilidad Automática y Balance General:** Cuenta `1.2.01 Propiedad, Planta y Equipo (Activos Fijos)`. Apertura inicial (`Debe 1.2.01 / Haber 3.1.01`, sin tocar caja/bancos ni P&L), compra nueva (`Debe 1.2.01 / Haber 1.1.01` validando instrumento líquido o `Haber 2.1.01` CxP), y baja/desincorporación con motivo obligatorio (`Debe 7.3.02 / Haber 1.2.01`).
    - **API, Plantilla Excel, Carga Masiva en 2 Pasos y PDFs (`app/rutas/activos_fijos.py`):** `GET/POST /api/activos-fijos`, `PATCH /{id}`, `POST /{id}/trasladar`, `GET /{id}/traslado-pdf`, `GET /plantilla-excel` (`Plantilla_Activos_Fijos.xlsx` con desplegables dinámicos de `sucursales`), `POST /importar/preview`, `POST /importar/confirmar` (transacción atómica), `GET /reporte-excel` y `GET /acta-pdf` con bloques de firmas. RBAC estricto (`403` para roles operativos).
    - **Frontend:** Pantalla `/dashboard/finanzas/activos-fijos` (menú lateral Finanzas para `DIRECCION` y `ADMINISTRACION`) con KPIs globales y por sede/almacén, alta individual (Apertura vs. Compra Nueva), descarga de plantilla, carga masiva con vista previa fila por fila, traslados con comprobante PDF, bajas y Acta PDF por sede. Validado con `tests/test_activos_fijos.py`.
18. **Sincronización Final con Tekio (Passkey WebAuthn + Google Creator + Magic Link, Gastos Referencia/Sub-servicios, Control Quincenal/Deudas/PDF Nómina y CORS Preview — `98/98` pytest, `43/43` Next.js):**
    - **Acceso Sin Contraseña para Propietario (`app/rutas/auth_creator.py`, `modelos.py`, `configuracion.py`, `autenticacion.py`):** Tablas idempotentes `usuario_passkeys` y `auth_magic_links`; endpoints WebAuthn (`/api/auth/passkey/*`), Magic Link de 1 solo uso con expiración de 5 min (`/api/auth/magic-link/*`, Resend/SMTP) y protección/auto-desbloqueo para `CREATOR_EMAIL` en Google OAuth. En frontend: `/login` con botón biométrico Passkey + formulario Magic Link, `/login/magic` y gestión de dispositivos en `TarjetaDispositivosPasskey.tsx` dentro de `ModalCambiarClave.tsx`.
    - **Gastos con Referencia y Sub-servicios (`modelos_admin.py`, `administracion.py`):** Columnas idempotentes `referencia_pago` y `subcategoria_servicio` en `facturas_gastos_fiscales`, filtro `subcategoria_servicio` en `GET /api/admin/gastos` y visualización en `/dashboard/administracion`.
    - **Control Quincenal, Bloqueo de Doble Pago, Deudas y PDF en Nómina (`administracion.py`, `PanelNominaPagoRapido.tsx`):** `GET /api/admin/nominas/estado-quincena`, `GET /api/admin/nominas/deudas-empleados`, bloqueo `400` ante intento de doble pago de una quincena ya liquidada al 100%, soporte para `ADELANTO_SUELDO` y descarga directa de recibo PDF desde el pago rápido.
    - **Vercel Preview CORS y Dependencias:** `allow_origin_regex=r"^https://megalaptop[a-z0-9-]*\.vercel\.app$"` en `main.py` y declaración explícita de `httpx`, `google-auth`, `requests` y `webauthn` en `pyproject.toml`. Validado con `tests/test_sync_tekio_passkey_y_nomina.py`.
19. **Panel Integral del Líder Comercial, Cierre Diario Comercial, Ranking Más Vendidos y Demanda Insatisfecha (`101/101` pytest, `45/45` Next.js):**
    - **RBAC y Seguimiento (`seguridad.py`, `taller.py`):** `LIDER_VENTAS` / `LIDER` con visibilidad global de Ventas (sin costos), Garantías y Servicios Técnicos con filtro rápido `grupo_estado=PENDIENTES|ENTREGADAS`, manteniendo bloqueo `403` estricto en tesorería, contabilidad, activos fijos y costos.
    - **Endpoints Comerciales (`app/rutas/lider_comercial.py`):**
      - `GET /api/ventas/lider/comisiones` (filtros por fecha, asesor, sede, equipo y `origen_venta`: `LEAD`, `PASILLO`, `REFERIDO`, `INSTAGRAM`, `WHATSAPP`, `RECOMPRA`, `OTRO`).
      - `GET /api/ventas/lider/cierre-diario`, `/pdf` y `/excel` (Resumen por Asesor + Detalle línea por línea + texto WhatsApp listo para Gerencia).
      - `GET /api/ventas/lider/mas-vendidos` y `/excel` (Ranking por modelo/configuración o producto/SKU, % participación, facturado USD y alerta de stock `AGOTADO`/`BAJO`/`OK`).
    - **Demanda Insatisfecha (`demanda_sin_stock` en `modelos_operaciones.py` y `main.py`):** `POST/GET /api/ventas/demanda-sin-stock`, `GET /reporte`, `/reporte/excel` y `/reporte/pdf`, con normalización automática de producto para agrupar demanda y desglose exacto por medio de contacto (`WHATSAPP`, `INSTAGRAM`, `PASILLO_TIENDA`, etc.).
    - **Frontend:** Pantallas `/dashboard/lider/cierre-diario` (5 pestañas) y `/dashboard/lider/demanda` (formulario ágil de 10s con autocompletado + reporte compras futuras + WhatsApp/PDF/Excel), enlaces en menú lateral y acceso rápido desde Ventas. Validado con `tests/test_panel_lider_y_demanda.py`.
20. **Nómina Quincenal con Prorrateos Automáticos, Días/Horas Extras, Faltas y Comprobante PDF con Firma (`103/103` pytest, `45/45` Next.js):**
    - **Modelo y Migración Segura (`modelos.py`, `modelos_admin.py`, `main.py`):** Columnas `fecha_egreso` (`DATE`) y `horas_jornada_diaria` (`NUMERIC(4,2)`, default `8.00`) en `usuarios`, más tabla `nomina_novedades_quincena` (`dias_base_quincena`, `dias_laborados_prorrateo`, `prorrateo_motivo`, `dias_extras`, `factor_dia_extra`, `horas_extras`, `factor_hora_extra`, `dias_no_trabajados`, montos desglosados, `sueldo_neto_quincena_usd` y `detalle_novedades`).
    - **Cálculo Centralizado (`app/servicios/nomina_calculo.py`):** Función pura `calcular_nomina_quincena(...)` (mes comercial de 30 días, prorrateo automático si `fecha_ingreso` o `fecha_egreso` cae dentro de la quincena, extras con multiplicador editable, faltas y adelantos), integrada en `GET /api/admin/nominas/estado-quincena` (alias `/api/nomina/estado-quincena`) y `POST /api/admin/nominas/pago-rapido` (alias `/api/nomina/pagos`) conservando el bloqueo `400` al cubrir el 100% del neto prorrateado.
    - **Comprobante PDF Actualizado (`GET /api/nomina/pagos/{id}/comprobante-pdf`):** Desglose línea por línea de sueldo base/prorrateo, días extras, horas extras, faltas, adelantos, neto entregado, referencia y bloque de firmas (*Recibido Conforme Empleado* + *Administración / Dirección*).
    - **Frontend:** Calculadora en vivo con `tabular-nums` en `PanelNominaPagoRapido.tsx` y captura de `Fecha de Ingreso`, `Fecha de Egreso` y `Horas Jornada` en `/dashboard/usuarios`. Validado con `tests/test_nomina_prorrateo_y_novedades.py`.
21. **Registro Unificado de Nuevo Ingreso y Modal Ver Ficha Integral del Empleado (`104/104` pytest, `45/45` Next.js):**
    - **Backend (`app/rutas/administracion.py`):** `POST /api/nomina/nuevo-ingreso` (y `/api/admin/nominas/nuevo-ingreso`) para registrar en un solo paso perfil, paquete salarial, cuenta bancaria, fechas y acceso opcional al sistema; y `GET /api/nomina/ficha/{usuario_id}` (y `/api/admin/nominas/ficha/{usuario_id}`) devolviendo ficha 360° (perfil, paquete salarial, estado de quincena actual, historial de pagos con PDF, adelantos/préstamos y ventas recientes).
    - **Frontend:** Componentes `ModalNuevoIngresoPersonal.tsx` y `ModalFichaEmpleado.tsx` integrados en `/dashboard/usuarios` con botones **Nuevo Ingreso Unificado** y **Ver Ficha** en cada colaborador. Validado con `tests/test_nomina_prorrateo_y_novedades.py`.
22. **Doble Escala de Comisiones en Ficha de Empleados + Separación en 4 Módulos Independientes con `ModulePanelLayout` (`106/106` pytest, `54/54` Next.js):**
    - **Doble Escala de Comisiones (`modelos.py`, `main.py`, `esquemas.py`, `usuarios.py`, `administracion.py`, `nomina_calculo.py`):** Columnas idempotentes `comision_pasillo_pct` y `comision_leads_pct` en `usuarios` (con alias `sueldo_base_usd`), motor dinámico `obtener_porcentaje_comision_empleado` en `ventas.py` y `lider_comercial.py` leyendo directamente la ficha del empleado (distinguiendo `PASILLO` vs. `LEAD`/digital), y bloque **Esquema de Remuneración** en `/dashboard/usuarios`, `/dashboard/laboral` y `ModalNuevoIngresoPersonal.tsx`.
    - **4 Módulos Independientes y Layout Unificado (`ModulePanelLayout.tsx`):** Pantallas dedicadas con encabezado uniforme, 4 KPIs (`tabular-nums`), pestañas internas y tablas estandarizadas en `/dashboard/fiscal` (**Gestión Fiscal**), `/dashboard/laboral` (**Gestión Laboral**), `/dashboard/contable` (**Gestión Contable**) y `/dashboard/auditoria` (**Auditoría**), reorganizadas en el menú lateral bajo `Finanzas` con RBAC estricto (`403` para roles operativos). Validado con `tests/test_doble_escala_y_cuatro_modulos.py`.
23. **Aislamiento Estricto de los 4 Módulos Independientes (`/frontend`):**
    - Se eliminaron todos los enlaces, botones y tarjetas cruzadas (`<Link>`) dentro de `/dashboard/fiscal`, `/dashboard/laboral`, `/dashboard/contable` y `/dashboard/auditoria`; la navegación entre estos 4 módulos ocurre exclusivamente desde el Sidebar.
    - Cada módulo renderiza directamente sus propios datos y exportaciones sin mezclar dominios: **Fiscal** (empresa/sedes, tasas BCV/USDT, retenciones IVA/ISLR/IGTF con PDF por comprobante y libros fiscales Excel, desglose fiscal Cashea), **Laboral** (fichas con doble escala, nómina quincenal, deudas y tabla directa de liquidación de comisiones Pasillo vs. Leads), **Contable** (Plan de Cuentas, Libro Diario, Balance General + Estado de Resultados P&L, Activos Fijos `1.2.01` y Saldos de Apertura `3.1.01`) y **Auditoría** (actividad/accesos, auditoría operativa con filtros rápidos por anulaciones/precios/Cashea/sin cargador/traslados y respaldos BD).
    - Refuerzo RBAC en `dashboard/layout.tsx` incluyendo las 4 rutas en la guardia administrativa.
24. **Sincronización Paridad Tekio (Dic 2026) — Efectivo Tienda, Edición/Borrado en Auditoría Semanal y Libro Detallado de Bancos y Cajas:**
    - **Fix Saldo Negativo / Traslados Duplicados en Efectivo Tienda (`cierre_diario.py` + `main.py`):** Al confirmar recepción de caja de un cierre (`POST /api/cierre-diario/{cierre_id}/recibir-caja`), se valida el saldo disponible real en la caja origen antes de generar `TRASLADO_CAJA_ADMIN` (evitando saldos negativos o duplicaciones si el efectivo ya había entrado directo a Administración), acompañado de saneamiento idempotente en `ciclo_vida` (`main.py`).
    - **Editar y Quitar Seriales Mal Tipeados en Auditoría Semanal (`auditoria_inventario.py` + `auditoria-inventario/page.tsx`):** Nuevos endpoints `PATCH /api/logistica/auditoria-inventario/{auditoria_id}/detalles/{detalle_id}` (con fusión automática contra inventario esperado y opción `corregir_en_inventario`) y `DELETE /api/logistica/auditoria-inventario/{auditoria_id}/detalles/{detalle_id}` (eliminar sobrante o reiniciar conteo a `PENDIENTE`), con botones **Editar** y **Quitar/Limpiar** + modal de corrección en frontend.
    - **Libro Detallado de Bancos y Cajas en Tesorería (`operaciones_rapidas.py` + `PanelLibroBancosCajas.tsx` + `tesoreria/page.tsx`):** Nuevo endpoint `GET /api/finanzas/tesoreria/libro-movimientos` con saldos reales por cuenta líquida, entradas/salidas enriquecidas (cliente/proveedor, nro. venta, asesor, sede, categoría, referencia, tasas, conciliación, nota), buscador inteligente, filtros y modal de detalle completo integrado en `/dashboard/finanzas/tesoreria`. Validado con `tests/test_sync_tekio_auditoria_y_libro.py`.
25. **Paridad Total Tekio + Módulos Operativos MegaLaptop (Dic 2026 — Integridad 100%, Balance `$0.00`):**
    - **Escáner QR Móvil → Windows y Etiquetas Térmicas `50×30mm` (NIIMBOT) + Carta:** Tabla `escaner_sesiones`, `escaner_etiquetas.py`, `etiquetas_pdf.py` (URL `https://megalaptop-web.vercel.app/escaner?serial=...`), acceso directo **Abrir Escáner** en barra superior y menú lateral, escucha global en **Nueva Venta**, **Inventario**, **Recepción**, **Preparaciones** y **Trazabilidad**, y `PATCH /api/inventario/equipos/{id_o_serial}/ficha-tecnica` con `especificaciones_verificadas`, `serial_provisional` (`PROV-...` reemplazable con auditoría) y tabla `compra_recepcion_unidades`.
    - **Cementerio de Componentes Dañados + Recepciones GT/ST en Casos + Cargador Rápido:** Tabla `componentes_danados`, `componentes_danados.py`, `PanelComponentesDanados.tsx` en Inventario y Preparaciones; Recepciones GT/ST integradas directamente en `/dashboard/taller/casos`; selector directo de Cargador en `ModalFichaPreparacion.tsx`.
    - **Reestructuración por Estantes — Almacén Cristal:** Columna idempotente `equipos.estante_ubicacion`, `estantes_cristal.py` (`GET /plantilla-estantes`, `POST /estantes/validar` dry-run, `POST /estantes/aplicar` atómico con respaldo JSON y trazabilidad), `ModalEstantesCristal.tsx`, columna/filtro/ordenamiento por Estante en Inventario y badge en Trazabilidad (`tests/test_estantes_cristal.py`).
    - **Cuentas por Pagar (Consignaciones y Proveedores) con Abonos Parciales + Apertura `01/12/2026`:** `GET /api/admin/cxp`, `POST /api/admin/cxp/consignaciones/abonar`, `PanelCuentasPorPagar.tsx`, sincronización automática en Balance General (`2.1.01`, `2.1.03`) y Panel Dirección, y ajuste controlado de saldos iniciales `01/12/2026`, CxC/CxP y 4 días pendientes de Ariadna (`NOM-PEND-NOV26-ARIADNA`).
    - **Reporte WhatsApp de Ventas Avanzado:** Promo/Regular en USD y Bs, `% de Recargo`, **Descuento + Autorizado por** obligatorio (`422` si falta), Tasa BCV + Tasa USDT/Paralelo y bloque comparativo **Cashea** (Promo vs. Regular, `% de Inicial`, N° de Orden y base cobrada en caja), validado con `tests/test_whatsapp_descuento_cashea.py`.
    - **Regla Permanente de Comisión de Preparación (`$1.00`/equipo → Técnico Activo Jorvys):** Tanto las preparaciones individuales (`taller.py`) como la carga masiva (`preparacion_masiva.py`) garantizan `pago_tecnico_usd >= $1.00` (estándar `$1.00`) acreditado al técnico activo (`Jorvys`, `rol=TECNICO`), incluso cuando la preparación la registra otro rol o sin nombre de técnico. Regularización idempotente de las 26 preparaciones de diciembre vía `POST /api/apertura/regularizar-comisiones-jorvys-dic-2026`.
    - **Codificación y Etiquetas QR/Code128 por SKU (Componentes y Accesorios) + Escaneo Universal + Modos `Recepción`/`Final` + Blindaje de Modelo:** Nuevo endpoint `GET /api/inventario/articulos/{id_o_sku}/etiqueta-pdf?formato=termica|carta&copias=1..100` (`generar_etiquetas_articulos_pdf`), escaneo universal `?serial=` y `?sku=` (`tipo_item="ARTICULO"` en POS, Inventario, `/escaner` y auto-llenado global en `EscanerGlobalTopbar.tsx`), etiquetas de equipos en 2 modos (`tipo=recepcion|final` con franja `CPU | RAM | Disco`) y blindaje `confirmar_cambio_modelo` en ficha técnica (`tests/test_etiquetas_sku_y_modos.py`).
