# Hoja de Ruta (Roadmap) — `megalaptop-admin`

Flujo de trabajo oficial:
**`SPEC` → Implementación en Antigravity → Simulación `[SIM-MEGALAPTOP]` / Regresión → Reset a cero → Despliegue en Vercel.**

---

## Fase 0: Definición `SPEC` y Base del Proyecto
- [x] Consolidar `CONTEXT.md` oficial de **MegaLaptop C.A.**
- [ ] Recopilar pendientes mínimos de producción:
  - Identidad visual (color principal, logotipo y marca de agua para UI y PDFs).
  - Lista exacta de instrumentos financieros de MegaLaptop C.A.
  - Credenciales de GitHub, Vercel y Neon PostgreSQL.
- [ ] Inicializar estructura base (`backend/` FastAPI + SQLAlchemy + migraciones idempotentes y `frontend/` Next.js + TypeScript) y sembrar las 2 sedes (**MegaLaptop Free Market** y **MegaLaptop Gran Bazar**).

## Fase 1: Seguridad, Personal y Comisiones
- [ ] Autenticación por `username`, bloqueo tras 5 intentos fallidos, cambio obligatorio de clave temporal y registro `last_login`.
- [ ] Roles (`Director`, `Administrador`, `Líder Comercial`, `Asesor`, `Técnico`) y soporte para personal sin acceso al sistema.
- [ ] Motor de comisiones (esquema `alfa-admin`), reportes y liquidación de pagos.

## Fase 2: Inventario Multi-Sede, Compras y CxP
- [ ] Catálogo de productos con convención de SKUs (Equipos, `CO-`, `AC-`), stock y costo unitario por sede.
- [ ] Carga masiva de inventario y migración desde la hoja *MegaLaptop Sistema Administrativo* (`C-XXXX` *"Pagada antes del sistema"* + CxP activas).
- [ ] Transferencias trazables entre **Free Market** y **Gran Bazar**.
- [ ] Proveedores nacionales a crédito (ej. **Alfa**, `DESP-XXXX`, 30 días) y gestión de CxP.

## Fase 3: Ventas (POS), Tasas, Cashea y Servicio Técnico
- [ ] POS multi-sede con tasa BCV diaria y regla de recargo matutino sobre brecha BCV–USDT (10%–12%).
- [ ] Módulo **Cashea** (cuotas, separación de fees/comisiones y detección de duplicados en conciliación).
- [ ] Validación estandarizada **HTTP 422** end-to-end.
- [ ] Formularios de **Garantía** y **Servicio Técnico** con generación de comprobantes **PDF** de MegaLaptop C.A.

## Fase 4: Cierres Diarios, Contabilidad y Dashboard de Dirección
- [ ] Panel de saldos y movimientos por instrumento financiero.
- [ ] Cierres diarios por tienda (**Free Market** y **Gran Bazar**) y cierre general consolidado.
- [ ] Contabilidad de partida doble, P&L con resumen para WhatsApp y Dashboard de Dirección con alertas.

## Fase 5: Simulación `[SIM-MEGALAPTOP]`, Reset a Cero y Despliegue
- [ ] Ejecutar simulación integral `[SIM-MEGALAPTOP]` y pruebas de regresión sobre todos los módulos.
- [ ] Ejecutar script de **reset a cero** y cargar inventario inicial real.
- [ ] Desplegar frontend y backend en **Vercel** conectados a **Neon PostgreSQL** en producción.
