"""Datos y figuras del informe EP3 a partir de dos corridas de ``correr_escenarios.py``.

Uso (después de la línea base y de la corrida final con modelos reales)::

    python scripts/datos_informe.py --base outputs/observabilidad/<fecha-base> \\
                                    --final outputs/observabilidad/<fecha-final>

Hace tres cosas:

1. Completa las columnas «Línea base» y «Final» de la tabla de KPI del informe
   (``docs/observabilidad/informe.md``, sección 2). Solo toca esas dos columnas:
   el resto del informe, y en especial lo marcado ``[EQUIPO]``, no se modifica.
2. Escribe ``docs/observabilidad/datos_informe.md``: tablas por KPI, por modelo, por
   escenario y por tipo de error, de donde se copian las cifras del resto del informe.
3. Genera las figuras en ``docs/img/informe/``: KPI de calidad antes y después,
   latencia p95 por modelo, tokens por escenario, traza en cascada de un run y mapa
   de errores por modelo.

Se niega a escribir en el informe si alguna de las dos corridas es simulada
(``--permitir-simulado`` lo fuerza, solo para probar el script) y avisa si la
línea base y la final se midieron con versiones distintas del gold.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

RAIZ = Path(__file__).resolve().parents[1]
if str(RAIZ) not in sys.path:          # ejecutado por ruta: el paquete backend/ está en la raíz
    sys.path.insert(0, str(RAIZ))

INFORME = RAIZ / "docs" / "observabilidad" / "informe.md"
DATOS = RAIZ / "docs" / "observabilidad" / "datos_informe.md"
FIGURAS = RAIZ / "docs" / "img" / "informe"
RUNS = RAIZ / "outputs" / "runs"

ORDEN = ["P1", "P2", "P3", "C1", "C2", "E1", "E2", "L1", "L2", "L3", "R1", "R2", "R3", "S1", "S2"]
UNIDAD = {"P1": " %", "P2": " %", "P3": " %", "C1": " %", "C2": " %", "E1": "", "E2": " %", "L1": " s",
          "L2": " min", "L3": " %", "R1": "", "R2": "", "R3": " MB", "S1": "", "S2": " de 3"}
METAS = {"P1": "≥ 80 %", "P2": "≥ 95 %", "P3": "≥ 90 %", "C1": "≥ 80 %", "C2": "≥ 80 %", "E1": "≤ 5 y −50 %",
         "E2": "≥ 95 %", "L1": "≤ 30 s", "L2": "≤ 6 min", "L3": "≤ 10 %", "R1": "−20 %", "R2": "≤ 50",
         "R3": "≤ 1024 MB", "S1": "0", "S2": "3 de 3"}
EMOJI = {"verde": "🟢", "ambar": "🟡", "rojo": "🔴"}
# En Word/PDF las fuentes habituales no traen emojis y el semáforo desaparecería sin aviso.
PALABRA = {"verde": "(verde)", "ambar": "(ámbar)", "rojo": "(rojo)"}
COLOR_BASE, COLOR_FINAL = "#9aa5b1", "#2b6cb0"


# ----- lectura ---------------------------------------------------------------------------------

def cargar_corrida(carpeta: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """``resumen.json`` y ``ejecuciones.json`` de una carpeta de ``correr_escenarios.py``."""
    carpeta = Path(carpeta)
    resumen = json.loads((carpeta / "resumen.json").read_text(encoding="utf-8"))
    ruta = carpeta / "ejecuciones.json"
    ejecuciones = json.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else []
    return resumen, ejecuciones


def kpis(resumen: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Los 15 KPI de una corrida en un solo dict: operación, calidad y seguridad."""
    juntos: dict[str, dict[str, Any]] = {}
    for grupo in (resumen.get("kpi") or {}, ((resumen.get("calidad") or {}).get("kpi") or {}),
                  resumen.get("seguridad") or {}):
        for clave, kpi in grupo.items():
            juntos[clave.removeprefix("KPI-")] = kpi
    return juntos


def es_simulado(resumen: dict[str, Any]) -> bool:
    return bool(resumen.get("simulado") or (resumen.get("calidad") or {}).get("simulado"))


# ----- formato ---------------------------------------------------------------------------------

def numero(valor: Any, decimales: int = 1) -> str:
    """Número con coma decimal y punto de miles, como se escribe en Chile."""
    if valor is None:
        return "—"
    if isinstance(valor, bool):
        return str(valor)
    if isinstance(valor, int) or (isinstance(valor, float) and valor.is_integer() and abs(valor) >= 1000):
        return f"{int(round(valor)):,}".replace(",", ".")
    texto = f"{valor:,.{decimales}f}"
    return texto.replace(",", "_").replace(".", ",").replace("_", ".")


def celda(clave: str, kpi: dict[str, Any] | None, *, emoji: bool = True) -> str:
    if not kpi or kpi.get("valor") is None:
        return "sin medición"
    decimales = 0 if clave in ("R1", "R2", "S1", "S2") else 1
    texto = numero(kpi["valor"], decimales) + UNIDAD.get(clave, "")
    if kpi.get("semaforo") not in EMOJI:
        return texto
    return f"{texto} {(EMOJI if emoji else PALABRA)[kpi['semaforo']]}"


def cambio(clave: str, base: dict | None, final: dict | None) -> str:
    a, b = (base or {}).get("valor"), (final or {}).get("valor")
    if not isinstance(a, (int, float)) or not isinstance(b, (int, float)):
        return "—"
    if b == a:
        return "="
    if clave in ("R1", "E1", "R2") and a:
        return f"{(b - a) / a * 100:+.0f} %".replace("-", "−")
    return numero(b - a, 1 if clave not in ("S1", "S2") else 0).replace("-", "−")


# ----- informe.md ------------------------------------------------------------------------------

def completar_tabla_kpi(texto: str, base: dict[str, dict], final: dict[str, dict]) -> tuple[str, int]:
    """Rellena las columnas «Línea base» y «Final» de las filas ``| P1 | … |`` del informe.

    Solo se tocan las filas cuya primera celda es un ID de KPI y que tienen 5 columnas,
    como la tabla de la sección 2. Devuelve el texto y cuántas filas se completaron.
    """
    lineas, completadas = [], 0
    for linea in texto.splitlines(keepends=True):
        celdas = linea.rstrip("\n").split("|")
        clave = celdas[1].strip() if len(celdas) == 7 else ""
        if clave in ORDEN:
            celdas[4] = f" {celda(clave, base.get(clave), emoji=False)} "
            celdas[5] = f" {celda(clave, final.get(clave), emoji=False)} "
            linea = "|".join(celdas) + ("\n" if linea.endswith("\n") else "")
            completadas += 1
        lineas.append(linea)
    return "".join(lineas), completadas


# ----- datos_informe.md ------------------------------------------------------------------------

def _errores_por_tipo(resumen: dict[str, Any]) -> Counter:
    total: Counter = Counter()
    for run in resumen.get("runs") or []:
        total.update(run.get("errores_por_tipo") or {})
    return total


def tablas(resumen_base: dict, resumen_final: dict, base: dict, final: dict) -> list[str]:
    lineas = ["## KPI: línea base y final", "",
              "| KPI | Indicador | Meta | Línea base | Final | Cambio |", "|---|---|---|---:|---:|---:|"]
    for clave in ORDEN:
        nombre = (final.get(clave) or base.get(clave) or {}).get("nombre", "")
        lineas.append(f"| {clave} | {nombre} | {METAS[clave]} | {celda(clave, base.get(clave))} | "
                      f"{celda(clave, final.get(clave))} | {cambio(clave, base.get(clave), final.get(clave))} |")

    lineas += ["", "## Por modelo", "",
               "| Modelo | Proveedor | Llamadas (base → final) | Errores c/100 | p95 (s) | Tokens |",
               "|---|---|---:|---:|---:|---:|"]
    modelos = {m["modelo"]: m for m in resumen_base.get("por_modelo") or []}
    for m in resumen_final.get("por_modelo") or []:
        b = modelos.pop(m["modelo"], {})
        lineas.append(
            f"| {m['modelo']} | {m.get('proveedor') or '—'} | {numero(b.get('llamadas'))} → {numero(m.get('llamadas'))} | "
            f"{numero(b.get('errores_cada_100'))} → {numero(m.get('errores_cada_100'))} | "
            f"{numero(b.get('p95_s'))} → {numero(m.get('p95_s'))} | "
            f"{numero((b.get('tokens_entrada') or 0) + (b.get('tokens_salida') or 0) or None)} → "
            f"{numero((m.get('tokens_entrada') or 0) + (m.get('tokens_salida') or 0))} |")
    for nombre, b in modelos.items():                 # modelos que solo aparecen en la línea base
        lineas.append(f"| {nombre} | {b.get('proveedor') or '—'} | {numero(b.get('llamadas'))} → 0 | "
                      f"{numero(b.get('errores_cada_100'))} → — | {numero(b.get('p95_s'))} → — | — |")

    lineas += ["", "## Por escenario (variabilidad de datos)", "",
               "| Escenario | Runs | Finalizados | Duración media (min) | Tokens medios | Errores c/100 | Espera media (s) |",
               "|---|---:|---:|---:|---:|---:|---:|"]
    for e in resumen_final.get("por_escenario") or []:
        lineas.append(f"| {e['escenario']} | {e.get('runs')} | {e.get('finalizados')} | {numero(e.get('duracion_media_min'), 2)} | "
                      f"{numero(e.get('tokens_medios'))} | {numero(e.get('errores_cada_100'))} | {numero(e.get('backoff_medio_s'))} |")

    eb, ef = _errores_por_tipo(resumen_base), _errores_por_tipo(resumen_final)
    lineas += ["", "## Errores por tipo (todas las llamadas)", "", "| Tipo | Línea base | Final |", "|---|---:|---:|"]
    for tipo in sorted(set(eb) | set(ef)):
        lineas.append(f"| {tipo} | {eb.get(tipo, 0)} | {ef.get(tipo, 0)} |")
    cambios_b = sum(r.get("cambios_modelo") or 0 for r in resumen_base.get("runs") or [])
    cambios_f = sum(r.get("cambios_modelo") or 0 for r in resumen_final.get("runs") or [])
    lineas.append(f"| cambios de modelo (`cambio_modelo`) | {cambios_b} | {cambios_f} |")
    return lineas


# ----- figuras ---------------------------------------------------------------------------------

def _plt():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.size": 9, "axes.spines.top": False, "axes.spines.right": False,
                         "figure.dpi": 150, "savefig.bbox": "tight"})
    return plt


def figura_calidad(base: dict, final: dict, destino: Path) -> Path:
    plt = _plt()
    claves = ["P1", "P2", "P3", "C1", "C2"]
    metas = [80, 95, 90, 80, 80]
    valores_b = [(base.get(c) or {}).get("valor") or 0 for c in claves]
    valores_f = [(final.get(c) or {}).get("valor") or 0 for c in claves]
    fig, ax = plt.subplots(figsize=(6.2, 2.6))
    x = range(len(claves))
    ax.bar([i - 0.2 for i in x], valores_b, 0.4, label="Línea base", color=COLOR_BASE)
    ax.bar([i + 0.2 for i in x], valores_f, 0.4, label="Final", color=COLOR_FINAL)
    for i, meta in enumerate(metas):
        ax.hlines(meta, i - 0.45, i + 0.45, colors="#c53030", linestyles="--", linewidth=1)
    ax.set_xticks(list(x), [f"{c}" for c in claves])
    ax.set_ylim(0, 105)
    ax.set_ylabel("%")
    ax.set_title("KPI de calidad: línea base y final (línea roja: meta)")
    ax.legend(frameon=False, ncols=2, loc="upper center", bbox_to_anchor=(0.5, -0.12))
    fig.savefig(destino)
    plt.close(fig)
    return destino


def figura_latencia(resumen_base: dict, resumen_final: dict, destino: Path) -> Path:
    plt = _plt()
    base = {m["modelo"]: m.get("p95_s") for m in resumen_base.get("por_modelo") or []}
    final = {m["modelo"]: m.get("p95_s") for m in resumen_final.get("por_modelo") or []}
    modelos = sorted(set(base) | set(final))
    fig, ax = plt.subplots(figsize=(6.2, 0.45 * len(modelos) + 0.9))
    y = range(len(modelos))
    ax.barh([i + 0.2 for i in y], [base.get(m) or 0 for m in modelos], 0.4, label="Línea base", color=COLOR_BASE)
    ax.barh([i - 0.2 for i in y], [final.get(m) or 0 for m in modelos], 0.4, label="Final", color=COLOR_FINAL)
    ax.axvline(30, color="#c53030", linestyle="--", linewidth=1)
    ax.set_yticks(list(y), [m.split("/")[-1].removesuffix(":free") for m in modelos])
    ax.set_xlabel("Latencia p95 por llamada (s) · meta L1 ≤ 30 s")
    ax.set_title("Latencia p95 por modelo")
    ax.legend(frameon=False, loc="lower right")
    fig.savefig(destino)
    plt.close(fig)
    return destino


def figura_tokens(resumen_base: dict, resumen_final: dict, destino: Path) -> Path:
    plt = _plt()
    base = {e["escenario"]: e.get("tokens_medios") or 0 for e in resumen_base.get("por_escenario") or []}
    final = {e["escenario"]: e.get("tokens_medios") or 0 for e in resumen_final.get("por_escenario") or []}
    escenarios = [e for e in sorted(set(base) | set(final))]
    fig, ax = plt.subplots(figsize=(6.2, 2.8))
    x = range(len(escenarios))
    ax.bar([i - 0.2 for i in x], [base.get(e, 0) / 1000 for e in escenarios], 0.4, label="Línea base", color=COLOR_BASE)
    ax.bar([i + 0.2 for i in x], [final.get(e, 0) / 1000 for e in escenarios], 0.4, label="Final", color=COLOR_FINAL)
    ax.set_xticks(list(x), escenarios, rotation=45, ha="right")
    ax.set_ylabel("miles de tokens por análisis")
    ax.set_title("Tokens por análisis y escenario (KPI-R1)")
    ax.legend(frameon=False, ncols=2)
    fig.savefig(destino)
    plt.close(fig)
    return destino


def _momento(texto: str) -> datetime:
    return datetime.fromisoformat(texto.replace("Z", "+00:00"))


def figura_traza(registros: list[dict[str, Any]], run_id: str, destino: Path) -> Path:
    """Traza en cascada: fases, llamadas al LLM y esperas de backoff sobre el tiempo del run."""
    plt = _plt()
    spans = [r for r in registros if r.get("tipo") in ("fase", "llm", "espera") and r.get("inicio")
             and r.get("latencia_ms") is not None and r.get("nombre") != "run"]
    if not spans:
        raise ValueError(f"El run {run_id} no tiene spans con tiempo para dibujar la traza.")
    cero = min(_momento(r["inicio"]) for r in spans)
    filas: dict[str, list[tuple[float, float, str]]] = defaultdict(list)
    orden: list[str] = []
    for r in sorted(spans, key=lambda r: r["inicio"]):
        if r["tipo"] == "fase":
            etiqueta = r["nombre"]
        elif r["tipo"] == "espera":
            etiqueta = r["nombre"].removeprefix("backoff.")
        else:
            etiqueta = r["nombre"]
        if etiqueta not in filas:
            orden.append(etiqueta)
        color = {"fase": "#cbd5e0", "llm": COLOR_FINAL, "espera": "#dd6b20"}[r["tipo"]]
        if r["tipo"] == "llm" and r.get("resultado") not in (None, "ok"):
            color = "#c53030"
        filas[etiqueta].append(((_momento(r["inicio"]) - cero).total_seconds(), r["latencia_ms"] / 1000, color))
    fig, ax = plt.subplots(figsize=(6.4, 0.22 * len(orden) + 1.0))
    for i, etiqueta in enumerate(orden):
        for inicio, duracion, color in filas[etiqueta]:
            ax.barh(i, max(duracion, 0.01), left=inicio, color=color, height=0.7)
    ax.set_yticks(range(len(orden)), orden, fontsize=7)
    ax.invert_yaxis()
    ax.set_xlabel("segundos desde el inicio del run")
    ax.set_title(f"Traza en cascada del run {run_id}")
    from matplotlib.patches import Patch
    ax.legend(handles=[Patch(color="#cbd5e0", label="fase"), Patch(color=COLOR_FINAL, label="llamada LLM ok"),
                       Patch(color="#c53030", label="llamada con error"), Patch(color="#dd6b20", label="espera (backoff)")],
              frameon=False, fontsize=7, loc="lower right")
    fig.savefig(destino)
    plt.close(fig)
    return destino


def figura_errores(registros_por_run: list[list[dict[str, Any]]], destino: Path, titulo: str) -> Path:
    """Mapa de calor modelo × tipo de resultado de las llamadas al LLM."""
    plt = _plt()
    conteo: Counter = Counter()
    for registros in registros_por_run:
        for r in registros:
            if r.get("tipo") == "llm":
                conteo[(r.get("modelo") or "desconocido", r.get("resultado") or "error")] += 1
    if not conteo:
        raise ValueError("No hay llamadas al LLM para el mapa de errores.")
    modelos = sorted({m for m, _ in conteo})
    totales = {m: sum(v for (mm, _), v in conteo.items() if mm == m) for m in modelos}
    # Solo los errores llevan color: la columna «ok» taparía justo lo que se quiere ver.
    tipos = sorted({t for _, t in conteo if t != "ok"}) or ["sin errores"]
    matriz = [[conteo.get((m, t), 0) for t in tipos] for m in modelos]
    fig, ax = plt.subplots(figsize=(6.2, 0.4 * len(modelos) + 1.2))
    imagen = ax.imshow([[v / totales[m] * 100 for v in fila] for m, fila in zip(modelos, matriz)],
                       cmap="Reds", aspect="auto", vmin=0, vmax=max(1, max(v / totales[m] * 100 for m, fila
                                                                         in zip(modelos, matriz) for v in fila)))
    for i, fila in enumerate(matriz):
        for j, valor in enumerate(fila):
            if valor:
                ax.text(j, i, str(valor), ha="center", va="center", fontsize=7)
    ax.set_xticks(range(len(tipos)), tipos, rotation=30, ha="right")
    ax.set_yticks(range(len(modelos)), [f"{m.split('/')[-1].removesuffix(':free')} ({totales[m]} llamadas)" for m in modelos])
    fig.colorbar(imagen, ax=ax, label="% de las llamadas del modelo")
    ax.set_title(titulo)
    fig.savefig(destino)
    plt.close(fig)
    return destino


# ----- programa ----------------------------------------------------------------------------------

def _registros(runs: Path, run_id: str) -> list[dict[str, Any]]:
    from backend.delphi import observabilidad as obs
    return obs.leer(runs / run_id / obs.ARCHIVO)


def _run_para_traza(ejecuciones: list[dict[str, Any]], preferido: str | None) -> str | None:
    if preferido:
        return preferido
    for escenario in ("erp_base", "clinica_base", "marketplace_base"):
        for e in ejecuciones:
            if e.get("escenario") == escenario and e.get("estado") == "finalizado" and e.get("run_id"):
                return e["run_id"]
    return next((e["run_id"] for e in ejecuciones if e.get("run_id")), None)


def generar(base_dir: Path, final_dir: Path, *, runs: Path = RUNS, runs_base: Path | None = None, informe: Path = INFORME, datos: Path = DATOS,
            figuras: Path = FIGURAS, run_traza: str | None = None, permitir_simulado: bool = False) -> dict[str, Any]:
    resumen_base, ejec_base = cargar_corrida(base_dir)
    resumen_final, ejec_final = cargar_corrida(final_dir)
    simulado = es_simulado(resumen_base) or es_simulado(resumen_final)
    if simulado and not permitir_simulado:
        raise SystemExit("Alguna de las corridas es SIMULADA: sus cifras no pueden ir al informe. "
                         "Usa --permitir-simulado solo para probar el script.")
    base, final = kpis(resumen_base), kpis(resumen_final)
    avisos = []
    if simulado:
        avisos.append("**DATOS SIMULADOS: no usar estas cifras en el informe.**")
    gold_b = (resumen_base.get("calidad") or {}).get("gold_sha256")
    gold_f = (resumen_final.get("calidad") or {}).get("gold_sha256")
    if gold_b and gold_f and gold_b != gold_f:
        avisos.append("La línea base y la final se calcularon con **versiones distintas del gold**: recalcula la "
                      "calidad de la línea base con `correr_escenarios.py --recalcular-calidad`.")
    for nombre, resumen in (("línea base", resumen_base), ("final", resumen_final)):
        estado = (resumen.get("calidad") or {}).get("gold_estado")
        if estado and estado != "validado":
            avisos.append(f"El gold de la {nombre} está en estado **{estado}**: P1 no es definitivo hasta la reunión gold.")

    figuras.mkdir(parents=True, exist_ok=True)
    generadas = [figura_calidad(base, final, figuras / "kpi_calidad.png"),
                 figura_latencia(resumen_base, resumen_final, figuras / "latencia_modelo.png"),
                 figura_tokens(resumen_base, resumen_final, figuras / "tokens_escenario.png")]
    run_id = _run_para_traza(ejec_final, run_traza)
    if run_id:
        try:
            generadas.append(figura_traza(_registros(runs, run_id), run_id, figuras / "traza_run.png"))
        except (OSError, ValueError) as error:
            avisos.append(f"No se pudo dibujar la traza del run {run_id}: {error}")
    registros_base = [_registros(runs_base or runs, e["run_id"]) for e in ejec_base if e.get("run_id")]
    try:
        generadas.append(figura_errores(registros_base, figuras / "errores_modelo.png",
                                        "Resultados de las llamadas por modelo (línea base)"))
    except ValueError as error:
        avisos.append(str(error))

    relativas = [f"![{f.stem}](../img/informe/{f.name})" for f in generadas]
    contenido = [f"# Datos del informe EP3", "",
                 f"Generado por `scripts/datos_informe.py` el {datetime.now():%Y-%m-%d %H:%M}.", "",
                 f"- **Línea base:** `{Path(base_dir).name}` ({resumen_base.get('runs_analizados')} runs)",
                 f"- **Final:** `{Path(final_dir).name}` ({resumen_final.get('runs_analizados')} runs)",
                 f"- **Traza de ejemplo:** `{run_id}`", ""]
    contenido += [f"> {a}" for a in avisos] + ([""] if avisos else [])
    contenido += tablas(resumen_base, resumen_final, base, final)
    contenido += ["", "## Figuras", ""] + [f"{r}\n" for r in relativas]
    datos.write_text("\n".join(contenido) + "\n", encoding="utf-8")

    completadas = 0
    if informe.exists():
        texto, completadas = completar_tabla_kpi(informe.read_text(encoding="utf-8"), base, final)
        informe.write_text(texto, encoding="utf-8")
    return {"datos": datos, "figuras": generadas, "filas_kpi": completadas, "avisos": avisos, "simulado": simulado}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Completa los [DATO] del informe EP3 y genera sus figuras.")
    ap.add_argument("--base", type=Path, required=True, help="carpeta de correr_escenarios.py de la línea base")
    ap.add_argument("--final", type=Path, required=True, help="carpeta de correr_escenarios.py de la corrida final")
    ap.add_argument("--runs", type=Path, default=RUNS, help="carpeta de los runs (DELPHI_OUTPUTS)")
    ap.add_argument("--runs-base", type=Path, help="carpeta de los runs de la línea base, si no es la misma")
    ap.add_argument("--informe", type=Path, default=INFORME)
    ap.add_argument("--datos", type=Path, default=DATOS)
    ap.add_argument("--figuras", type=Path, default=FIGURAS)
    ap.add_argument("--run-traza", help="run para la traza en cascada (por defecto, el primer erp_base finalizado)")
    ap.add_argument("--permitir-simulado", action="store_true", help="solo para probar el script con datos simulados")
    args = ap.parse_args(argv)
    r = generar(args.base, args.final, runs=args.runs, runs_base=args.runs_base, informe=args.informe, datos=args.datos,
                figuras=args.figuras, run_traza=args.run_traza, permitir_simulado=args.permitir_simulado)
    print(f"Tablas en {r['datos']} · {len(r['figuras'])} figuras en {args.figuras} · "
          f"{r['filas_kpi']} filas de KPI completadas en {args.informe}")
    for aviso in r["avisos"]:
        print("AVISO:", aviso.replace("**", ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
