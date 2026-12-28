import json
from decimal import Decimal

import requests
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

# Decoradores
from project.decorador import usuario_activo

# Modelos
from apps.financings.models import Credit, Disbursement
from apps.subsidiaries.models import Subsidiary

# Formato y permisos
from apps.financings.formato import formatear_numero
from scripts.recoleccion_permisos import recorrer_los_permisos_usuario

# Bitácora
from apps.actividades.utils import log_system_event, log_user_action

# Facturación FEL manual (sin recibo)
from scripts.INFILE.consulta_nit import consulta_receptor
from scripts.INFILE.fact_manual import (
    guardar_xml_factura,
    normalizar_nit,
    to_decimal,
)

DESCRIPCION_COMISION_DEFAULT = "Comisión por crédito otorgado"
FORMA_DESEMBOLSO_COMISION = "COMISIÓN POR CRÉDITO OTORGADO"

CONCEPTOS_GASTOS_ADMIN = [
    {
        "codigo": "documento_acta",
        "nombre": "Cobro por Documento de Acta",
        "monto": Decimal("25.00"),
        "monto_iso": "25.00",
        "monto_fmt": "25.00",
    },
    {
        "codigo": "reconocimiento_deuda",
        "nombre": "Cobro por Documento de Reconocimiento de Deuda",
        "monto": Decimal("100.00"),
        "monto_iso": "100.00",
        "monto_fmt": "100.00",
    },
]
CONCEPTOS_GASTOS_ADMIN_MAP = {item["codigo"]: item for item in CONCEPTOS_GASTOS_ADMIN}


def _obtener_conceptos_seleccionados(request, payload) -> list[str]:
    """Obtiene la lista ordenada y sin duplicados de códigos de conceptos válidos seleccionados."""
    if isinstance(payload, dict) and "conceptos" in payload:
        raw = payload.get("conceptos")
        if isinstance(raw, list):
            candidatos = [str(c).strip() for c in raw]
        elif raw:
            candidatos = [str(raw).strip()]
        else:
            candidatos = []
    elif hasattr(request.POST, "getlist"):
        candidatos = [str(c).strip() for c in request.POST.getlist("conceptos")]
    else:
        candidatos = []

    seleccionados = []
    for item in CONCEPTOS_GASTOS_ADMIN:
        if item["codigo"] in candidatos and item["codigo"] not in seleccionados:
            seleccionados.append(item["codigo"])
    return seleccionados


def _obtener_monto_pendiente_desembolsar(credito: Credit) -> Decimal:
    """
    Obtiene el saldo pendiente por desembolsar del crédito.
    Toma el `monto_total_desembolso` del último desembolso registrado;
    si aún no existen desembolsos, usa el `monto` total del crédito.
    """
    ultimo_desembolso = (
        Disbursement.objects.filter(credit_id=credito).order_by("-id").first()
    )
    if ultimo_desembolso is not None and ultimo_desembolso.monto_total_desembolso is not None:
        return Decimal(ultimo_desembolso.monto_total_desembolso)
    return Decimal(credito.monto or 0)


def _extraer_error_fel(respuesta_api) -> str:
    """Extrae un mensaje de error legible desde la respuesta de FELApiClient / INFILE."""
    if not isinstance(respuesta_api, dict):
        return "La API de certificación FEL devolvió una respuesta inválida."

    errores = respuesta_api.get("descripcion_errores")
    if isinstance(errores, list) and errores:
        mensajes = []
        for err in errores:
            if isinstance(err, dict):
                msg = err.get("mensaje_error") or err.get("mensaje") or str(err)
                mensajes.append(str(msg).strip())
            elif err:
                mensajes.append(str(err).strip())
        if mensajes:
            return " | ".join(mensajes)

    for clave in ("descripcion", "message", "mensaje", "error", "detail"):
        valor = respuesta_api.get(clave)
        if valor:
            return str(valor).strip()

    return "No fue posible certificar la factura electrónica en FEL."


def _es_peticion_ajax(request) -> bool:
    return (
        request.headers.get("X-Requested-With") == "XMLHttpRequest"
        or "application/json" in (request.content_type or "")
    )


def _leer_payload_post(request) -> dict:
    if "application/json" in (request.content_type or ""):
        try:
            body = json.loads(request.body.decode("utf-8") or "{}")
            return body if isinstance(body, dict) else {}
        except (ValueError, UnicodeDecodeError):
            return {}
    return request.POST


@login_required
@usuario_activo
def agregar_comision_gastos_administrativos(request, id):
    """
    Vista para registrar y facturar en FEL un solo ítem correspondiente a la
    comisión de gastos administrativos de un crédito (`Disbursement.gastos_administrativos`).

    - Precarga los datos del receptor desde el cliente del crédito.
    - Descripción por defecto: "Comisión por crédito otorgado" y cantidad fija = 1.
    - Al certificarse la factura en FEL, crea el registro en `Disbursement`
      restando el monto al saldo total pendiente para desembolsar.
    """
    credito = get_object_or_404(
        Credit.objects.select_related("customer_id", "sucursal"),
        id=id,
    )
    cliente = credito.customer_id

    sucursal = credito.sucursal
    if sucursal is None:
        sucursal_id = request.session.get("sucursal_id")
        if sucursal_id:
            sucursal = Subsidiary.objects.filter(id=sucursal_id).first()

    monto_pendiente = _obtener_monto_pendiente_desembolsar(credito)

    # Valores iniciales precargados del cliente receptor
    nit_inicial = normalizar_nit(cliente.number_nit) if cliente and cliente.number_nit else "CF"
    nombre_inicial = cliente.get_full_name().strip() if cliente else ""
    correo_inicial = (getattr(cliente, "email", "") or "").strip()

    def build_context(form_values=None, error_message=None):
        vals = form_values or {
            "nit_receptor": nit_inicial,
            "nombre_receptor": nombre_inicial,
            "correo_receptor": correo_inicial,
            "cantidad": "1",
            "descripcion": DESCRIPCION_COMISION_DEFAULT,
            "precio": "0.00",
            "conceptos": [],
        }
        return {
            "title": f"Comisión de Gastos Administrativos - {credito.codigo_credito or credito.id}",
            "credito": credito,
            "cliente": cliente,
            "sucursal": sucursal,
            "monto_credito": credito.monto,
            "monto_credito_fmt": formatear_numero(credito.monto),
            "monto_pendiente": monto_pendiente,
            "monto_pendiente_iso": f"{monto_pendiente:.2f}",
            "monto_pendiente_fmt": formatear_numero(monto_pendiente),
            "puede_registrar": (not credito.is_paid_off) and (monto_pendiente > Decimal("0.00")),
            "conceptos_gastos_admin": CONCEPTOS_GASTOS_ADMIN,
            "form_values": vals,
            "error_message": error_message,
            "permisos": recorrer_los_permisos_usuario(request),
            "detail_credit_url": reverse("financings:detail_credit", args=[credito.id]),
        }

    if request.method == "GET":
        return render(
            request,
            "financings/disbursement/comision_gastos_admin.html",
            build_context(),
        )

    # ---------------- POST ----------------
    es_ajax = _es_peticion_ajax(request)
    payload = _leer_payload_post(request)

    nit_raw = payload.get("nit_receptor", nit_inicial)
    nit_receptor = normalizar_nit(nit_raw)
    nombre_receptor = str(payload.get("nombre_receptor") or "").strip()
    correo_receptor = str(payload.get("correo_receptor") or "").strip()
    descripcion = (
        str(payload.get("descripcion") or DESCRIPCION_COMISION_DEFAULT).strip()
        or DESCRIPCION_COMISION_DEFAULT
    )
    conceptos_seleccionados = _obtener_conceptos_seleccionados(request, payload)
    precio = sum(
        (CONCEPTOS_GASTOS_ADMIN_MAP[codigo]["monto"] for codigo in conceptos_seleccionados),
        Decimal("0.00"),
    ).quantize(Decimal("0.01"))
    nombres_conceptos = [
        f"{CONCEPTOS_GASTOS_ADMIN_MAP[c]['nombre']} (Q {CONCEPTOS_GASTOS_ADMIN_MAP[c]['monto_fmt']})"
        for c in conceptos_seleccionados
    ]
    descripcion_gastos_administrativos = [
        {
            "detalle": CONCEPTOS_GASTOS_ADMIN_MAP[c]["nombre"],
            "Valor": (
                int(CONCEPTOS_GASTOS_ADMIN_MAP[c]["monto"])
                if CONCEPTOS_GASTOS_ADMIN_MAP[c]["monto"] == int(CONCEPTOS_GASTOS_ADMIN_MAP[c]["monto"])
                else float(CONCEPTOS_GASTOS_ADMIN_MAP[c]["monto"])
            ),
        }
        for c in conceptos_seleccionados
    ]

    form_values = {
        "nit_receptor": nit_receptor,
        "nombre_receptor": nombre_receptor,
        "correo_receptor": correo_receptor,
        "cantidad": "1",
        "descripcion": descripcion,
        "precio": f"{precio:.2f}",
        "conceptos": conceptos_seleccionados,
    }

    def responder_error(mensaje: str, status: int = 400):
        if es_ajax:
            return JsonResponse({"ok": False, "error": mensaje}, status=status)
        messages.error(request, mensaje)
        return render(
            request,
            "financings/disbursement/comision_gastos_admin.html",
            build_context(form_values=form_values, error_message=mensaje),
            status=status,
        )

    # Validaciones de negocio
    if credito.is_paid_off:
        return responder_error("Este crédito ya se encuentra cancelado; no es posible registrar desembolsos.")

    if monto_pendiente <= Decimal("0.00"):
        return responder_error("El crédito ya no tiene monto disponible pendiente para desembolsar.")

    if not nombre_receptor:
        return responder_error("Debe ingresar el nombre del receptor para emitir la factura.")

    if not conceptos_seleccionados or precio <= Decimal("0.00"):
        return responder_error("Debe seleccionar al menos un concepto de cobro para facturar.")

    if precio > monto_pendiente:
        return responder_error(
            f"El monto de gastos administrativos (Q {formatear_numero(precio)}) "
            f"no puede ser mayor al monto pendiente para desembolsar (Q {formatear_numero(monto_pendiente)})."
        )

    # Validar NIT ante SAT cuando no sea Consumidor Final (CF)
    if nit_receptor != "CF":
        try:
            resultado_consulta = consulta_receptor(nit_receptor)
            nit_valido = resultado_consulta.get('resultado_evaluacion', False)
        except Exception:
            nit_valido = False

        if not nit_valido:
            return responder_error(
                f"El NIT '{nit_receptor}' no es válido ante SAT. Verifique el número o utilice 'CF' si corresponde."
            )

    # Datos del único ítem a facturar en FEL
    datos_factura = {
        "nit_receptor": nit_receptor,
        "correo_receptor": correo_receptor,
        "nombre_receptor": nombre_receptor,
        "cantidad": 1,
        "descripcion": descripcion,
        "precio": precio,
    }

    try:
        resultado_fel = guardar_xml_factura(datos_factura, sucursal=sucursal)
    except ValueError as exc:
        log_system_event(
            "Error de validación/configuración al facturar comisión de gastos administrativos",
            "ERROR",
            "apps.financings.views.desembolso.comision.agregar_comision_gastos_administrativos",
            "Facturación",
            str(exc),
            {"credit_id": credito.id, "precio": str(precio), "nit_receptor": nit_receptor},
        )
        return responder_error(f"Error de configuración o validación FEL: {exc}", status=400)
    except requests.exceptions.RequestException as exc:
        log_system_event(
            "Error de conexión con API FEL al facturar comisión de gastos administrativos",
            "ERROR",
            "apps.financings.views.desembolso.comision.agregar_comision_gastos_administrativos",
            "Facturación",
            str(exc),
            {"credit_id": credito.id, "precio": str(precio)},
        )
        return responder_error(
            "No se pudo conectar con el servicio de certificación FEL. Intente nuevamente.",
            status=502,
        )
    except Exception as exc:
        log_system_event(
            "Error inesperado al facturar comisión de gastos administrativos",
            "ERROR",
            "apps.financings.views.desembolso.comision.agregar_comision_gastos_administrativos",
            "Facturación",
            str(exc),
            {"credit_id": credito.id, "precio": str(precio)},
        )
        return responder_error(f"Ocurrió un error inesperado al certificar la factura: {exc}", status=500)

    if not resultado_fel.get("ok"):
        detalle_error = _extraer_error_fel(resultado_fel.get("respuesta_api"))
        log_system_event(
            "Certificación FEL rechazada para comisión de gastos administrativos",
            "WARNING",
            "apps.financings.views.desembolso.comision.agregar_comision_gastos_administrativos",
            "Facturación",
            detalle_error,
            {"credit_id": credito.id, "respuesta_api": resultado_fel.get("respuesta_api")},
        )
        return responder_error(f"La factura no fue certificada por FEL: {detalle_error}", status=400)

    # Factura certificada con éxito -> Registrar Disbursement y descontar del monto por desembolsar
    uuid_fel = resultado_fel.get("uuid") or ""
    serie_fel = resultado_fel.get("serie") or ""
    numero_fel = resultado_fel.get("numero_factura") or ""
    url_pdf = resultado_fel.get("url_pdf") or (
        f"https://report.feel.com.gt/ingfacereport/ingfacereport_documento?uuid={uuid_fel}"
        if uuid_fel
        else ""
    )

    detalle_conceptos = f" [{', '.join(nombres_conceptos)}]" if nombres_conceptos else ""
    descripcion_desembolso = (
        f"{descripcion}{detalle_conceptos} | Factura FEL UUID: {uuid_fel}"
        if uuid_fel
        else f"{descripcion}{detalle_conceptos}"
    )

    try:
        with transaction.atomic():
            pendiente_actual = _obtener_monto_pendiente_desembolsar(credito)
            nuevo_pendiente = (pendiente_actual - precio).quantize(Decimal("0.01"))
            if nuevo_pendiente < Decimal("0.00"):
                nuevo_pendiente = Decimal("0.00")

            desembolso = Disbursement(
                credit_id=credito,
                forma_desembolso=FORMA_DESEMBOLSO_COMISION,
                monto_credito=credito.monto,
                gastos_administrativos=precio,
                descripcion_gastos_administrativos=descripcion_gastos_administrativos,
                total_gastos=precio,
                monto_desembolsado=Decimal("0.00"),
                monto_total_desembolso=nuevo_pendiente,
                total_t=nuevo_pendiente,
                description=descripcion_desembolso,
            )
            desembolso.save()
            desembolso.refresh_from_db()
    except Exception as exc:
        log_system_event(
            "Factura FEL certificada pero falló el registro del desembolso de gastos administrativos",
            "ERROR",
            "apps.financings.views.desembolso.comision.agregar_comision_gastos_administrativos",
            "Desembolsos",
            str(exc),
            {"credit_id": credito.id, "uuid": uuid_fel, "precio": str(precio)},
        )
        return responder_error(
            f"La factura FEL fue certificada (UUID: {uuid_fel}), pero ocurrió un error al guardar el desembolso: {exc}",
            status=500,
        )

    try:
        log_user_action(
            user=request.user,
            action="Registro de comisión de gastos administrativos con factura FEL",
            details=(
                f"Crédito {credito.codigo_credito or credito.id} | "
                f"Monto: Q {formatear_numero(precio)} | "
                f"Nuevo pendiente a desembolsar: Q {formatear_numero(desembolso.monto_total_desembolso)} | "
                f"UUID FEL: {uuid_fel}"
            ),
            request=request,
            category_name="Desembolsos",
            metadata={
                "credit_id": credito.id,
                "disbursement_id": desembolso.id,
                "gastos_administrativos": str(precio),
                "conceptos": conceptos_seleccionados,
                "descripcion_gastos_administrativos": descripcion_gastos_administrativos,
                "monto_total_desembolso": str(desembolso.monto_total_desembolso),
                "uuid_fel": uuid_fel,
                "factura_id": resultado_fel.get("factura_id"),
            },
        )
    except Exception:
        pass

    redirect_url = reverse("financings:detail_credit", args=[credito.id])

    if es_ajax:
        return JsonResponse(
            {
                "ok": True,
                "message": "Comisión de gastos administrativos registrada y facturada correctamente.",
                "disbursement_id": desembolso.id,
                "monto_comision": str(precio),
                "monto_comision_fmt": formatear_numero(precio),
                "descripcion_gastos_administrativos": descripcion_gastos_administrativos,
                "nuevo_monto_desembolsar": str(desembolso.monto_total_desembolso),
                "nuevo_monto_desembolsar_fmt": formatear_numero(desembolso.monto_total_desembolso),
                "uuid": uuid_fel,
                "serie": serie_fel,
                "numero_factura": numero_fel,
                "factura_id": resultado_fel.get("factura_id"),
                "url_pdf": url_pdf,
                "redirect_url": redirect_url,
            },
            status=201,
        )

    messages.success(
        request,
        f"Comisión de gastos administrativos por Q {formatear_numero(precio)} registrada y facturada correctamente (UUID: {uuid_fel}).",
    )
    return redirect(redirect_url)
