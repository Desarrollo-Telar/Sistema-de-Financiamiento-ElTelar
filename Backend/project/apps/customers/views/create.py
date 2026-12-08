import hmac
import json
import secrets
import uuid
from datetime import datetime, timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

# Models
from apps.customers.models import CreditCounselor, Customer, ImmigrationStatus
from apps.subsidiaries.models import Subsidiary

# Decoradores
from project.decorador import permiso_requerido

# Formularios
from apps.addresses.forms import AddressForms
from apps.customers.forms import CustomerForm

# Scripts y correos
from project.send_mail import send_email_code_verification_admins
from scripts.recoleccion_permisos import recorrer_los_permisos_usuario

# Historial y bitácora
from apps.actividades.utils import log_system_event, log_user_action


SESSION_SKIP_EVAL_KEY = "customer_skip_eval_auth"
CODE_TTL_MINUTES = 15
MAX_CODE_ATTEMPTS = 5
RESEND_COOLDOWN_SECONDS = 30
ROL_ASESOR_CREDITO = "Asesor de Crédito"


def _es_rol_asesor(user) -> bool:
    """Retorna True únicamente si el usuario autenticado tiene rol 'Asesor de Crédito'."""
    rol = getattr(user, "rol", None)
    return getattr(rol, "role_name", None) == ROL_ASESOR_CREDITO


def _obtener_sucursal_actual(request):
    sucursal_id = request.session.get("sucursal_id")
    if sucursal_id:
        suc = Subsidiary.objects.filter(id=sucursal_id).first()
        if suc is not None:
            return suc
    return getattr(request.user, "sucursal", None)


def _leer_estado_codigo_sesion(request):
    """
    Lee y valida vigencia del estado del código de autorización almacenado en sesión.
    Si está expirado o pertenece a otro usuario, lo elimina y retorna None.
    """
    data = request.session.get(SESSION_SKIP_EVAL_KEY)
    if not isinstance(data, dict):
        return None

    if data.get("user_id") != request.user.id:
        request.session.pop(SESSION_SKIP_EVAL_KEY, None)
        return None

    expires_raw = data.get("expires_at")
    try:
        expires_at = datetime.fromisoformat(expires_raw)
        if timezone.is_naive(expires_at):
            expires_at = timezone.make_aware(expires_at, timezone.get_current_timezone())
    except (TypeError, ValueError):
        request.session.pop(SESSION_SKIP_EVAL_KEY, None)
        return None

    if timezone.now() > expires_at:
        request.session.pop(SESSION_SKIP_EVAL_KEY, None)
        return None

    return data


def _leer_body_json_o_post(request) -> dict:
    if "application/json" in (request.content_type or ""):
        try:
            body = json.loads(request.body.decode("utf-8") or "{}")
            return body if isinstance(body, dict) else {}
        except (ValueError, UnicodeDecodeError):
            return {}
    return request.POST


# ----- API AJAX: SOLICITAR CÓDIGO PARA OMITIR EVALUACIÓN PREVIA (SOLO ASESOR) ----- #
@login_required
@permiso_requerido("puede_crear_informacion_personal_cliente")
@require_POST
def solicitar_codigo_omitir_evaluacion(request):
    if not _es_rol_asesor(request.user):
        return JsonResponse(
            {
                "ok": False,
                "error": "Esta opción solo está habilitada para usuarios con rol de Asesor de Crédito.",
            },
            status=403,
        )

    estado_previo = _leer_estado_codigo_sesion(request)
    if estado_previo and estado_previo.get("requested_at"):
        try:
            solicitado_en = datetime.fromisoformat(estado_previo["requested_at"])
            if timezone.is_naive(solicitado_en):
                solicitado_en = timezone.make_aware(solicitado_en, timezone.get_current_timezone())
            transcurrido = (timezone.now() - solicitado_en).total_seconds()
            if transcurrido < RESEND_COOLDOWN_SECONDS:
                restante = max(1, int(RESEND_COOLDOWN_SECONDS - transcurrido))
                return JsonResponse(
                    {
                        "ok": False,
                        "error": f"Ya se envió un código recientemente. Espere {restante} segundos para solicitar uno nuevo.",
                        "cooldown_remaining": restante,
                    },
                    status=429,
                )
        except (TypeError, ValueError):
            pass

    codigo = "".join(secrets.choice("0123456789") for _ in range(6))
    sucursal = _obtener_sucursal_actual(request)

    accion = "omitir evaluación previa y asignar estado en el registro de un cliente"
    resultado_envio = send_email_code_verification_admins(
        code=codigo,
        usuario=request.user,
        accion=accion,
        sucursal=sucursal,
    )

    if not resultado_envio.get("ok"):
        return JsonResponse(
            {
                "ok": False,
                "error": resultado_envio.get("error")
                or "No se pudo enviar el código de autorización a los administradores o al programador.",
            },
            status=500,
        )

    ahora = timezone.now()
    request.session[SESSION_SKIP_EVAL_KEY] = {
        "code": codigo,
        "user_id": request.user.id,
        "requested_at": ahora.isoformat(),
        "expires_at": (ahora + timedelta(minutes=CODE_TTL_MINUTES)).isoformat(),
        "verified": False,
        "verification_token": "",
        "attempts": 0,
    }
    request.session.modified = True

    try:
        log_user_action(
            user=request.user,
            action="Solicitud de código para omitir evaluación previa de cliente",
            details=(
                f"El asesor {request.user.get_full_name()} solicitó código de autorización "
                f"enviado a {resultado_envio.get('recipients_count', 0)} administrador(es)/programador(es)."
            ),
            request=request,
            category_name="Clientes",
            metadata={
                "telegram_sent": resultado_envio.get("telegram_sent"),
                "telegram_count": resultado_envio.get("telegram_count"),
                "email_sent": resultado_envio.get("email_sent"),
                "email_count": resultado_envio.get("email_count"),
                "notification_count": resultado_envio.get("notification_count"),
            },
        )
    except Exception:
        pass

    canales = []
    if resultado_envio.get("telegram_sent"):
        canales.append("Telegram")
    if resultado_envio.get("email_sent"):
        canales.append("correo electrónico")
    if resultado_envio.get("notification_count", 0) > 0:
        canales.append("notificación interna")

    canales_texto = ", ".join(canales) if canales else "notificación interna"
    mensaje = (
        f"Se envió el código de autorización por {canales_texto} "
        "a los Administradores y al Programador. Solicítelo e ingréselo para habilitar el estado del cliente."
    )

    return JsonResponse(
        {
            "ok": True,
            "message": mensaje,
            "expires_minutes": CODE_TTL_MINUTES,
            "cooldown_seconds": RESEND_COOLDOWN_SECONDS,
            "telegram_sent": resultado_envio.get("telegram_sent", False),
            "email_sent": resultado_envio.get("email_sent", False),
            "recipients_count": resultado_envio.get("recipients_count", 0),
        }
    )


# ----- API AJAX: VERIFICAR CÓDIGO PARA HABILITAR STATUS (SOLO ASESOR) ----- #
@login_required
@permiso_requerido("puede_crear_informacion_personal_cliente")
@require_POST
def verificar_codigo_omitir_evaluacion(request):
    if not _es_rol_asesor(request.user):
        return JsonResponse(
            {
                "ok": False,
                "error": "Esta opción solo está habilitada para usuarios con rol de Asesor de Crédito.",
            },
            status=403,
        )

    payload = _leer_body_json_o_post(request)
    codigo_ingresado = str(payload.get("codigo") or "").strip().replace(" ", "")

    if not codigo_ingresado:
        return JsonResponse(
            {"ok": False, "error": "Debe ingresar el código de verificación."},
            status=400,
        )

    estado = _leer_estado_codigo_sesion(request)
    if not estado:
        return JsonResponse(
            {
                "ok": False,
                "error": "No existe un código vigente o ya expiró. Solicite un nuevo código.",
            },
            status=400,
        )

    if estado.get("attempts", 0) >= MAX_CODE_ATTEMPTS:
        request.session.pop(SESSION_SKIP_EVAL_KEY, None)
        request.session.modified = True
        return JsonResponse(
            {
                "ok": False,
                "error": "Se excedió el límite de intentos permitidos. Solicite un nuevo código.",
            },
            status=400,
        )

    codigo_esperado = str(estado.get("code") or "")
    if not hmac.compare_digest(codigo_esperado, codigo_ingresado):
        intentos = int(estado.get("attempts", 0)) + 1
        estado["attempts"] = intentos
        restantes = max(0, MAX_CODE_ATTEMPTS - intentos)

        if restantes == 0:
            request.session.pop(SESSION_SKIP_EVAL_KEY, None)
            mensaje = "Código incorrecto. Se agotaron los intentos; solicite un nuevo código."
        else:
            request.session[SESSION_SKIP_EVAL_KEY] = estado
            mensaje = f"Código incorrecto. Intentos restantes: {restantes}."

        request.session.modified = True
        return JsonResponse({"ok": False, "error": mensaje, "attempts_left": restantes}, status=400)

    token = uuid.uuid4().hex
    estado["verified"] = True
    estado["verification_token"] = token
    estado["verified_at"] = timezone.now().isoformat()
    request.session[SESSION_SKIP_EVAL_KEY] = estado
    request.session.modified = True

    try:
        log_user_action(
            user=request.user,
            action="Verificación exitosa de código para omitir evaluación previa de cliente",
            details=(
                f"El asesor {request.user.get_full_name()} validó el código de autorización "
                "y habilitó la selección de estado del cliente."
            ),
            request=request,
            category_name="Clientes",
        )
    except Exception:
        pass

    return JsonResponse(
        {
            "ok": True,
            "verified": True,
            "verification_token": token,
            "message": "Código verificado correctamente. Ahora puede seleccionar el estado del cliente.",
        }
    )


# ----- CREANDO USUARIOS NUEVOS ----- #
@login_required
@permiso_requerido("puede_crear_informacion_personal_cliente")
def add_customer(request):
    ime = ImmigrationStatus.objects.all()
    template_name = "customer/add.html"
    context = {
        "title": "Creacion de Clientes",
        "immigration_status": ime,
        "user_id": request.user.id,
        "accion": "Agregar",
        "permisos": recorrer_los_permisos_usuario(request),
    }
    return render(request, template_name, context)


@login_required
@permiso_requerido("puede_crear_informacion_personal_cliente")
def create_customer(request):
    template_name = "customer/created.html"
    sucursal_obj = _obtener_sucursal_actual(request)
    asesor_autenticado = CreditCounselor.objects.filter(usuario=request.user).first()
    es_asesor = _es_rol_asesor(request.user)

    estado_codigo = _leer_estado_codigo_sesion(request) if es_asesor else None
    skip_eval_autorizado = bool(
        estado_codigo
        and estado_codigo.get("verified") is True
        and estado_codigo.get("verification_token")
    )
    skip_eval_token = estado_codigo.get("verification_token", "") if skip_eval_autorizado else ""
    skip_eval_enabled_post = False

    if request.method == "POST":
        form_cliente = CustomerForm(request.POST)
        form_direccion = AddressForms(request.POST)
        form_direccion.fields.pop("type_address", None)

        if es_asesor and asesor_autenticado is not None:
            form_cliente.fields.pop("new_asesor_credito", None)

        skip_eval_enabled_post = es_asesor and request.POST.get("skip_eval_enabled") == "1"
        posted_token = str(request.POST.get("skip_eval_token") or "").strip()

        usar_status_autorizado = False
        if es_asesor and skip_eval_enabled_post:
            if (
                skip_eval_autorizado
                and posted_token
                and hmac.compare_digest(skip_eval_token, posted_token)
            ):
                usar_status_autorizado = True
            else:
                form_cliente.add_error(
                    None,
                    "Debe validar el código de autorización enviado a los administradores o al programador "
                    "para poder omitir la evaluación previa y elegir el estado del cliente.",
                )

        if form_cliente.is_valid() and form_direccion.is_valid():
            with transaction.atomic():
                cliente = form_cliente.save(commit=False)

                if es_asesor:
                    if asesor_autenticado is not None:
                        cliente.new_asesor_credito = asesor_autenticado
                    if usar_status_autorizado:
                        cliente.status = form_cliente.cleaned_data.get("status") or "Posible Cliente"
                    else:
                        cliente.status = "Posible Cliente"
                else:
                    cliente.status = form_cliente.cleaned_data.get("status") or "Posible Cliente"

                cliente.user_id = request.user
                cliente.sucursal = sucursal_obj
                cliente.completado = False
                cliente.uuid = uuid.uuid4()
                cliente.save()

                direccion = form_direccion.save(commit=False)
                direccion.customer_id = cliente
                direccion.type_address = "Dirección Personal"
                direccion.save()

            if usar_status_autorizado:
                request.session.pop(SESSION_SKIP_EVAL_KEY, None)
                request.session.modified = True
                try:
                    log_user_action(
                        user=request.user,
                        action="Registro de cliente omitiendo evaluación previa con código autorizado",
                        details=(
                            f"Cliente {cliente.get_full_name()} ({cliente.customer_code}) "
                            f"registrado con estado '{cliente.status}' mediante autorización."
                        ),
                        request=request,
                        category_name="Clientes",
                        metadata={
                            "customer_id": cliente.id,
                            "customer_code": cliente.customer_code,
                            "status": cliente.status,
                        },
                    )
                except Exception:
                    pass

            messages.success(
                request,
                f"Cliente {cliente.get_full_name()} registrado correctamente con estado '{cliente.status}'.",
            )
            return redirect("check_list_customer", cliente.customer_code)
        else:
            log_system_event(
                message="Errores de validación en registro de cliente",
                level_name="WARNING",
                source="apps.customers.views.create.create_customer",
                category_name="Clientes",
                metadata={
                    "cliente_errors": form_cliente.errors.as_json(),
                    "direccion_errors": form_direccion.errors.as_json(),
                },
            )
    else:
        form_cliente = CustomerForm()
        form_direccion = AddressForms()
        form_direccion.fields.pop("type_address", None)

        if es_asesor and asesor_autenticado is not None:
            form_cliente.fields.pop("new_asesor_credito", None)

    context = {
        "title": "Creación de Clientes |",
        "permisos": recorrer_los_permisos_usuario(request),
        "form_cliente": form_cliente,
        "form_direccion": form_direccion,
        "es_asesor": es_asesor,
        "asesor_autenticado": asesor_autenticado,
        "sucursal_actual": sucursal_obj,
        "skip_eval_autorizado": skip_eval_autorizado,
        "skip_eval_token": skip_eval_token,
        "skip_eval_enabled_post": skip_eval_enabled_post,
        "url_enviar_codigo": reverse("customers:solicitar_codigo_omitir_evaluacion"),
        "url_verificar_codigo": reverse("customers:verificar_codigo_omitir_evaluacion"),
    }
    return render(request, template_name, context)
