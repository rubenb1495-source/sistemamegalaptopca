# Arquitectura Técnica — `megalaptop-admin`

## 1. Arquitectura General
Clon arquitectónico 1:1 de `alfa-admin` (con mejoras de `tekio-admin`), estructurado en dos servicios desplegados en **Vercel** conectados a **Neon PostgreSQL**:

- **Frontend (`frontend/`):** **Next.js + TypeScript** (UI 100% en español, consumo de API REST, manejo estandarizado de errores `HTTP 422`, generación/descarga de PDFs).
- **Backend (`backend/`):** **Python + FastAPI + SQLAlchemy** (API REST modular por dominio, validación Pydantic con errores `HTTP 422`, transacciones ACID, generación de PDFs y migraciones idempotentes).
- **Base de Datos:** **Neon PostgreSQL** (producción y entornos de simulación `[SIM-MEGALAPTOP]`).

---

## 2. Estructura Propuesta del Repositorio
```text
megalaptop-admin/
├── docs/
│   ├── CONTEXT.md              # Fuente de verdad del proyecto
│   ├── MODULES.md              # Catálogo funcional por módulo
│   ├── ARCHITECTURE.md         # Arquitectura técnica y modelo de datos
│   └── ROADMAP.md              # Plan de fases, simulación y despliegue
├── backend/
│   ├── app/
│   │   ├── main.py             # Entrada FastAPI, CORS, handlers HTTP 422
│   │   ├── core/               # Config, DB session (SQLAlchemy), JWT/auth, seguridad
│   │   ├── models/             # Modelos ORM SQLAlchemy
│   │   ├── schemas/            # Esquemas Pydantic (request/response)
│   │   ├── routers/            # Endpoints por módulo
│   │   │   ├── auth.py         # Login username, 5 intentos, clave temporal, last_login
│   │   │   ├── staff.py        # Personal (con/sin acceso) y comisiones
│   │   │   ├── inventory.py    # Productos, SKUs, stock por sede, carga masiva, transferencias
│   │   │   ├── purchasing.py   # Proveedores, despachos DESP-XXXX, CxP, carga inicial C-XXXX
│   │   │   ├── sales.py        # POS, tasas BCV/USDT, Cashea y conciliación
│   │   │   ├── service.py      # Servicio técnico, garantías y comprobantes PDF
│   │   │   ├── treasury.py     # Instrumentos financieros, saldos, cierres diarios/consolidado
│   │   │   ├── accounting.py   # Partida doble, P&L y resumen WhatsApp
│   │   │   └── dashboard.py    # Dashboard de Dirección y alertas
│   │   ├── services/           # Lógica de negocio transaccional y generadores PDF
│   │   └── migrations/         # Migraciones idempotentes para Neon PostgreSQL
│   ├── scripts/
│   │   ├── sim_megalaptop.py   # Suite de simulación [SIM-MEGALAPTOP] y regresión
│   │   └── reset_zero.py       # Script de reset a cero previo a producción
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── app/                # Rutas Next.js (login, dashboard, pos, inventario, compras, etc.)
│   │   ├── components/         # Componentes UI, formularios, modales y tablas
│   │   ├── lib/                # Cliente HTTP, parser de errores 422, formateadores
│   │   └── types/              # Tipos TypeScript alineados con Pydantic
│   └── package.json
└── README.md
```

---

## 3. Entidades Core en Neon PostgreSQL
- **Seguridad y Personal:** `branches` (Free Market, Gran Bazar), `users` (`username`, `failed_login_attempts`, `locked_until`, `must_change_password`, `last_login`, `role`), `staff_members` (soporta personal sin acceso al sistema).
- **Inventario:** `products` (SKU según convención Equipos / `CO-` / `AC-`), `branch_stock` (stock y costo unitario por sede), `inventory_movements`, `stock_transfers`.
- **Compras y CxP:** `suppliers`, `purchases` (`C-XXXX`, flag *"Pagada antes del sistema"*), `supplier_dispatches` (`DESP-XXXX`, plazo crédito 30 días), `accounts_payable`, `supplier_payments`.
- **Ventas, Tasas y Cashea:** `exchange_rates` (tasa BCV diaria + brecha BCV–USDT 10%–12%), `sales`, `sale_items`, `cashea_plans` / `cashea_reconciliations` (cuotas, fees separados y detección de duplicados).
- **Comisiones:** `commission_rules`, `commission_entries`, `commission_payouts`.
- **Servicio Técnico y Garantías:** `warranty_tickets`, `service_orders`, `service_events`.
- **Tesorería y Contabilidad:** `financial_instruments`, `instrument_movements`, `daily_closings` (por sede y consolidado), `accounts`, `journal_entries`, `journal_lines`.

---

## 4. Convenciones Técnicas Clave
- **Migraciones Idempotentes:** Todo script de migración debe poder re-ejecutarse sin fallos (`IF NOT EXISTS`, constraints verificados).
- **Errores HTTP 422:** Validaciones de negocio y esquema retornan estructura uniforme de campo + mensaje en español para renderizado directo en Next.js.
- **Precisión Monetaria:** Uso estricto de `NUMERIC(18, 4)` / `Decimal` en Python y PostgreSQL (USD y VES).
- **Aislamiento de Simulación:** Toda data de prueba se etiqueta con `[SIM-MEGALAPTOP]` para garantizar verificación completa y limpieza segura con reset a cero antes del despliegue final.
