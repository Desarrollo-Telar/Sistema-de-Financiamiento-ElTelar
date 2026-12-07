"""
Generación y certificación de Facturas Electrónicas FEL (SAT Guatemala - INFILE)
a partir de datos enviados directamente desde el frontend (sin depender de un Recibo).

Formato esperado de `datos`:
----------------------------
Opción A (un solo ítem plano):
    {
        "nit_receptor": "12345678",      # o "CF"
        "correo_receptor": "cliente@correo.com",
        "nombre_receptor": "JUAN PÉREZ",
        "cantidad": 1,                   # opcional, por defecto 1
        "descripcion": "Honorarios administrativos",
        "precio": 250.00,
    }

Opción B (múltiples ítems):
    {
        "nit_receptor": "12345678",
        "correo_receptor": "cliente@correo.com",
        "nombre_receptor": "JUAN PÉREZ",
        "items": [
            {"cantidad": 1, "descripcion": "Servicio A", "precio": 150.00},
            {"cantidad": 1, "descripcion": "Servicio B", "precio": 100.00},
        ]
    }
"""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Any, Union
import xml.etree.ElementTree as ET
from xml.dom import minidom

from django.utils import timezone

from scripts.INFILE.fel_api_client import FELApiClient

# ==========================
# CONFIGURACIÓN GLOBAL FEL
# ==========================
DTE_NS = "http://www.sat.gob.gt/dte/fel/0.2.0"
DS_NS = "http://www.w3.org/2000/09/xmldsig#"
XSI_NS = "http://www.w3.org/2001/XMLSchema-instance"

ET.register_namespace("dte", DTE_NS)
ET.register_namespace("ds", DS_NS)
ET.register_namespace("xsi", XSI_NS)

DECIMAL_PLACES = Decimal("0.01")
IVA_RATE = Decimal("0.12")
IVA_FACTOR = Decimal("1.12")
MONEDA = "GTQ"

EMISOR_CONFIG = {
    "afiliacion_iva": "GEN",
    "nit": "108241297",
    "correo": "",
    "nombre_comercial": "EL TELAR",
    "nombre_emisor": "INVERSIONES INTEGRALES EL TELAR, SOCIEDAD ANÓNIMA",
    "direccion": "8 AVENIDA COLONIA FRENTE A CONDADO MINERVA 1-12, ZONA 1",
    "codigo_establecimiento_default": "1",
    "codigo_postal_default": "16001",
    "municipio": "COBÁN",
    "departamento": "ALTA VERAPAZ",
    "pais": "GT",
}


# ==========================
# FUNCIONES DE CÁLCULO
# ==========================
def to_decimal(value: Union[str, float, int, Decimal, None]) -> Decimal:
    """Convierte un valor a Decimal con validación y redondeo a dos decimales."""
    try:
        if value is None or str(value).strip() == "":
            return Decimal("0.00")
        return Decimal(str(value).replace(",", "").strip()).quantize(
            DECIMAL_PLACES, rounding=ROUND_HALF_UP
        )
    except (InvalidOperation, TypeError, ValueError):
        return Decimal("0.00")


def calculo_monto_gravable(monto: Union[str, float, int, Decimal]) -> Decimal:
    """Calcula el monto base sin IVA a partir de un monto con IVA incluido."""
    monto_decimal = to_decimal(monto)
    return (monto_decimal / IVA_FACTOR).quantize(DECIMAL_PLACES, rounding=ROUND_HALF_UP)


def calculo_monto_impuesto(monto: Union[str, float, int, Decimal]) -> Decimal:
    """
    Calcula el IVA asegurando cuadre exacto al centavo (MontoGravable + MontoImpuesto == Total)
    como exige la validación de SAT FEL Guatemala.
    """
    monto_decimal = to_decimal(monto)
    monto_gravable = calculo_monto_gravable(monto_decimal)
    return (monto_decimal - monto_gravable).quantize(DECIMAL_PLACES, rounding=ROUND_HALF_UP)


# ==========================
# NORMALIZACIÓN DE DATOS DEL FRONTEND
# ==========================
def normalizar_nit(nit_raw: Any) -> str:
    """Normaliza el NIT del receptor para SAT FEL (sin guiones ni espacios; CF si está vacío)."""
    nit = str(nit_raw or "").strip().upper().replace("-", "").replace(" ", "").replace("/", "")
    if not nit or nit == "CF":
        return "CF"
    return nit


def normalizar_datos_factura(datos: dict) -> dict:
    """
    Normaliza y valida el payload enviado desde el frontend.
    Acepta tanto un solo ítem plano (`descripcion`, `precio`, `cantidad`)
    como una lista `items` con uno o varios ítems.
    """
    if not isinstance(datos, dict):
        raise ValueError("Los datos de facturación deben enviarse en formato diccionario.")

    nit_receptor = normalizar_nit(
        datos.get("nit_receptor") or datos.get("nit") or datos.get("id_receptor")
    )
    correo_receptor = str(
        datos.get("correo_receptor") or datos.get("correo") or ""
    ).strip()
    nombre_receptor = str(
        datos.get("nombre_receptor") or datos.get("nombre") or ""
    ).strip()

    if not nombre_receptor:
        if nit_receptor == "CF":
            nombre_receptor = "CONSUMIDOR FINAL"
        else:
            raise ValueError("Debe proporcionar el nombre del receptor.")

    # Enlistar ítems: soporta lista `items` o campos planos (`cantidad`, `descripcion`, `precio`)
    raw_items = datos.get("items")
    if isinstance(raw_items, list) and len(raw_items) > 0:
        fuente_items = raw_items
    else:
        fuente_items = [
            {
                "cantidad": datos.get("cantidad", 1),
                "descripcion": datos.get("descripcion", ""),
                "precio": datos.get("precio", datos.get("precio_unitario", 0)),
                "descuento": datos.get("descuento", 0),
                "bien_o_servicio": datos.get("bien_o_servicio", "S"),
            }
        ]

    items_normalizados = []
    for idx, item in enumerate(fuente_items, start=1):
        if not isinstance(item, dict):
            continue

        descripcion = str(item.get("descripcion") or "").strip()
        # Aunque cantidad siempre es 1, soporta cualquier cantidad positiva con default 1.00
        cantidad = to_decimal(item.get("cantidad", 1))
        if cantidad <= Decimal("0.00"):
            cantidad = Decimal("1.00")

        precio_unitario = to_decimal(
            item.get("precio") if item.get("precio") is not None else item.get("precio_unitario")
        )
        descuento = to_decimal(item.get("descuento", 0))
        bien_o_servicio = str(item.get("bien_o_servicio") or "S").strip().upper()
        if bien_o_servicio not in ("B", "S"):
            bien_o_servicio = "S"

        if not descripcion:
            raise ValueError(f"La descripción del ítem #{idx} es obligatoria.")
        if precio_unitario <= Decimal("0.00"):
            raise ValueError(f"El precio del ítem #{idx} ('{descripcion}') debe ser mayor a Q 0.00.")

        precio_linea = (cantidad * precio_unitario).quantize(DECIMAL_PLACES, rounding=ROUND_HALF_UP)
        if descuento < Decimal("0.00") or descuento >= precio_linea:
            raise ValueError(f"El descuento del ítem #{idx} no es válido.")

        total_linea = (precio_linea - descuento).quantize(DECIMAL_PLACES, rounding=ROUND_HALF_UP)

        items_normalizados.append(
            {
                "descripcion": descripcion,
                "cantidad": cantidad,
                "precio_unitario": precio_unitario,
                "precio": precio_linea,
                "descuento": descuento,
                "total": total_linea,
                "bien_o_servicio": bien_o_servicio,
            }
        )

    if not items_normalizados:
        raise ValueError("Debe incluir al menos un ítem válido para facturar.")

    return {
        "nit_receptor": nit_receptor,
        "correo_receptor": correo_receptor,
        "nombre_receptor": nombre_receptor,
        "direccion_receptor": str(datos.get("direccion_receptor") or "CIUDAD").strip() or "CIUDAD",
        "codigo_postal_receptor": str(datos.get("codigo_postal_receptor") or "01001").strip() or "01001",
        "municipio_receptor": str(datos.get("municipio_receptor") or "GUATEMALA").strip() or "GUATEMALA",
        "departamento_receptor": str(datos.get("departamento_receptor") or "GUATEMALA").strip() or "GUATEMALA",
        "items": items_normalizados,
    }


# ==========================
# FUNCIÓN PRINCIPAL: GENERAR XML
# ==========================
def generar_xml_factura(datos: dict, sucursal=None) -> str:
    """
    Genera el XML de Factura Electrónica (FACT) siguiendo el estándar FEL de SAT Guatemala
    a partir de los datos enviados desde el frontend (sin requerir un Recibo).
    """
    payload = normalizar_datos_factura(datos)

    now_local = timezone.localtime(timezone.now())
    now_formatted = now_local.strftime("%Y-%m-%dT%H:%M:%S%z")
    fecha_emision_sat = now_formatted[:-2] + ":" + now_formatted[-2:]

    codigo_establecimiento = (
        getattr(sucursal, "codigo_establecimiento", None)
        or datos.get("codigo_establecimiento")
        or EMISOR_CONFIG["codigo_establecimiento_default"]
    )
    codigo_postal = (
        getattr(sucursal, "codigo_postal", None)
        or datos.get("codigo_postal")
        or EMISOR_CONFIG["codigo_postal_default"]
    )

    GTDocumento = ET.Element(
        f"{{{DTE_NS}}}GTDocumento",
        {
            "Version": "0.1",
            f"{{{XSI_NS}}}schemaLocation": f"{DTE_NS} {DTE_NS}",
        },
    )

    SAT = ET.SubElement(GTDocumento, f"{{{DTE_NS}}}SAT", {"ClaseDocumento": "dte"})
    DTE = ET.SubElement(SAT, f"{{{DTE_NS}}}DTE", {"ID": "DatosCertificados"})
    DatosEmision = ET.SubElement(DTE, f"{{{DTE_NS}}}DatosEmision", {"ID": "DatosEmision"})

    # --------------------------
    # Datos Generales
    # --------------------------
    ET.SubElement(
        DatosEmision,
        f"{{{DTE_NS}}}DatosGenerales",
        {
            "CodigoMoneda": MONEDA,
            "FechaHoraEmision": fecha_emision_sat,
            "Tipo": "FACT",
        },
    )

    # --------------------------
    # Emisor
    # --------------------------
    Emisor = ET.SubElement(
        DatosEmision,
        f"{{{DTE_NS}}}Emisor",
        {
            "AfiliacionIVA": EMISOR_CONFIG["afiliacion_iva"],
            "CodigoEstablecimiento": str(codigo_establecimiento),
            "CorreoEmisor": EMISOR_CONFIG["correo"],
            "NITEmisor": EMISOR_CONFIG["nit"],
            "NombreComercial": EMISOR_CONFIG["nombre_comercial"],
            "NombreEmisor": EMISOR_CONFIG["nombre_emisor"],
        },
    )

    DireccionEmisor = ET.SubElement(Emisor, f"{{{DTE_NS}}}DireccionEmisor")
    ET.SubElement(DireccionEmisor, f"{{{DTE_NS}}}Direccion").text = EMISOR_CONFIG["direccion"]
    ET.SubElement(DireccionEmisor, f"{{{DTE_NS}}}CodigoPostal").text = str(codigo_postal)
    ET.SubElement(DireccionEmisor, f"{{{DTE_NS}}}Municipio").text = EMISOR_CONFIG["municipio"]
    ET.SubElement(DireccionEmisor, f"{{{DTE_NS}}}Departamento").text = EMISOR_CONFIG["departamento"]
    ET.SubElement(DireccionEmisor, f"{{{DTE_NS}}}Pais").text = EMISOR_CONFIG["pais"]

    # --------------------------
    # Receptor (desde frontend)
    # --------------------------
    Receptor = ET.SubElement(
        DatosEmision,
        f"{{{DTE_NS}}}Receptor",
        {
            "CorreoReceptor": payload["correo_receptor"],
            "IDReceptor": payload["nit_receptor"],
            "NombreReceptor": payload["nombre_receptor"],
        },
    )

    DireccionReceptor = ET.SubElement(Receptor, f"{{{DTE_NS}}}DireccionReceptor")
    ET.SubElement(DireccionReceptor, f"{{{DTE_NS}}}Direccion").text = payload["direccion_receptor"]
    ET.SubElement(DireccionReceptor, f"{{{DTE_NS}}}CodigoPostal").text = payload["codigo_postal_receptor"]
    ET.SubElement(DireccionReceptor, f"{{{DTE_NS}}}Municipio").text = payload["municipio_receptor"]
    ET.SubElement(DireccionReceptor, f"{{{DTE_NS}}}Departamento").text = payload["departamento_receptor"]
    ET.SubElement(DireccionReceptor, f"{{{DTE_NS}}}Pais").text = "GT"

    # --------------------------
    # Frases
    # --------------------------
    Frases = ET.SubElement(DatosEmision, f"{{{DTE_NS}}}Frases")
    ET.SubElement(
        Frases,
        f"{{{DTE_NS}}}Frase",
        {
            "CodigoEscenario": "1",
            "TipoFrase": "1",
        },
    )

    # --------------------------
    # Items enlistados desde los datos del frontend
    # --------------------------
    Items = ET.SubElement(DatosEmision, f"{{{DTE_NS}}}Items")
    total_iva = Decimal("0.00")
    gran_total = Decimal("0.00")

    for idx, item in enumerate(payload["items"], start=1):
        monto_gravable = calculo_monto_gravable(item["total"])
        iva = calculo_monto_impuesto(item["total"])

        Item = ET.SubElement(
            Items,
            f"{{{DTE_NS}}}Item",
            {
                "BienOServicio": item["bien_o_servicio"],
                "NumeroLinea": str(idx),
            },
        )

        ET.SubElement(Item, f"{{{DTE_NS}}}Cantidad").text = f"{item['cantidad']:.2f}"
        ET.SubElement(Item, f"{{{DTE_NS}}}Descripcion").text = item["descripcion"]
        ET.SubElement(Item, f"{{{DTE_NS}}}PrecioUnitario").text = f"{item['precio_unitario']:.2f}"
        ET.SubElement(Item, f"{{{DTE_NS}}}Precio").text = f"{item['precio']:.2f}"
        ET.SubElement(Item, f"{{{DTE_NS}}}Descuento").text = f"{item['descuento']:.2f}"

        # Impuestos
        Impuestos = ET.SubElement(Item, f"{{{DTE_NS}}}Impuestos")
        Impuesto = ET.SubElement(Impuestos, f"{{{DTE_NS}}}Impuesto")
        ET.SubElement(Impuesto, f"{{{DTE_NS}}}NombreCorto").text = "IVA"
        ET.SubElement(Impuesto, f"{{{DTE_NS}}}CodigoUnidadGravable").text = "1"
        ET.SubElement(Impuesto, f"{{{DTE_NS}}}MontoGravable").text = f"{monto_gravable:.2f}"
        ET.SubElement(Impuesto, f"{{{DTE_NS}}}MontoImpuesto").text = f"{iva:.2f}"

        ET.SubElement(Item, f"{{{DTE_NS}}}Total").text = f"{item['total']:.2f}"

        total_iva += iva
        gran_total += item["total"]

    # --------------------------
    # Totales
    # --------------------------
    Totales = ET.SubElement(DatosEmision, f"{{{DTE_NS}}}Totales")
    TotalImpuestos = ET.SubElement(Totales, f"{{{DTE_NS}}}TotalImpuestos")
    ET.SubElement(
        TotalImpuestos,
        f"{{{DTE_NS}}}TotalImpuesto",
        {
            "NombreCorto": "IVA",
            "TotalMontoImpuesto": f"{total_iva:.2f}",
        },
    )
    ET.SubElement(Totales, f"{{{DTE_NS}}}GranTotal").text = f"{gran_total:.2f}"

    # Serializar XML con formato legible UTF-8
    xml_str = ET.tostring(GTDocumento, encoding="utf-8")
    pretty_xml = minidom.parseString(xml_str).toprettyxml(indent="    ", encoding="utf-8")
    return pretty_xml.decode("utf-8")


# ==========================
# GUARDAR Y CERTIFICAR XML EN FEL
# ==========================
def guardar_xml_factura(
    datos: dict,
    sucursal=None,
    nombre_archivo: str | None = None,
) -> dict:
    """
    Genera el XML FEL desde `datos`, lo guarda en `scripts/INFILE/temp/` y lo envía
    a la API FEL de INFILE para certificar y registrar en `Invoice`.

    Retorna un diccionario con:
        - ok (bool): True si fue certificada exitosamente por INFILE
        - ruta_xml (str): ruta del XML generado en temp/
        - respuesta_api (dict): respuesta íntegra de FELApiClient
        - uuid (str | None): número de autorización FEL
        - serie (str | None): serie de autorización FEL
        - factura_id (int | None): ID del registro creado en Invoice
        - numero_factura (int | None): correlativo de Invoice
        - url_pdf (str | None): enlace directo al PDF certificado en FEEL
    """
    payload = normalizar_datos_factura(datos)

    base_dir = Path(__file__).resolve().parent
    temp_dir = base_dir / "temp"
    temp_dir.mkdir(parents=True, exist_ok=True)

    if not nombre_archivo:
        timestamp = timezone.localtime(timezone.now()).strftime("%Y%m%d_%H%M%S")
        nit_limpio = payload["nit_receptor"]
        nombre_archivo = f"factura_{nit_limpio}_{timestamp}.xml"

    ruta_archivo = temp_dir / nombre_archivo

    # 1. Generar XML
    xml_content = generar_xml_factura(datos, sucursal=sucursal)

    # 2. Guardar respaldo local del XML generado
    ruta_archivo.write_text(xml_content, encoding="utf-8")

    # 3. Enviar a la API FEL (sin recibo)
    fel_client = FELApiClient()
    respuesta_api = fel_client.enviar_xml_manual(
        xml_content=xml_content,
        datos_receptor={
            "nit_receptor": payload["nit_receptor"],
            "nombre_receptor": payload["nombre_receptor"],
            "correo_receptor": payload["correo_receptor"],
        },
        sucursal=sucursal,
    )

    es_exitosa = isinstance(respuesta_api, dict) and respuesta_api.get("resultado") is True
    return {
        "ok": es_exitosa,
        "ruta_xml": str(ruta_archivo),
        "respuesta_api": respuesta_api,
        "uuid": respuesta_api.get("uuid") if es_exitosa else None,
        "serie": respuesta_api.get("serie") if es_exitosa else None,
        "factura_id": respuesta_api.get("factura_id") if es_exitosa else None,
        "numero_factura": respuesta_api.get("numero_factura") if es_exitosa else None,
        "url_pdf": respuesta_api.get("url_pdf") if es_exitosa else None,
    }
