const PALABRAS_CONECTORAS = new Set([
  "DE",
  "DEL",
  "LA",
  "EL",
  "LOS",
  "LAS",
  "PARA",
  "CON",
  "EN",
  "Y",
  "UN",
  "UNA",
  "POR",
]);

const MAPA_PREFIJOS: Record<string, string> = {
  RAM: "RAM",
  MEMORIA: "RAM",
  MEMORIAS: "RAM",
  SSD: "SSD",
  HDD: "HDD",
  DISCO: "SSD",
  DISCOS: "SSD",
  ALMACENAMIENTO: "SSD",
  CARG: "CARG",
  CARGADOR: "CARG",
  CARGADORES: "CARG",
  BAT: "BAT",
  BATERIA: "BAT",
  BATERIAS: "BAT",
  ACC: "ACC",
  ACCESORIO: "ACC",
  ACCESORIOS: "ACC",
  REP: "REP",
  REPUESTO: "REP",
  REPUESTOS: "REP",
  PANT: "PANT",
  PANTALLA: "PANT",
  PANTALLAS: "PANT",
  TEC: "TEC",
  TECLADO: "TEC",
  TECLADOS: "TEC",
  CABLE: "CABLE",
  CABLES: "CABLE",
  MOUSE: "MOUSE",
  FUNDA: "FUNDA",
  FUNDAS: "FUNDA",
};

const SINONIMOS_PREFIJO: Record<string, Set<string>> = {
  RAM: new Set(["RAM", "MEMORIA", "MEMORIAS"]),
  SSD: new Set(["SSD", "DISCO", "DISCOS"]),
  HDD: new Set(["HDD", "DISCO", "DISCOS"]),
  CARG: new Set(["CARG", "CARGADOR", "CARGADORES"]),
  BAT: new Set(["BAT", "BATERIA", "BATERIAS"]),
  ACC: new Set(["ACC", "ACCESORIO", "ACCESORIOS"]),
  REP: new Set(["REP", "REPUESTO", "REPUESTOS"]),
  PANT: new Set(["PANT", "PANTALLA", "PANTALLAS"]),
  TEC: new Set(["TEC", "TECLADO", "TECLADOS"]),
};

const CATEGORIAS_GENERICAS = new Set([
  "GENERAL",
  "COMPONENTE",
  "COMPONENTES",
  "OTRO",
  "OTROS",
  "SIN",
]);

function limpiarTokens(texto: string): string[] {
  const sinTildes = (texto || "")
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toUpperCase()
    .replace(/[^A-Z0-9]+/g, " ")
    .trim();
  if (!sinTildes) return [];
  return sinTildes
    .split(/\s+/)
    .filter((t) => t && !PALABRAS_CONECTORAS.has(t));
}

export function generarSkuLocalDesdeDescripcion(
  descripcion: string,
  categoria?: string | null,
  maxLen = 28
): string {
  const tokens = limpiarTokens(descripcion);
  if (tokens.length === 0) return "";

  let prefijo: string | null = null;
  if (categoria && categoria.trim()) {
    const catTokens = limpiarTokens(categoria);
    for (const tok of catTokens) {
      if (MAPA_PREFIJOS[tok]) {
        prefijo = MAPA_PREFIJOS[tok];
        break;
      }
    }
    if (!prefijo && catTokens.length > 0 && !CATEGORIAS_GENERICAS.has(catTokens[0])) {
      prefijo = catTokens[0].slice(0, 6);
    }
  }
  if (!prefijo && tokens.length > 0 && MAPA_PREFIJOS[tokens[0]]) {
    prefijo = MAPA_PREFIJOS[tokens[0]];
  }

  let finales: string[];
  if (prefijo) {
    const sinonimos = SINONIMOS_PREFIJO[prefijo] || new Set([prefijo]);
    while (tokens.length > 0 && sinonimos.has(tokens[0])) {
      tokens.shift();
    }
    finales = [prefijo, ...tokens];
  } else {
    finales = tokens;
  }

  let base = finales.join("-").replace(/-{2,}/g, "-").replace(/^-|-$/g, "");
  if (base.length > maxLen) {
    base = base.slice(0, maxLen).replace(/-+$/g, "");
  }
  return base;
}
