from decimal import Decimal
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q, Sum
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from apps.actividades.utils import log_user_action
from apps.financings.formato import formatear_numero
from project.decorador import usuario_activo
from project.telegram_bot import send_telegram_dispositivo_revocado
from scripts.recoleccion_permisos import recorrer_los_permisos_usuario

from apps.movil.models import (
    CierreCajaCobrador,
    Dispositivo,
    DocumentoNotificacionCliente,
)
from apps.movil.permissions import ROLES_SUPERVISOR_MOVIL
from apps.movil.services import procesar_validacion_boleta, recalcular_cierre_caja
from apps.movil.views.ubicacion import construir_snapshot_ubicaciones_activas


def _centavos_a_fmt(centavos) -> str:
    valor = (Decimal(centavos or 0) / Decimal("100")).quantize(Decimal("0.01"))
    return formatear_numero(valor)


def _es_supervisor_web(user) -> bool:
    if not user or not user.is_authenticated:
        return False
    if getattr(user, "is_superuser", False):
        return True
    role_name = getattr(getattr(user, "rol", None), "role_name", None)
    return role_name in ROLES_SUPERVISOR_MOVIL


def _solo_supervisor_web(view_func):
    @login_required
    @usuario_activo
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not _es_supervisor_web(request.user):
            if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                return JsonResponse(
                    {"ok": False, "error": "No tiene permisos para acceder al panel móvil."},
                    status=403,
                )
            messages.error(request, "No tiene permisos para acceder a la administración de la app móvil.")
            return HttpResponseForbidden("Acceso restringido a Administradores, Programadores o Secretari@.")
        return view_func(request, *args, **kwargs)

    return _wrapped


def _nav_contadores() -> dict:
    return {
        "nav_boletas_pendientes": DocumentoNotificacionCliente.objects.filter(
            estado_validacion=DocumentoNotificacionCliente.VAL_PENDIENTE
        ).count(),
        "nav_dispositivos_activos": Dispositivo.objects.filter(revocado=False).count(),
    }


# =========================================================================
# 1. BANDEJA DE VALIDACIÓN DE BOLETAS MÓVILES
# =========================================================================
@_solo_supervisor_web
def panel_boletas_movil(request):
    estado = (request.GET.get("estado") or "PENDIENTE").upper()
    q = (request.GET.get("q") or "").strip()

    qs = (
        DocumentoNotificacionCliente.objects.select_related(
            "cobro",
            "cobro__cobrador",
            "cobro__cliente",
            "cobro__credito",
            "cobro__cuota",
            "cobro__sucursal",
            "validado_por",
            "pago_vinculado",
        )
        .order_by("-creado_en")
    )

    if estado in ("PENDIENTE", "VALIDADA", "RECHAZADA"):
        qs = qs.filter(estado_validacion=estado)

    if q:
        qs = qs.filter(
            Q(numero_referencia__icontains=q)
            | Q(cobro__cliente__first_name__icontains=q)
            | Q(cobro__cliente__last_name__icontains=q)
            | Q(cobro__credito__codigo_credito__icontains=q)
            | Q(cobro__cobrador__first_name__icontains=q)
            | Q(cobro__cobrador__last_name__icontains=q)
            | Q(cobro__cobrador__username__icontains=q)
        )

    hoy = timezone.localtime(timezone.now()).date()
    pendientes_qs = DocumentoNotificacionCliente.objects.filter(
        estado_validacion=DocumentoNotificacionCliente.VAL_PENDIENTE
    )
    monto_pendiente_centavos = (
        pendientes_qs.aggregate(total=Sum("cobro__monto_centavos"))["total"] or 0
    )

    boletas = list(qs[:200])
    for b in boletas:
        b.monto_fmt = _centavos_a_fmt(b.cobro.monto_centavos)
        b.url_img = b.get_url_imagen()

    context = {
        "title": "App Móvil · Validación de Boletas",
        "tab_activo": "boletas",
        "boletas": boletas,
        "estado_filtro": estado,
        "q": q,
        "kpi_pendientes": pendientes_qs.count(),
        "kpi_monto_pendiente_fmt": _centavos_a_fmt(monto_pendiente_centavos),
        "kpi_validadas_hoy": DocumentoNotificacionCliente.objects.filter(
            estado_validacion=DocumentoNotificacionCliente.VAL_VALIDADA,
            validado_at__date=hoy,
        ).count(),
        "kpi_rechazadas": DocumentoNotificacionCliente.objects.filter(
            estado_validacion=DocumentoNotificacionCliente.VAL_RECHAZADA
        ).count(),
        "permisos": recorrer_los_permisos_usuario(request),
        **_nav_contadores(),
    }
    return render(request, "movil/boletas_list.html", context)


@_solo_supervisor_web
@require_POST
def accion_boleta_movil(request, boleta_id):
    boleta = get_object_or_404(
        DocumentoNotificacionCliente.objects.select_related(
            "cobro", "cobro__cobrador", "cobro__credito", "cobro__cliente", "cobro__sucursal"
        ),
        id=boleta_id,
    )
    es_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"

    accion = (request.POST.get("accion") or "").strip().upper()
    motivo = (request.POST.get("motivo_rechazo") or "").strip()

    if accion not in ("VALIDAR", "RECHAZAR"):
        msg = "Acción no válida."
        if es_ajax:
            return JsonResponse({"ok": False, "error": msg}, status=400)
        messages.error(request, msg)
        return redirect("movil_web:boletas_list")

    if accion == "RECHAZAR" and not motivo:
        msg = "Debe ingresar el motivo del rechazo para notificar al cobrador."
        if es_ajax:
            return JsonResponse({"ok": False, "error": msg}, status=400)
        messages.error(request, msg)
        return redirect("movil_web:boletas_list")

    boleta, cobro, pago_creado = procesar_validacion_boleta(
        boleta=boleta,
        usuario_validador=request.user,
        accion=accion,
        motivo_rechazo=motivo,
        crear_pago=True,
        request=request,
    )

    if accion == "VALIDAR":
        msg = f"Boleta #{boleta.id} (Ref. {boleta.numero_referencia}) validada correctamente."
        if pago_creado and boleta.pago_vinculado_id:
            msg += f" Se registró el Pago #{boleta.pago_vinculado_id} en financings."
    else:
        msg = f"Boleta #{boleta.id} rechazada. El cobro regresó a SIN_CONVERTIR."

    if es_ajax:
        return JsonResponse(
            {
                "ok": True,
                "message": msg,
                "estado_validacion": boleta.estado_validacion,
                "estado_conversion": cobro.estado_conversion,
                "pago_vinculado_id": boleta.pago_vinculado_id,
            }
        )

    messages.success(request, msg)
    return redirect("movil_web:boletas_list")


# =========================================================================
# 2. MONITOR DE CIERRES DE CAJA POR COBRADOR
# =========================================================================
@_solo_supervisor_web
def panel_cierres_movil(request):
    hoy = timezone.localtime(timezone.now()).date()
    fecha_raw = (request.GET.get("fecha") or "").strip()
    fecha_filtro = parse_date(fecha_raw) if fecha_raw else hoy
    if fecha_filtro is None:
        fecha_filtro = hoy

    estado = (request.GET.get("estado") or "TODOS").upper()
    q = (request.GET.get("q") or "").strip()

    qs = (
        CierreCajaCobrador.objects.filter(fecha=fecha_filtro)
        .select_related("cobrador", "sucursal")
        .order_by("cobrador__first_name", "cobrador__username")
    )
    if estado in ("ABIERTO", "CERRADO", "CONCILIADO"):
        qs = qs.filter(estado=estado)
    if q:
        qs = qs.filter(
            Q(cobrador__first_name__icontains=q)
            | Q(cobrador__last_name__icontains=q)
            | Q(cobrador__username__icontains=q)
            | Q(sucursal__nombre__icontains=q)
        )

    cierres = list(qs)
    tot_pendiente = 0
    tot_tramite = 0
    tot_depositos = 0
    tot_convertido = 0

    for c in cierres:
        tot_pendiente += c.efectivo_pendiente_centavos or 0
        tot_tramite += c.en_tramite_deposito_centavos or 0
        tot_depositos += c.depositos_centavos or 0
        tot_convertido += c.convertido_centavos or 0

        c.efectivo_pendiente_fmt = _centavos_a_fmt(c.efectivo_pendiente_centavos)
        c.en_tramite_fmt = _centavos_a_fmt(c.en_tramite_deposito_centavos)
        c.depositos_fmt = _centavos_a_fmt(c.depositos_centavos)
        c.convertido_fmt = _centavos_a_fmt(c.convertido_centavos)

    context = {
        "title": "App Móvil · Cierres de Caja",
        "tab_activo": "cierres",
        "cierres": cierres,
        "fecha_filtro": fecha_filtro.strftime("%Y-%m-%d"),
        "estado_filtro": estado,
        "q": q,
        "kpi_pendiente_fmt": _centavos_a_fmt(tot_pendiente),
        "kpi_tramite_fmt": _centavos_a_fmt(tot_tramite),
        "kpi_depositos_fmt": _centavos_a_fmt(tot_depositos),
        "kpi_convertido_fmt": _centavos_a_fmt(tot_convertido),
        "permisos": recorrer_los_permisos_usuario(request),
        **_nav_contadores(),
    }
    return render(request, "movil/cierres_list.html", context)


@_solo_supervisor_web
@require_POST
def accion_cierre_movil(request, cierre_id):
    cierre = get_object_or_404(CierreCajaCobrador.objects.select_related("cobrador"), id=cierre_id)
    accion = (request.POST.get("accion") or "").strip().upper()
    es_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"

    if accion == "RECALCULAR":
        cierre = recalcular_cierre_caja(cierre.cobrador, fecha=cierre.fecha)
        msg = f"Cierre de {cierre.cobrador.get_full_name()} ({cierre.fecha}) recalculado correctamente."
    elif accion in ("CERRAR", "CONCILIAR", "REABRIR"):
        mapa = {
            "CERRAR": CierreCajaCobrador.ESTADO_CERRADO,
            "CONCILIAR": CierreCajaCobrador.ESTADO_CONCILIADO,
            "REABRIR": CierreCajaCobrador.ESTADO_ABIERTO,
        }
        cierre.estado = mapa[accion]
        cierre.save(update_fields=["estado", "actualizado_en"])
        msg = f"Estado del cierre actualizado a {cierre.estado}."
        try:
            log_user_action(
                user=request.user,
                action=f"CIERRE_CAJA_MOVIL_{accion}",
                details=f"Cierre {cierre.fecha} de {cierre.cobrador} actualizado a {cierre.estado}.",
                request=request,
                category_name="Caja",
                metadata={"cierre_id": cierre.id, "estado": cierre.estado},
            )
        except Exception:
            pass
    else:
        if es_ajax:
            return JsonResponse({"ok": False, "error": "Acción no válida."}, status=400)
        messages.error(request, "Acción no válida.")
        return redirect("movil_web:cierres_list")

    if es_ajax:
        return JsonResponse({"ok": True, "message": msg, "estado": cierre.estado})

    messages.success(request, msg)
    return redirect(f"{request.META.get('HTTP_REFERER') or '/movil/cierres/'}")


# =========================================================================
# 3. GESTIÓN DE DISPOSITIVOS MÓVILES Y RESTABLECIMIENTO DE PIN
# =========================================================================
@_solo_supervisor_web
def panel_dispositivos_movil(request):
    estado = (request.GET.get("estado") or "TODOS").upper()
    q = (request.GET.get("q") or "").strip()

    qs = Dispositivo.objects.select_related("cobrador", "cobrador__rol", "cobrador__sucursal", "revocado_por").order_by(
        "-ultimo_acceso"
    )
    if estado == "ACTIVOS":
        qs = qs.filter(revocado=False)
    elif estado == "REVOCADOS":
        qs = qs.filter(revocado=True)

    if q:
        qs = qs.filter(
            Q(nombre__icontains=q)
            | Q(device_id__icontains=q)
            | Q(cobrador__first_name__icontains=q)
            | Q(cobrador__last_name__icontains=q)
            | Q(cobrador__username__icontains=q)
        )

    context = {
        "title": "App Móvil · Dispositivos y PIN",
        "tab_activo": "dispositivos",
        "dispositivos": list(qs[:200]),
        "estado_filtro": estado,
        "q": q,
        "kpi_total": Dispositivo.objects.count(),
        "kpi_activos": Dispositivo.objects.filter(revocado=False).count(),
        "kpi_revocados": Dispositivo.objects.filter(revocado=True).count(),
        "kpi_con_pin": Dispositivo.objects.exclude(pin_hash="").filter(requiere_cambio_pin=False).count(),
        "permisos": recorrer_los_permisos_usuario(request),
        **_nav_contadores(),
    }
    return render(request, "movil/dispositivos_list.html", context)


@_solo_supervisor_web
@require_POST
def accion_dispositivo_movil(request, pk):
    disp = get_object_or_404(Dispositivo.objects.select_related("cobrador"), pk=pk)
    accion = (request.POST.get("accion") or "").strip().upper()
    es_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"

    if accion == "REVOCAR":
        disp.revocado = True
        disp.revocado_en = timezone.now()
        disp.revocado_por = request.user
        disp.save(update_fields=["revocado", "revocado_en", "revocado_por"])
        msg = f"Dispositivo de {disp.cobrador.get_full_name()} revocado correctamente."
        try:
            send_telegram_dispositivo_revocado(disp, request.user)
        except Exception:
            pass
    elif accion == "REACTIVAR":
        disp.revocado = False
        disp.revocado_en = None
        disp.revocado_por = None
        disp.save(update_fields=["revocado", "revocado_en", "revocado_por"])
        msg = f"Dispositivo de {disp.cobrador.get_full_name()} reactivado."
        try:
            send_telegram_dispositivo_revocado(disp, request.user)
        except Exception:
            pass
    elif accion == "RESTABLECER_PIN":
        disp.pin_salt = ""
        disp.pin_hash = ""
        disp.pin_configurado_en = None
        disp.requiere_cambio_pin = True
        disp.save(update_fields=["pin_salt", "pin_hash", "pin_configurado_en", "requiere_cambio_pin"])
        msg = f"PIN restablecido para {disp.cobrador.get_full_name()}. Deberá crear uno nuevo en su próximo inicio de sesión."
    else:
        if es_ajax:
            return JsonResponse({"ok": False, "error": "Acción no válida."}, status=400)
        messages.error(request, "Acción no válida.")
        return redirect("movil_web:dispositivos_list")

    try:
        log_user_action(
            user=request.user,
            action=f"DISPOSITIVO_MOVIL_{accion}",
            details=msg,
            request=request,
            category_name="Seguridad",
            metadata={"dispositivo_id": disp.id, "device_id": str(disp.device_id)},
        )
    except Exception:
        pass

    if es_ajax:
        return JsonResponse({"ok": True, "message": msg})

    messages.success(request, msg)
    return redirect("movil_web:dispositivos_list")


# =========================================================================
# 4. MAPA EN VIVO DE COBRADORES ACTIVOS Y RUTA DEL DÍA
# =========================================================================
@_solo_supervisor_web
def panel_mapa_movil(request):
    hoy = timezone.localtime(timezone.now()).date()
    ubicaciones = construir_snapshot_ubicaciones_activas()

    context = {
        "title": "App Móvil · Mapa en Vivo",
        "tab_activo": "mapa",
        "hoy_iso": hoy.strftime("%Y-%m-%d"),
        "kpi_con_ubicacion": len(ubicaciones),
        "kpi_en_linea": sum(1 for u in ubicaciones if u["estado_presencia"] == "EN_LINEA"),
        "kpi_recientes": sum(1 for u in ubicaciones if u["estado_presencia"] == "RECIENTE"),
        "url_api_activas": reverse("movil:ubicaciones_activas"),
        "permisos": recorrer_los_permisos_usuario(request),
        **_nav_contadores(),
    }
    return render(request, "movil/mapa_activos.html", context)
