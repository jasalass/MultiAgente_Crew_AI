"""Exporta el informe EP3 a Word y PDF y comprueba los aspectos formales de la rúbrica.

    python scripts/exportar_informe.py              # borrador: deja las notas y marcas
    python scripts/exportar_informe.py --entrega    # versión para AVA: falla si queda algo pendiente

Genera ``informe_ep3.docx`` y ``informe_ep3.pdf`` en ``--salida`` (por defecto ``outputs/informe/``,
que no va a Git: el informe se entrega por AVA y por correo). Usa pandoc para el Word y LibreOffice
para el PDF.

Comprueba:
- **Extensión:** el cuerpo (todo lo anterior a «Anexo A») no puede pasar de 5 páginas.
- **Pendientes:** con ``--entrega``, falla si quedan marcas ``[DATO]`` o ``[EQUIPO]``, notas de
  trabajo (citas en bloque ``>``) o imágenes que no existen.
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
INFORME = RAIZ / "docs" / "observabilidad" / "informe.md"
SALIDA = RAIZ / "outputs" / "informe"
MAX_PAGINAS = 5
MARCAS = re.compile(r"\[(?:DATO|EQUIPO)[^\]]*\]")
IMAGEN = re.compile(r"!\[[^\]]*\]\(([^)\s]+)")


def preparar(texto: str, entrega: bool) -> str:
    """Anchos de tabla proporcionales y, en la versión de entrega, sin notas de trabajo (citas en bloque)."""
    if entrega:
        texto = "\n".join(l for l in texto.splitlines() if not l.lstrip().startswith(">")) + "\n"
    return anchos_de_tablas(texto)


SEPARADOR = re.compile(r"^\|(?:\s*:?-+:?\s*\|)+\s*$")


def _celdas(linea: str) -> list[str]:
    return [c.strip() for c in linea.strip().strip("|").split("|")]


def anchos_de_tablas(texto: str) -> str:
    """Reescribe la fila separadora de cada tabla con guiones proporcionales a su contenido.

    pandoc reparte el ancho de las columnas según los guiones del separador cuando alguna
    fila es más larga que la página; con separadores iguales, todas las columnas quedan
    angostas y el texto largo se parte en muchas líneas.
    """
    lineas = texto.splitlines()
    for i, linea in enumerate(lineas):
        if not SEPARADOR.match(linea) or i == 0 or not lineas[i - 1].lstrip().startswith("|"):
            continue
        fin = i + 1
        while fin < len(lineas) and lineas[fin].lstrip().startswith("|"):
            fin += 1
        filas = [_celdas(lineas[i - 1])] + [_celdas(l) for l in lineas[i + 1:fin]]
        guias = _celdas(linea)
        anchos = [max(12, min(45, max((len(f[j]) if j < len(f) else 0) for f in filas))) for j in range(len(guias))]
        nuevas = []
        for guia, ancho in zip(guias, anchos):
            izquierda, derecha = guia.startswith(":"), guia.endswith(":")
            nuevas.append((":" if izquierda else "") + "-" * ancho + (":" if derecha else ""))
        lineas[i] = "|" + "|".join(nuevas) + "|"
    return "\n".join(lineas) + ("\n" if texto.endswith("\n") else "")


def cuerpo(texto: str) -> str:
    """Lo que cuenta para el límite de páginas: todo antes del primer anexo."""
    corte = re.search(r"^## Anexo", texto, flags=re.MULTILINE)
    return texto[:corte.start()] if corte else texto


def pendientes(texto: str, base: Path) -> list[str]:
    problemas = []
    marcas = MARCAS.findall(texto)
    if marcas:
        tipos = {t: sum(m.startswith(f"[{t}") for m in marcas) for t in ("DATO", "EQUIPO")}
        problemas.append("marcas sin completar: " + ", ".join(f"{n} [{t}]" for t, n in tipos.items() if n))
    for ruta in IMAGEN.findall(texto):
        if not (base / ruta).exists():
            problemas.append(f"imagen inexistente: {ruta}")
    return problemas


def _soffice() -> str:
    for nombre in ("soffice", "libreoffice"):
        if shutil.which(nombre):
            return nombre
    raise SystemExit("Falta LibreOffice (soffice) para generar el PDF.")


def a_docx(md: str, base: Path, destino: Path) -> Path:
    if not shutil.which("pandoc"):
        raise SystemExit("Falta pandoc para generar el Word.")
    with tempfile.NamedTemporaryFile("w", suffix=".md", encoding="utf-8", delete=False) as archivo:
        archivo.write(md)
        fuente = Path(archivo.name)
    try:
        subprocess.run(["pandoc", str(fuente), "-o", str(destino), "--from", "markdown-yaml_metadata_block",
                        f"--resource-path={base}", "--reference-doc", str(_referencia(destino.parent))],
                       check=True, capture_output=True, text=True)
    finally:
        fuente.unlink(missing_ok=True)
    return destino


def _referencia(carpeta: Path) -> Path:
    """Plantilla de estilos de pandoc con márgenes de 2 cm, letra de 10 pt y tablas de 9 pt (caben más líneas por página)."""
    import zipfile
    ruta = carpeta / "referencia.docx"
    if ruta.exists():
        return ruta
    crudo = subprocess.run(["pandoc", "--print-default-data-file", "reference.docx"],
                           check=True, capture_output=True).stdout
    original = carpeta / "referencia_original.docx"
    original.write_bytes(crudo)
    with zipfile.ZipFile(original) as zin, zipfile.ZipFile(ruta, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            datos = zin.read(item.filename)
            if item.filename == "word/styles.xml":
                texto = datos.decode("utf-8")
                # Tamaño base 20 medios puntos = 10 pt, y párrafos con menos aire entre sí.
                texto = re.sub(r'(<w:rPrDefault>.*?<w:sz w:val=")\d+(")', r"\g<1>20\2", texto, count=1, flags=re.S)
                texto = re.sub(r'(w:styleId="BodyText">.*?)<w:spacing w:before="\d+" w:after="\d+" />',
                               r'\1<w:spacing w:before="0" w:after="140" w:line="264" w:lineRule="auto" />',
                               texto, count=1, flags=re.S)
                # Títulos con aire antes y después, para separar las secciones.
                texto = re.sub(r'(w:styleId="Heading2">.*?)<w:spacing w:before="\d+" w:after="\d+" />',
                               r'\1<w:spacing w:before="280" w:after="120" />', texto, count=1, flags=re.S)
                # Celdas de tabla con un poco más de alto de línea.
                texto = re.sub(r'(w:styleId="Compact">.*?)<w:spacing w:before="\d+" w:after="\d+" />',
                               r'\1<w:spacing w:before="20" w:after="20" w:line="240" w:lineRule="auto" />', texto, count=1, flags=re.S)
                # Las celdas de tabla usan el estilo «Compact»: 9 pt para que las tablas no se estiren.
                texto = re.sub(r'(<w:style [^>]*w:styleId="Compact">.*?)(</w:style>)',
                               lambda m: m[1] + '<w:rPr><w:sz w:val="18"/><w:szCs w:val="18"/></w:rPr>' + m[2]
                               if "<w:rPr>" not in m[1] else m[0], texto, count=1, flags=re.S)
                datos = texto.encode("utf-8")
            elif item.filename == "word/document.xml":
                texto = datos.decode("utf-8")
                margenes = '<w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134" w:header="567" w:footer="567" w:gutter="0"/>'
                texto = re.sub(r"<w:pgMar[^>]*/>", margenes, texto) if "<w:pgMar" in texto else texto.replace(
                    "</w:sectPr>", margenes + "</w:sectPr>")
                datos = texto.encode("utf-8")
            zout.writestr(item, datos)
    original.unlink()
    return ruta


def a_pdf(docx: Path) -> Path:
    with tempfile.TemporaryDirectory() as perfil:
        subprocess.run([_soffice(), f"-env:UserInstallation=file://{perfil}", "--headless", "--convert-to", "pdf",
                        "--outdir", str(docx.parent), str(docx)], check=True, capture_output=True, text=True)
    return docx.with_suffix(".pdf")


def paginas(pdf: Path) -> int:
    if shutil.which("pdfinfo"):
        salida = subprocess.run(["pdfinfo", str(pdf)], check=True, capture_output=True, text=True).stdout
        return int(re.search(r"^Pages:\s+(\d+)", salida, flags=re.MULTILINE)[1])
    return len(re.findall(rb"/Type\s*/Page[^s]", pdf.read_bytes()))


def exportar(informe: Path = INFORME, salida: Path = SALIDA, *, entrega: bool = False,
             max_paginas: int = MAX_PAGINAS) -> dict:
    texto = preparar(informe.read_text(encoding="utf-8"), entrega)
    base = informe.parent
    salida.mkdir(parents=True, exist_ok=True)
    docx = a_docx(texto, base, salida / "informe_ep3.docx")
    pdf = a_pdf(docx)
    # El límite es del cuerpo: se mide aparte, sin los anexos.
    medida = a_pdf(a_docx(cuerpo(texto), base, salida / "cuerpo_sin_anexos.docx"))
    n_cuerpo, n_total = paginas(medida), paginas(pdf)
    medida.unlink(missing_ok=True)
    medida.with_suffix(".docx").unlink(missing_ok=True)
    problemas = pendientes(texto, base)
    if n_cuerpo > max_paginas:
        problemas.append(f"el cuerpo ocupa {n_cuerpo} páginas (máximo {max_paginas})")
    return {"docx": docx, "pdf": pdf, "paginas_cuerpo": n_cuerpo, "paginas_total": n_total, "problemas": problemas}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Exporta el informe EP3 a Word y PDF y revisa la extensión.")
    ap.add_argument("--informe", type=Path, default=INFORME)
    ap.add_argument("--salida", type=Path, default=SALIDA)
    ap.add_argument("--entrega", action="store_true", help="quitar notas y fallar si queda algo pendiente")
    ap.add_argument("--max-paginas", type=int, default=MAX_PAGINAS)
    args = ap.parse_args(argv)
    r = exportar(args.informe, args.salida, entrega=args.entrega, max_paginas=args.max_paginas)
    print(f"{r['docx']}\n{r['pdf']}\nCuerpo: {r['paginas_cuerpo']} páginas (máximo {args.max_paginas}) · "
          f"total con anexos: {r['paginas_total']}")
    for problema in r["problemas"]:
        print("PENDIENTE:", problema)
    return 1 if args.entrega and r["problemas"] else 0


if __name__ == "__main__":
    sys.exit(main())
