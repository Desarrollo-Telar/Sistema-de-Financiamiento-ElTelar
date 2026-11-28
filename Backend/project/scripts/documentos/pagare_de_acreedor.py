"""
Módulo para la generación del PAGARÉ DE ACREEDOR en formato Word (.docx).
Diseñado para Inversiones Integrales El Telar, S.A., vinculado al modelo
Creditor (apps.accountings.models.Creditor).

Genera el título de crédito (pagaré libre de protesto) emitido por la entidad
a favor del acreedor, con una hoja por cada socio firmante (por defecto:
MARÍA ASUCENA ORTIZ VIDAURRE y BRAYAN YOSUE ALVARADO BERMUDEZ).
"""

import csv
import io
import os
import re
import unicodedata
import zipfile
from datetime import date, datetime
from pathlib import Path

from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL

try:
    from django.contrib.staticfiles import finders
except Exception:
    finders = None

from .helpers import (
    MESES,
    formato_quetzales,
    monto_a_letras_quetzales,
)


EMPRESA_NOMBRE_DEFAULT = "INVERSIONES INTEGRALES EL TELAR SOCIEDAD ANONIMA"
EMPRESA_NIT_DEFAULT = "108241297"
EMPRESA_DIRECCION_DEFAULT = "8va. Avenida 1-12 Zona 1 Cobán Alta Verapaz"
LINEA_CIERRE_DEFAULT = "-----------------------------------------------ULTIMA LINEA ------------------------------------------"

SOCIOS_FIRMANTES_DEFAULT = [
    {
        "nombre": "MARÍA ASUCENA ORTIZ VIDAURRE",
        "dpi": "2402 56050 1609",
        "direccion": EMPRESA_DIRECCION_DEFAULT,
        "cargo": "Socio de Inversiones Integrales, El Telar S.A",
    },
    {
        "nombre": "BRAYAN YOSUE ALVARADO BERMUDEZ",
        "dpi": "3211 93741 1601",
        "direccion": EMPRESA_DIRECCION_DEFAULT,
        "cargo": "Socio de Inversiones Integrales, El Telar S.A",
    },
]


def formatear_fecha_pagare_acreedor(valor) -> str:
    """
    Formatea una fecha al formato usado en el Pagaré de Acreedor:
    Ejemplo: date(2025, 10, 25) -> '25 de octubre de 2025'
    """
    if not valor:
        valor = date.today()
    if isinstance(valor, str):
        limpio = valor.strip()
        for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
            try:
                valor = datetime.strptime(limpio[:10], fmt).date()
                break
            except ValueError:
                continue
        else:
            return limpio
    elif isinstance(valor, datetime):
        valor = valor.date()

    if isinstance(valor, date):
        mes = MESES[valor.month] if 1 <= valor.month <= 12 else str(valor.month)
        return f"{valor.day} de {mes} de {valor.year}"
    return str(valor)


def _normalizar_tasa_porcentaje(tasa_raw) -> str:
    """
    Convierte la tasa del modelo Creditor (ej. Decimal('0.025') -> '2.5%')
    o un porcentaje directo (ej. 2.5 -> '2.5%') a texto limpio.
    """
    try:
        val = float(tasa_raw)
    except (TypeError, ValueError):
        return str(tasa_raw or "0%")

    if 0 < val < 1:
        val = round(val * 100.0, 3)
    else:
        val = round(val, 3)

    return f"{val:g}%"


def _monto_a_letras_oracion(monto_val: float) -> str:
    """
    Convierte el monto en Quetzales a formato tipo oración:
    46300.00 -> 'Cuarenta y seis mil trescientos quetzales exactos'
    """
    texto_mayus = monto_a_letras_quetzales(monto_val)
    if not texto_mayus:
        return ""
    return texto_mayus[0].upper() + texto_mayus[1:].lower()


def resolver_acreedor(acreedor_o_id):
    """
    Si recibe un ID (int o str), resuelve la instancia desde apps.accountings.models.Creditor.
    Si recibe un objeto, lo retorna directamente.
    """
    if not isinstance(acreedor_o_id, (int, str)):
        return acreedor_o_id

    try:
        from apps.accountings.models import Creditor
        return Creditor.objects.select_related("sucursal").get(id=acreedor_o_id)
    except Exception as exc:
        raise RuntimeError(f"No se encontró el Acreedor (Creditor) con ID: {acreedor_o_id}") from exc


def obtener_datos_ejemplo_pagare_acreedor() -> dict:
    """
    Retorna el diccionario con los datos de ejemplo del Pagaré de Acreedor
    (Edgar Armando Alvarado Bermúdez, Q.46,300.00, 36 meses, 2.5% mensual).
    """
    return {
        "ciudad": "Cobán",
        "departamento": "Alta Verapaz",
        "fecha_texto": "25 de octubre de 2025",
        "empresa_nombre": EMPRESA_NOMBRE_DEFAULT,
        "empresa_nit": EMPRESA_NIT_DEFAULT,
        "acreedor_nombre": "Edgar Armando Alvarado Bermúdez",
        "cuenta_bancaria": "3133036398",
        "banco_nombre": "Banco de Desarrollo Rural",
        "monto": 46300.00,
        "monto_letras": "Cuarenta y seis mil trescientos quetzales exactos",
        "plazo": 36,
        "tasa_mensual": "2.5%",
        "firmantes": [dict(s) for s in SOCIOS_FIRMANTES_DEFAULT],
        "linea_cierre": LINEA_CIERRE_DEFAULT,
    }


def _preparar_datos_pagare_acreedor(datos_entrada: dict | None) -> dict:
    """Normaliza y completa campos derivados del Pagaré de Acreedor."""
    datos = obtener_datos_ejemplo_pagare_acreedor()
    entrada = datos_entrada if isinstance(datos_entrada, dict) else {}
    datos.update(entrada)

    # Fecha
    if "fecha" in entrada and "fecha_texto" not in entrada:
        datos["fecha_texto"] = formatear_fecha_pagare_acreedor(entrada["fecha"])
    elif not datos.get("fecha_texto"):
        datos["fecha_texto"] = formatear_fecha_pagare_acreedor(date.today())

    # Monto
    try:
        monto_val = float(datos.get("monto") or 0)
    except (ValueError, TypeError):
        monto_val = 0.0
    datos["monto"] = monto_val
    datos["monto_formato"] = formato_quetzales(monto_val)
    if "monto" in entrada and "monto_letras" not in entrada:
        datos["monto_letras"] = _monto_a_letras_oracion(monto_val)
    elif not datos.get("monto_letras"):
        datos["monto_letras"] = _monto_a_letras_oracion(monto_val)

    # Plazo y forma de pago
    try:
        plazo_int = int(datos.get("plazo") or 1)
    except (ValueError, TypeError):
        plazo_int = 1
    datos["plazo"] = plazo_int
    sufijo_mes = "mes" if plazo_int == 1 else "meses"
    if not datos.get("forma_pago_texto") or ("plazo" in entrada and "forma_pago_texto" not in entrada):
        datos["forma_pago_texto"] = f"mediante un pago al vencimiento de {plazo_int} {sufijo_mes}"

    # Tasa mensual
    if "tasa" in entrada and "tasa_mensual" not in entrada:
        datos["tasa_mensual"] = _normalizar_tasa_porcentaje(entrada["tasa"])
    else:
        tasa_txt = str(datos.get("tasa_mensual") or "0%").strip()
        if "%" not in tasa_txt:
            tasa_txt = _normalizar_tasa_porcentaje(tasa_txt)
        datos["tasa_mensual"] = tasa_txt

    # Cuenta bancaria y banco
    datos["cuenta_bancaria"] = str(datos.get("cuenta_bancaria") or "________________").strip()
    datos["banco_nombre"] = str(datos.get("banco_nombre") or "Banco de Desarrollo Rural").strip()

    # Firmantes (socios)
    firmantes_raw = datos.get("firmantes")
    if not isinstance(firmantes_raw, list) or not firmantes_raw:
        datos["firmantes"] = [dict(s) for s in SOCIOS_FIRMANTES_DEFAULT]
    else:
        datos["firmantes"] = [dict(f) for f in firmantes_raw if isinstance(f, dict)]

    datos["linea_cierre"] = datos.get("linea_cierre") or LINEA_CIERRE_DEFAULT
    return datos


def _agregar_pagina_pagare_acreedor(doc: Document, datos: dict, firmante: dict):
    """Renderiza una página completa del Pagaré de Acreedor para un socio firmante."""
    def _parrafo(espacio_despues: int = 6, alineacion=WD_ALIGN_PARAGRAPH.JUSTIFY):
        p = doc.add_paragraph()
        p.alignment = alineacion
        p.paragraph_format.line_spacing = 1.15
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(espacio_despues)
        return p

    # Párrafo principal
    p1 = _parrafo(espacio_despues=8)
    p1.add_run(
        f"En la ciudad de {datos['ciudad']}, departamento de {datos['departamento']} "
        f"el día {datos['fecha_texto']} La entidad "
    )
    p1.add_run(datos["empresa_nombre"]).bold = True
    p1.add_run(
        f" inscrita ante La Superintendencia De Administración Tributaria SAT. "
        f"con el número de identificación tributaria {datos['empresa_nit']}. "
        "Por medio del presente título de crédito consistente en un "
    )
    p1.add_run("PAGARÉ").bold = True
    p1.add_run(
        ", se compromete de forma incondicional y sin necesidad de cobro o requerimiento alguno pagar a "
    )
    p1.add_run(datos["acreedor_nombre"]).bold = True
    p1.add_run(
        f" únicamente mediante depósito bancario a la cuenta {datos['cuenta_bancaria']} "
        f"del {datos['banco_nombre']}, la cantidad de "
    )
    p1.add_run(f"{datos['monto_letras']} ({datos['monto_formato']})").bold = True
    p1.add_run(f", {datos['forma_pago_texto']}.")

    # Condiciones e intereses
    p2 = _parrafo(espacio_despues=6)
    p2.add_run(f"1. Pagar {datos['tasa_mensual']} de interés mensual, contabilizados a partir de la entrega de los fondos.")

    p3 = _parrafo(espacio_despues=6)
    p3.add_run("2. Se renuncia al fuero del domicilio y nos someto a los tribunales que el tenedor del pagaré elija.")

    p4 = _parrafo(espacio_despues=6)
    p4.add_run(
        "3. Todos los gastos que directa o indirectamente ocasione esta negociación corren a cuenta de la empresa "
        "incluyendo la cobranza judicial o extrajudicial."
    )

    p5 = _parrafo(espacio_despues=6)
    p5.add_run(
        "4. El incumplimiento de este contrato dará derecho al tenedor a exigir el pago del saldo adeudado, "
        "para lo cual puede utilizar el presente documento como título ejecutivo o a su elección "
        "Certificación Contable del saldo adeudado."
    )

    p6 = _parrafo(espacio_despues=6)
    p6.add_run(
        "5. ESTE PAGARE SE EMITE LIBRE DE PROTESTO, LIBRE DE FORMALIDADES DE PRESTACIÓN Y COBRO O REQUERIMIENTO."
    ).bold = False

    p7 = _parrafo(espacio_despues=6)
    p7.add_run(
        "6. En caso de juicio, ni el tenedor de este pagaré ni los auxiliares que proponga, "
        "estarán obligados a prestar garantía."
    )

    p8 = _parrafo(espacio_despues=16)
    p8.add_run("7. Acepto como buenas, líquidas y exigibles las cuentas que el tenedor del pagaré presento.")

    # Bloque de aceptación y firma del socio
    p_acepto = _parrafo(espacio_despues=28, alineacion=WD_ALIGN_PARAGRAPH.LEFT)
    p_acepto.add_run("ACEPTO LIBRE DE PROTESTO:").bold = True

    p_firma = _parrafo(espacio_despues=18, alineacion=WD_ALIGN_PARAGRAPH.LEFT)
    p_firma.add_run("f.________________________________________\n").bold = True
    p_firma.add_run(f"{firmante.get('nombre', '')}\n").bold = True
    if firmante.get("dpi"):
        p_firma.add_run(f"{firmante['dpi']}\n")
    if firmante.get("direccion"):
        p_firma.add_run(f"{firmante['direccion']}\n")
    if firmante.get("cargo"):
        p_firma.add_run(f"{firmante['cargo']}")

    # Última línea de cierre
    p_cierre = _parrafo(espacio_despues=0, alineacion=WD_ALIGN_PARAGRAPH.CENTER)
    r_cierre = p_cierre.add_run(datos["linea_cierre"])
    r_cierre.font.size = Pt(9.5)


def generar_pagare_acreedor_word(datos_entrada: dict | None = None, output_target=None):
    """
    Genera el archivo Word (.docx) del Pagaré de Acreedor.

    Parámetros:
    -----------
    datos_entrada : dict | None
        Diccionario con los datos del acreedor, condiciones y lista de socios firmantes.
    output_target : io.BytesIO | str | None
        Ruta de archivo o stream donde guardar el .docx. Si es None, retorna io.BytesIO.
    """
    datos = _preparar_datos_pagare_acreedor(datos_entrada)

    doc = Document()
    for section in doc.sections:
        section.top_margin = Inches(1.0)
        section.bottom_margin = Inches(1.0)
        section.left_margin = Inches(1.0)
        section.right_margin = Inches(1.0)
        section.page_width = Inches(8.5)
        section.page_height = Inches(11.0)

    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10.5)
    style.font.color.rgb = RGBColor(20, 20, 20)
    
    # 0. ENCABEZADO DE PÁGINA (LOGO A LA IZQUIERDA Y CÓDIGO A LA DERECHA)
    section = doc.sections[0]
    section.header_distance = Inches(0.4)
    header = section.header

    # Eliminar espacio del párrafo vacío inicial para que la tabla suba al tope
    p_vacio = header.paragraphs[0]
    p_vacio.paragraph_format.space_before = Pt(0)
    p_vacio.paragraph_format.space_after = Pt(0)

    # Calcular ancho útil de la página (ancho total menos márgenes)
    ancho_util = section.page_width - section.left_margin - section.right_margin

    tabla_header = header.add_table(rows=1, cols=2, width=ancho_util)
    tabla_header.autofit = False
    row = tabla_header.rows[0].cells

    # Celda izquierda: Logo
    row[0].width = Inches(2.5)
    row[0].vertical_alignment = WD_ALIGN_VERTICAL.CENTER
    logo_path = None
    if finders is not None:
        try:
            logo_path = finders.find('img/el_telar.jpeg')
        except Exception:
            logo_path = None
    if not logo_path:
        fallback_logo = Path(__file__).resolve().parents[2] / "static" / "img" / "el_telar.jpeg"
        if fallback_logo.exists():
            logo_path = str(fallback_logo)
    if logo_path:
        p_logo = row[0].paragraphs[0]
        p_logo.alignment = WD_ALIGN_PARAGRAPH.LEFT
        p_logo.paragraph_format.space_after = Pt(0)
        p_logo.add_run().add_picture(logo_path, width=Inches(1.8))

    # Celda derecha: Nombre de la empresa y Código de acreedor
    row[1].width = ancho_util - Inches(2.5)
    row[1].vertical_alignment = WD_ALIGN_VERTICAL.CENTER
    p = row[1].paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    p.paragraph_format.space_after = Pt(0)
    run_emp = p.add_run("Inversiones Integrales El Telar S.A.\n")
    run_emp.bold = True
    run_emp.font.size = Pt(11)
    run_cod = p.add_run(datos.get("codigo_acreedor", "01-IIT319-2026"))
    run_cod.bold = True
    run_cod.font.size = Pt(10)


    firmantes = datos["firmantes"]
    for idx, firmante in enumerate(firmantes):
        if idx > 0:
            doc.add_page_break()
        _agregar_pagina_pagare_acreedor(doc, datos, firmante)

    if isinstance(output_target, str):
        doc.save(output_target)
        return output_target
    if output_target is not None and hasattr(output_target, "write"):
        doc.save(output_target)
        return output_target

    buffer = io.BytesIO()
    doc.save(buffer)
    buffer.seek(0)
    return buffer


def extraer_datos_pagare_acreedor(acreedor, overrides: dict | None = None) -> dict:
    """
    Extrae toda la información desde una instancia del modelo Creditor
    (apps.accountings.models.Creditor) para generar el Pagaré de Acreedor.
    """
    nombre_acreedor = str(getattr(acreedor, "nombre_acreedor", "") or "").strip() or "________________"
    fecha_inicio = getattr(acreedor, "fecha_inicio", None) or date.today()
    monto = float(getattr(acreedor, "monto", 0) or 0)
    plazo = int(getattr(acreedor, "plazo", 1) or 1)
    tasa_raw = getattr(acreedor, "tasa", 0) or 0
    codigo_acreedor = getattr(acreedor, "codigo_acreedor", "AC-2026-1") or "AC-2026-1"

    # Ciudad, departamento y dirección desde sucursal si existe
    sucursal = getattr(acreedor, "sucursal", None)
    ciudad = "Cobán"
    departamento = "Alta Verapaz"
    direccion_empresa = EMPRESA_DIRECCION_DEFAULT
    banco_sucursal = "Banco de Desarrollo Rural"

    if sucursal is not None:
        if getattr(sucursal, "nombre_banco", None):
            banco_sucursal = str(sucursal.nombre_banco).strip()

        suc_addr = getattr(sucursal, "_mock_address", None)
        if suc_addr is None and callable(getattr(sucursal, "get_direc", None)):
            try:
                suc_addr = sucursal.get_direc()
            except Exception:
                suc_addr = None

        if suc_addr is not None and not isinstance(suc_addr, str):
            ciudad = str(getattr(suc_addr, "state", None) or ciudad).strip()
            departamento = str(getattr(suc_addr, "city", None) or departamento).strip()

        if callable(getattr(sucursal, "get_direccion", None)):
            try:
                dir_suc = sucursal.get_direccion()
                if dir_suc:
                    direccion_empresa = str(dir_suc).strip()
            except Exception:
                pass

    # Cuenta bancaria y banco del acreedor (si el modelo o un override los aporta;
    # si el acreedor es Edgar Armando Alvarado Bermúdez, usa su cuenta por defecto)
    cuenta_acreedor = str(
        getattr(acreedor, "numero_cuenta", None)
        or getattr(acreedor, "cuenta_bancaria", None)
        or ""
    ).strip()
    banco_acreedor = str(
        getattr(acreedor, "nombre_banco", None)
        or getattr(acreedor, "banco", None)
        or ""
    ).strip()

    nombre_norm = nombre_acreedor.upper()
    if not cuenta_acreedor:
        if "EDGAR" in nombre_norm and "ALVARADO" in nombre_norm:
            cuenta_acreedor = "3133036398"
        else:
            cuenta_acreedor = "________________"
    if not banco_acreedor:
        banco_acreedor = banco_sucursal or "Banco de Desarrollo Rural"

    firmantes = [
        {
            **socio,
            "direccion": direccion_empresa or socio["direccion"],
        }
        for socio in SOCIOS_FIRMANTES_DEFAULT
    ]

    datos = {
        "ciudad": ciudad,
        "departamento": departamento,
        "fecha_texto": formatear_fecha_pagare_acreedor(fecha_inicio),
        "empresa_nombre": EMPRESA_NOMBRE_DEFAULT,
        "empresa_nit": EMPRESA_NIT_DEFAULT,
        "acreedor_nombre": nombre_acreedor,
        "cuenta_bancaria": cuenta_acreedor,
        "banco_nombre": banco_acreedor,
        "monto": monto,
        "monto_letras": _monto_a_letras_oracion(monto),
        "plazo": plazo,
        "tasa_mensual": _normalizar_tasa_porcentaje(tasa_raw),
        "firmantes": firmantes,
        "linea_cierre": LINEA_CIERRE_DEFAULT,
        "codigo_acreedor": codigo_acreedor
    }

    if overrides and isinstance(overrides, dict):
        datos.update(overrides)

    return datos


def generar_pagare_acreedor_desde_modelo(acreedor_o_id, overrides: dict | None = None, output_target=None):
    """
    Genera el Pagaré de Acreedor en Word (.docx) a partir de una instancia o ID
    del modelo Creditor (apps.accountings.models.Creditor).
    """
    acreedor = resolver_acreedor(acreedor_o_id)
    datos = extraer_datos_pagare_acreedor(acreedor, overrides=overrides)
    return generar_pagare_acreedor_word(datos, output_target=output_target)


generar_pagare_de_acreedor = generar_pagare_acreedor_desde_modelo


# =============================================================================
# GENERACIÓN MASIVA DESDE EXCEL (.xlsx / .xlsm) O CSV (.csv)
# =============================================================================

_COLUMN_ALIASES = {
    "migrado": {"MIGRADO", "ESTADO MIGRACION", "ESTADO_MIGRACION"},
    "codigo_acreedor": {"CODIGO", "CODIGO ACREEDOR", "CODIGO DE ACREEDOR", "CODIGO_ACREEDOR"},
    "nombre": {"NOMBRE", "NOMBRE ACREEDOR", "NOMBRE DEL ACREEDOR", "NOMBRE_ACREEDOR", "ACREEDOR"},
    "fecha": {"FECHA", "FECHA INICIO", "FECHA DE INICIO", "FECHA OTORGAMIENTO", "FECHA_INICIO"},
    "monto": {"MONTO OTORGAMIENTO", "MONTO", "MONTO OTORGADO", "MONTO_OTORGAMIENTO", "CAPITAL"},
    "tasa": {"TASA", "TASA MENSUAL", "TASA DE INTERES", "INTERES", "TASA_MENSUAL"},
    "plazo": {"PLAZO", "PLAZO MESES", "PLAZO (MESES)", "MESES"},
    "referencia": {"REFERENCIA DE DEPOSITO", "REFERENCIA", "NUMERO DE REFERENCIA", "NO REFERENCIA"},
    "observacion": {"OBSERVACION", "OBSERVACIONES", "DESCRIPCION"},
    "cuenta_bancaria": {"CUENTA", "CUENTA BANCARIA", "NUMERO DE CUENTA", "NO CUENTA", "CUENTA_BANCARIA"},
    "banco_nombre": {"BANCO", "NOMBRE BANCO", "NOMBRE DEL BANCO", "BANCO_NOMBRE"},
}

_VALORES_NO_MIGRADO = {"", "NO ESTA", "NO ESTÁ", "NO", "PENDIENTE", "NO MIGRADO"}


def _normalizar_texto_header(valor) -> str:
    """Elimina acentos, espacios extra y convierte a mayúsculas para comparar encabezados."""
    if valor is None:
        return ""
    txt = str(valor).strip()
    txt = unicodedata.normalize("NFKD", txt)
    txt = "".join(ch for ch in txt if not unicodedata.combining(ch))
    txt = re.sub(r"\s+", " ", txt).upper()
    return txt


def _detectar_mapa_columnas(fila: list) -> dict[str, int] | None:
    """
    Detecta si una fila corresponde a un encabezado de tabla de acreedores.
    Retorna un diccionario {clave_logica: indice_columna} si contiene al menos
    CODIGO y NOMBRE (junto con MONTO o FECHA), o None en caso contrario.
    """
    mapa = {}
    for idx, celda in enumerate(fila):
        norm = _normalizar_texto_header(celda)
        if not norm:
            continue
        for clave, aliases in _COLUMN_ALIASES.items():
            if norm in aliases and clave not in mapa:
                mapa[clave] = idx
                break

    if "codigo_acreedor" in mapa and "nombre" in mapa and ("monto" in mapa or "fecha" in mapa):
        return mapa
    return None


def _parsear_numero_seguro(valor) -> float | None:
    """Convierte números o strings monetarios (ej. 'Q. 20,833.33') a float."""
    if valor is None:
        return None
    if isinstance(valor, (int, float)):
        return float(valor)
    txt = str(valor).strip()
    if not txt:
        return None
    txt = txt.replace("Q.", "").replace("Q", "").replace(",", "").replace(" ", "")
    try:
        return float(txt)
    except ValueError:
        return None


def _sanitizar_nombre_archivo(texto: str) -> str:
    """Genera un nombre de archivo seguro sin caracteres especiales."""
    txt = unicodedata.normalize("NFKD", str(texto or ""))
    txt = "".join(ch for ch in txt if not unicodedata.combining(ch))
    txt = re.sub(r"[^A-Za-z0-9_-]+", "_", txt).strip("_")
    return txt or "acreedor"


def _iterar_filas_archivo(excel_source, filename: str | None = None, sheet_name: str | None = None):
    """
    Itera todas las filas de un archivo Excel (.xlsx/.xlsm) o CSV (.csv)
    aceptando tanto una ruta (str/Path) como un archivo en memoria (BytesIO / UploadedFile).
    """
    nombre_archivo = filename or (
        str(excel_source) if isinstance(excel_source, (str, os.PathLike)) else getattr(excel_source, "name", "")
    )
    ext = Path(nombre_archivo).suffix.lower() if nombre_archivo else ""

    # Si no hay extensión clara, inspeccionar magic bytes (PK = .xlsx zip)
    raw_bytes = None
    if not isinstance(excel_source, (str, os.PathLike)):
        if hasattr(excel_source, "seek"):
            try:
                excel_source.seek(0)
            except Exception:
                pass
        raw_bytes = excel_source.read()
        if isinstance(raw_bytes, str):
            raw_bytes = raw_bytes.encode("utf-8")
        if not ext:
            ext = ".xlsx" if raw_bytes[:2] == b"PK" else ".csv"

    if ext == ".csv":
        if raw_bytes is not None:
            for enc in ("utf-8-sig", "utf-8", "latin-1"):
                try:
                    texto = raw_bytes.decode(enc)
                    break
                except UnicodeDecodeError:
                    continue
            else:
                texto = raw_bytes.decode("latin-1", errors="replace")
            reader = csv.reader(io.StringIO(texto))
            for row in reader:
                yield list(row)
        else:
            with open(excel_source, "r", encoding="utf-8-sig", newline="") as f:
                for row in csv.reader(f):
                    yield list(row)
        return

    # Excel (.xlsx / .xlsm) con openpyxl
    import openpyxl

    wb_source = io.BytesIO(raw_bytes) if raw_bytes is not None else excel_source
    wb = openpyxl.load_workbook(wb_source, data_only=True, read_only=True)
    try:
        hojas = [wb[sheet_name]] if sheet_name else list(wb.worksheets)
        for ws in hojas:
            for row in ws.iter_rows(values_only=True):
                yield list(row)
    finally:
        wb.close()


def leer_acreedores_desde_excel(
    excel_source,
    filename: str | None = None,
    sheet_name: str | None = None,
    solo_no_migrados: bool = False,
    overrides: dict | None = None,
) -> list[dict]:
    """
    Lee un archivo Excel (.xlsx/.xlsm) o CSV con uno o varios bloques de acreedores
    (como ACREEDORES DEL AÑO 2023, ACREEDORES DEL AÑO 2024, etc.), omite títulos,
    encabezados repetidos y filas de totales, y retorna la lista de diccionarios listos
    para pasar a generar_pagare_acreedor_word().
    """
    registros = []
    mapa_cols = None

    for fila in _iterar_filas_archivo(excel_source, filename=filename, sheet_name=sheet_name):
        if not fila or all(c is None or str(c).strip() == "" for c in fila):
            continue

        nuevo_mapa = _detectar_mapa_columnas(fila)
        if nuevo_mapa is not None:
            mapa_cols = nuevo_mapa
            continue

        if mapa_cols is None:
            continue

        def _val(clave):
            idx = mapa_cols.get(clave)
            if idx is None or idx >= len(fila):
                return None
            return fila[idx]

        codigo = str(_val("codigo_acreedor") or "").strip()
        nombre = str(_val("nombre") or "").strip()
        if not codigo or not nombre:
            continue

        # Ignorar filas de totales o subtotales
        nombre_norm = _normalizar_texto_header(nombre)
        codigo_norm = _normalizar_texto_header(codigo)
        if nombre_norm in ("TOTAL", "TOTALES", "SUBTOTAL") or codigo_norm in ("TOTAL", "TOTALES", "CODIGO"):
            continue

        # Filtro opcional por columna MIGRADO
        migrado_val = _normalizar_texto_header(_val("migrado"))
        if solo_no_migrados and migrado_val not in _VALORES_NO_MIGRADO:
            continue

        monto_val = _parsear_numero_seguro(_val("monto"))
        if monto_val is None or monto_val <= 0:
            continue

        tasa_val = _parsear_numero_seguro(_val("tasa"))
        if tasa_val is None:
            tasa_val = 0.0

        plazo_num = _parsear_numero_seguro(_val("plazo"))
        plazo_int = int(round(plazo_num)) if plazo_num and plazo_num > 0 else 1

        fecha_raw = _val("fecha")
        cuenta_raw = str(_val("cuenta_bancaria") or "").strip()
        banco_raw = str(_val("banco_nombre") or "").strip()

        if not cuenta_raw:
            if "EDGAR" in nombre_norm and ("ALVARADO" in nombre_norm or "ALVARDO" in nombre_norm):
                cuenta_raw = "3133036398"
            else:
                cuenta_raw = "________________"
        if not banco_raw:
            banco_raw = "Banco de Desarrollo Rural"

        datos_fila = {
            "ciudad": "Cobán",
            "departamento": "Alta Verapaz",
            "codigo_acreedor": codigo,
            "fecha_texto": formatear_fecha_pagare_acreedor(fecha_raw),
            "empresa_nombre": EMPRESA_NOMBRE_DEFAULT,
            "empresa_nit": EMPRESA_NIT_DEFAULT,
            "acreedor_nombre": nombre,
            "cuenta_bancaria": cuenta_raw,
            "banco_nombre": banco_raw,
            "monto": monto_val,
            "monto_letras": _monto_a_letras_oracion(monto_val),
            "plazo": plazo_int,
            "tasa_mensual": _normalizar_tasa_porcentaje(tasa_val),
            "firmantes": [dict(s) for s in SOCIOS_FIRMANTES_DEFAULT],
            "linea_cierre": LINEA_CIERRE_DEFAULT,
            "migrado": str(_val("migrado") or "").strip(),
            "referencia_deposito": str(_val("referencia") or "").strip(),
            "observacion": str(_val("observacion") or "").strip(),
        }

        if overrides and isinstance(overrides, dict):
            datos_fila.update(overrides)

        registros.append(datos_fila)

    return registros


def generar_pagares_acreedores_desde_excel(
    excel_source,
    output_dir: str | None = None,
    output_zip: str | None = None,
    filename: str | None = None,
    sheet_name: str | None = None,
    solo_no_migrados: bool = False,
    overrides: dict | None = None,
):
    """
    Lee un archivo Excel (.xlsx/.xlsm) o CSV y genera un Pagaré de Acreedor (.docx)
    por cada acreedor encontrado.

    Modos de salida:
      - Si se pasa `output_dir`: guarda un archivo .docx por acreedor en esa carpeta
        y retorna la lista de rutas generadas (`list[str]`).
      - Si se pasa `output_zip`: guarda un archivo .zip con todos los .docx en esa ruta
        y retorna `output_zip`.
      - Si ambos son None: retorna una tupla `(zip_buffer: io.BytesIO, total: int)` lista
        para descarga HTTP.
    """
    registros = leer_acreedores_desde_excel(
        excel_source,
        filename=filename,
        sheet_name=sheet_name,
        solo_no_migrados=solo_no_migrados,
        overrides=overrides,
    )

    if not registros:
        raise ValueError("No se encontraron registros válidos de acreedores en el archivo proporcionado.")

    nombres_usados = {}

    def _nombre_docx(datos_reg: dict) -> str:
        cod = _sanitizar_nombre_archivo(datos_reg.get("codigo_acreedor", "AC"))
        nom = _sanitizar_nombre_archivo(datos_reg.get("acreedor_nombre", "acreedor"))[:40]
        base = f"pagare_{cod}_{nom}"
        contador = nombres_usados.get(base, 0) + 1
        nombres_usados[base] = contador
        if contador > 1:
            return f"{base}_{contador}.docx"
        return f"{base}.docx"

    if output_dir:
        carpeta = Path(output_dir)
        carpeta.mkdir(parents=True, exist_ok=True)
        rutas_generadas = []
        for reg in registros:
            ruta_docx = str(carpeta / _nombre_docx(reg))
            generar_pagare_acreedor_word(reg, output_target=ruta_docx)
            rutas_generadas.append(ruta_docx)
        return rutas_generadas

    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for reg in registros:
            docx_buf = generar_pagare_acreedor_word(reg)
            zf.writestr(_nombre_docx(reg), docx_buf.getvalue())

    if output_zip:
        ruta_zip = Path(output_zip)
        ruta_zip.parent.mkdir(parents=True, exist_ok=True)
        with open(ruta_zip, "wb") as f_out:
            f_out.write(zip_buffer.getvalue())
        return str(ruta_zip)

    zip_buffer.seek(0)
    return (zip_buffer, len(registros))


if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print("Uso: python pagare_de_acreedor.py <archivo.xlsx|archivo.csv> [carpeta_salida|salida.zip] [--solo-no-migrados]")
        sys.exit(1)

    ruta_entrada = sys.argv[1]
    solo_pend = "--solo-no-migrados" in sys.argv
    args_pos = [a for a in sys.argv[2:] if not a.startswith("--")]
    destino = args_pos[0] if args_pos else "pagares_acreedores_salida"

    if destino.lower().endswith(".zip"):
        res = generar_pagares_acreedores_desde_excel(ruta_entrada, output_zip=destino, solo_no_migrados=solo_pend)
        print(f"ZIP generado: {res}")
    else:
        archivos = generar_pagares_acreedores_desde_excel(ruta_entrada, output_dir=destino, solo_no_migrados=solo_pend)
        print(f"Se generaron {len(archivos)} pagarés en: {destino}")

