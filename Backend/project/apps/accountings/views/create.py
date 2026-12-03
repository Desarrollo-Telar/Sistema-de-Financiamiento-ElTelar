from django.shortcuts import render, redirect
from django.http import JsonResponse
from django.urls import reverse
from django.db import transaction, IntegrityError
from django.core.files.base import ContentFile

# Manejo de mensajes
from django.contrib import messages

# Models
from apps.accountings.models import Creditor, Insurance
from apps.financings.models import Payment
from apps.subsidiaries.models import Subsidiary


# HISTORIAL Y BITACORA
from apps.actividades.utils import log_user_action, log_system_event
from scripts.conversion_datos import model_to_dict, cambios_realizados

# Decoradores
from django.contrib.auth.decorators import login_required
from project.decorador import usuario_activo, permiso_requerido


# Formularios
from apps.accountings.forms import AcreedorForm, SeguroForm, IngresoForm, EgresoForm

# MENSAJES
from django.contrib import messages

# Scripts
from scripts.recoleccion_permisos import recorrer_los_permisos_usuario


def _leer_bytes_archivo(archivo):
    """Lee los bytes de un UploadedFile y rebobina su puntero para poder guardarlo en dos modelos."""
    if not archivo:
        return (None, None)
    try:
        if hasattr(archivo, 'seek'):
            archivo.seek(0)
        contenido = archivo.read()
        nombre = getattr(archivo, 'name', 'boleta')
        if hasattr(archivo, 'seek'):
            archivo.seek(0)
        return (contenido, nombre)
    except Exception:
        return (None, None)


def _serializar_errores_form(form):
    """Retorna (errores_dict, errores_lista) con etiquetas legibles para respuestas JSON y mensajes."""
    errores_dict = {}
    errores_lista = []
    for campo, errs in form.errors.items():
        etiqueta = form.fields[campo].label if campo in form.fields else 'General'
        msgs = [str(e) for e in errs]
        errores_dict[campo] = msgs
        for m in msgs:
            errores_lista.append(f'{etiqueta}: {m}')
    return errores_dict, errores_lista


@login_required
@permiso_requerido('puede_crear_acreedor')
def add_acreedor(request):
    sucursal = Subsidiary.objects.get(id=request.session['sucursal_id'])
    template_name = 'contable/acreedores/create.html'
    es_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'

    if request.method == 'POST':
        form = AcreedorForm(request.POST, request.FILES)

        if form.is_valid():
            try:
                with transaction.atomic():
                    acreedor = Creditor()
                    inicio = form.cleaned_data.get('fecha_inicio')
                    numero_referencia = (form.cleaned_data.get('numero_referencia') or '').strip()
                    boleta = form.cleaned_data.get('boleta')
                    monto = form.cleaned_data.get('monto')
                    descripcion = form.cleaned_data.get('observaciones')
                    tasa = form.cleaned_data.get('tasa')

                    if tasa and tasa > 0:
                        tasa = tasa / 100

                    boleta_bytes, boleta_nombre = _leer_bytes_archivo(boleta)

                    acreedor.nombre_acreedor = form.cleaned_data.get('nombre_acreedor')
                    acreedor.fecha_inicio = inicio
                    acreedor.monto = monto
                    acreedor.tasa = tasa
                    acreedor.plazo = form.cleaned_data.get('plazo')
                    acreedor.numero_referencia = numero_referencia or None
                    acreedor.observaciones = descripcion
                    acreedor.boleta = boleta
                    acreedor.estados_fechas = True
                    acreedor.sucursal = sucursal
                    acreedor.save()

                    if numero_referencia:
                        boleta_pago = (
                            ContentFile(boleta_bytes, name=boleta_nombre)
                            if boleta_bytes is not None
                            else boleta
                        )
                        boleta_obj = Payment(
                            acreedor=acreedor,
                            fecha_emision=inicio,
                            numero_referencia=numero_referencia,
                            tipo_pago='ACREEDOR',
                            boleta=boleta_pago,
                            monto=monto,
                            descripcion=descripcion,
                            sucursal=sucursal,
                        )
                        boleta_obj.save()

                try:
                    log_user_action(
                        request.user,
                        'Registro de Acreedor',
                        f'El usuario {request.user} ha registrado un acreedor por un monto de Q{monto}',
                        request,
                        'CONTABILIDAD',
                        model_to_dict(acreedor),
                    )
                except Exception:
                    pass

                mensaje_exito = f'Acreedor "{acreedor.nombre_acreedor}" por Q {monto:,.2f} creado con éxito.'
                if es_ajax:
                    return JsonResponse({
                        'ok': True,
                        'message': mensaje_exito,
                        'redirect_url': reverse('contable:acreedores'),
                    }, status=201)

                messages.success(request, mensaje_exito)
                return redirect('contable:acreedores')

            except IntegrityError as exc:
                detalle = f'Error de integridad (posible número de referencia duplicado): {exc}'
                if es_ajax:
                    return JsonResponse({
                        'ok': False,
                        'message': 'No se pudo registrar el acreedor por un conflicto de datos duplicados.',
                        'detail': detalle,
                        'errors': {'numero_referencia': ['El número de referencia ya existe en el sistema.']},
                        'error_list': ['Número de Referencia: Ya existe un registro con este número de referencia.'],
                    }, status=400)
                messages.error(request, detalle)
                form.add_error(None, detalle)

            except Exception as exc:
                detalle = f'Ocurrió un error inesperado al registrar el acreedor: {exc}'
                if es_ajax:
                    return JsonResponse({
                        'ok': False,
                        'message': 'No se pudo completar el registro del acreedor.',
                        'detail': detalle,
                        'errors': {'__all__': [detalle]},
                        'error_list': [detalle],
                    }, status=500)
                messages.error(request, detalle)
                form.add_error(None, detalle)
        else:
            errores_dict, errores_lista = _serializar_errores_form(form)
            if es_ajax:
                return JsonResponse({
                    'ok': False,
                    'message': 'No se pudo registrar el acreedor. Revise los campos marcados.',
                    'detail': ' | '.join(errores_lista),
                    'errors': errores_dict,
                    'error_list': errores_lista,
                }, status=400)
            messages.error(request, 'No se pudo registrar el acreedor. ' + ' | '.join(errores_lista))
    else:
        form = AcreedorForm()

    context = {
        'form': form,
        'sucursal': sucursal,
        'title': 'Registro de Nuevo Acreedor',
        'modulo_badge': 'MÓDULO CONTABLE · ACREEDORES',
        'modulo_subtitulo': 'Registre obligaciones financieras, tasa mensual, plazo y boleta de respaldo.',
        'banner_theme': 'banner-default',
        'volver_url': reverse('contable:acreedores'),
        'volver_label': 'Volver a Acreedores',
        'submit_label': 'Registrar Acreedor',
        'permisos': recorrer_los_permisos_usuario(request),
    }

    return render(request, template_name, context)


@login_required
@permiso_requerido('puede_crear_seguro')
def add_seguro(request):
    template_name = 'contable/seguros/create.html'
    sucursal = Subsidiary.objects.get(id=request.session['sucursal_id'])
    es_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'

    if request.method == 'POST':
        form = SeguroForm(request.POST, request.FILES)

        if form.is_valid():
            try:
                with transaction.atomic():
                    seguro = Insurance()
                    inicio = form.cleaned_data.get('fecha_inicio')
                    numero_referencia = (form.cleaned_data.get('numero_referencia') or '').strip()
                    boleta = form.cleaned_data.get('boleta')
                    monto = form.cleaned_data.get('monto')
                    descripcion = form.cleaned_data.get('observaciones')
                    tasa = form.cleaned_data.get('tasa')

                    if tasa and tasa > 0:
                        tasa = tasa / 100

                    seguro.nombre_acreedor = form.cleaned_data.get('nombre_acreedor')
                    seguro.fecha_inicio = inicio
                    seguro.monto = monto
                    seguro.tasa = tasa
                    seguro.plazo = form.cleaned_data.get('plazo')
                    seguro.numero_referencia = numero_referencia
                    seguro.observaciones = descripcion
                    seguro.boleta = boleta
                    seguro.credito = form.cleaned_data.get('credito')
                    seguro.estados_fechas = True
                    seguro.sucursal = sucursal
                    seguro.save()

                try:
                    log_user_action(
                        request.user,
                        'Registro de Seguro',
                        f'El usuario {request.user} ha registrado un seguro por un monto de Q{monto}',
                        request,
                        'CONTABILIDAD',
                        model_to_dict(seguro),
                    )
                except Exception:
                    pass

                mensaje_exito = f'Seguro "{seguro.nombre_acreedor}" por Q {monto:,.2f} creado con éxito.'
                if es_ajax:
                    return JsonResponse({
                        'ok': True,
                        'message': mensaje_exito,
                        'redirect_url': reverse('contable:seguros'),
                    }, status=201)

                messages.success(request, mensaje_exito)
                return redirect('contable:seguros')

            except IntegrityError as exc:
                detalle = f'Error de integridad al guardar el seguro: {exc}'
                if es_ajax:
                    return JsonResponse({
                        'ok': False,
                        'message': 'No se pudo registrar el seguro por un conflicto de datos duplicados.',
                        'detail': detalle,
                        'errors': {'__all__': [detalle]},
                        'error_list': [detalle],
                    }, status=400)
                messages.error(request, detalle)
                form.add_error(None, detalle)

            except Exception as exc:
                detalle = f'Ocurrió un error inesperado al registrar el seguro: {exc}'
                if es_ajax:
                    return JsonResponse({
                        'ok': False,
                        'message': 'No se pudo completar el registro del seguro.',
                        'detail': detalle,
                        'errors': {'__all__': [detalle]},
                        'error_list': [detalle],
                    }, status=500)
                messages.error(request, detalle)
                form.add_error(None, detalle)
        else:
            errores_dict, errores_lista = _serializar_errores_form(form)
            if es_ajax:
                return JsonResponse({
                    'ok': False,
                    'message': 'No se pudo registrar el seguro. Revise los campos marcados.',
                    'detail': ' | '.join(errores_lista),
                    'errors': errores_dict,
                    'error_list': errores_lista,
                }, status=400)
            messages.error(request, 'No se pudo registrar el seguro. ' + ' | '.join(errores_lista))
    else:
        form = SeguroForm()

    context = {
        'form': form,
        'sucursal': sucursal,
        'title': 'Registro de Nuevo Seguro',
        'modulo_badge': 'MÓDULO CONTABLE · SEGUROS',
        'modulo_subtitulo': 'Registre pólizas de seguro, condiciones, vigencia y vinculación a crédito.',
        'banner_theme': 'banner-seguro',
        'volver_url': reverse('contable:seguros'),
        'volver_label': 'Volver a Seguros',
        'submit_label': 'Registrar Seguro',
        'permisos': recorrer_los_permisos_usuario(request),
    }

    return render(request, template_name, context)


@login_required
@permiso_requerido('puede_crear_ingresos')
def add_ingreso(request):
    sucursal = Subsidiary.objects.get(id=request.session['sucursal_id'])
    template_name = 'contable/ingresos/create.html'
    es_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'

    if request.method == 'POST':
        form = IngresoForm(request.POST, request.FILES)

        if form.is_valid():
            try:
                with transaction.atomic():
                    ingres = form.save(commit=False)
                    inicio = form.cleaned_data.get('fecha')
                    numero_referencia = (form.cleaned_data.get('numero_referencia') or '').strip()
                    boleta = form.cleaned_data.get('boleta')
                    monto = form.cleaned_data.get('monto')
                    descripcion = form.cleaned_data.get('descripcion') or form.cleaned_data.get('observaciones')

                    boleta_bytes, boleta_nombre = _leer_bytes_archivo(boleta)

                    ingres.numero_referencia = numero_referencia
                    ingres.sucursal = sucursal
                    ingres.save()

                    boleta_pago = (
                        ContentFile(boleta_bytes, name=boleta_nombre)
                        if boleta_bytes is not None
                        else boleta
                    )
                    boleta_obj = Payment(
                        fecha_emision=inicio,
                        numero_referencia=numero_referencia,
                        tipo_pago='INGRESO',
                        boleta=boleta_pago,
                        monto=monto,
                        descripcion=descripcion,
                        sucursal=sucursal,
                    )
                    boleta_obj.save()

                try:
                    log_user_action(
                        request.user,
                        'Registro de Ingreso',
                        f'El usuario {request.user} ha registrado un ingreso por un monto de Q{monto}',
                        request,
                        'CONTABILIDAD',
                        model_to_dict(ingres),
                    )
                except Exception:
                    pass

                mensaje_exito = f'Ingreso "{ingres.codigo_ingreso}" por Q {monto:,.2f} (Ref. {numero_referencia}) creado con éxito.'
                if es_ajax:
                    return JsonResponse({
                        'ok': True,
                        'message': mensaje_exito,
                        'redirect_url': reverse('contable:ingresos'),
                    }, status=201)

                messages.success(request, mensaje_exito)
                return redirect('contable:ingresos')

            except IntegrityError as exc:
                detalle = f'Error de integridad (posible número de referencia duplicado): {exc}'
                if es_ajax:
                    return JsonResponse({
                        'ok': False,
                        'message': 'No se pudo registrar el ingreso porque el número de referencia ya existe.',
                        'detail': detalle,
                        'errors': {'numero_referencia': ['Ya existe un registro con este número de referencia.']},
                        'error_list': ['Número de Referencia: Ya existe un ingreso o pago con este número de referencia.'],
                    }, status=400)
                messages.error(request, detalle)
                form.add_error(None, detalle)

            except Exception as exc:
                detalle = f'Ocurrió un error inesperado al registrar el ingreso: {exc}'
                if es_ajax:
                    return JsonResponse({
                        'ok': False,
                        'message': 'No se pudo completar el registro del ingreso.',
                        'detail': detalle,
                        'errors': {'__all__': [detalle]},
                        'error_list': [detalle],
                    }, status=500)
                messages.error(request, detalle)
                form.add_error(None, detalle)
        else:
            errores_dict, errores_lista = _serializar_errores_form(form)
            if es_ajax:
                return JsonResponse({
                    'ok': False,
                    'message': 'No se pudo registrar el ingreso. Revise los campos marcados.',
                    'detail': ' | '.join(errores_lista),
                    'errors': errores_dict,
                    'error_list': errores_lista,
                }, status=400)
            messages.error(request, 'No se pudo registrar el ingreso. ' + ' | '.join(errores_lista))
    else:
        form = IngresoForm()

    context = {
        'form': form,
        'sucursal': sucursal,
        'title': 'Registro de Nuevo Ingreso',
        'modulo_badge': 'MÓDULO CONTABLE · INGRESOS',
        'modulo_subtitulo': 'Registre entradas de efectivo, servicios de terceros u otros ingresos y su boleta.',
        'banner_theme': 'banner-ingreso',
        'volver_url': reverse('contable:ingresos'),
        'volver_label': 'Volver a Ingresos',
        'submit_label': 'Registrar Ingreso',
        'permisos': recorrer_los_permisos_usuario(request),
    }

    return render(request, template_name, context)

@login_required
@permiso_requerido('puede_crear_egresos')
def add_egresos(request):
    template_name = 'contable/egresos/create.html'
    sucursal = Subsidiary.objects.get(id=request.session['sucursal_id'])
    es_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'

    if request.method == 'POST':
        form = EgresoForm(request.POST, request.FILES)

        if form.is_valid():
            try:
                with transaction.atomic():
                    egre = form.save(commit=False)
                    egre.sucursal = sucursal
                    inicio = form.cleaned_data.get('fecha')
                    numero_referencia = form.cleaned_data.get('numero_referencia')
                    boleta = form.cleaned_data.get('boleta')
                    monto = form.cleaned_data.get('monto')
                    descripcion = form.cleaned_data.get('observaciones') or form.cleaned_data.get('descripcion')
                    codigo_egreso = form.cleaned_data.get('codigo_egreso')

                    boleta_bytes = None
                    boleta_nombre = None
                    if boleta:
                        try:
                            if hasattr(boleta, 'seek'):
                                boleta.seek(0)
                            boleta_bytes = boleta.read()
                            boleta_nombre = getattr(boleta, 'name', 'boleta')
                            if hasattr(boleta, 'seek'):
                                boleta.seek(0)
                        except Exception:
                            boleta_bytes = None

                    egre.save()

                    if codigo_egreso not in ('ACREEDORES', 'PAGO DE SEGUROS'):
                        boleta_pago = (
                            ContentFile(boleta_bytes, name=boleta_nombre)
                            if boleta_bytes is not None
                            else boleta
                        )
                        boletas = Payment(
                            fecha_emision=inicio,
                            numero_referencia=numero_referencia,
                            tipo_pago='EGRESO',
                            boleta=boleta_pago,
                            monto=monto,
                            descripcion=descripcion,
                            sucursal=sucursal,
                        )
                        boletas.save()

                try:
                    log_user_action(
                        request.user,
                        'Registro de Egresos',
                        f'El usuario {request.user} ha registrado un egreso por un monto de Q{monto}',
                        request,
                        'CONTABILIDAD',
                        model_to_dict(egre),
                    )
                except Exception:
                    pass

                mensaje_exito = f'Egreso "{codigo_egreso}" por Q {monto:,.2f} (Ref. {numero_referencia}) registrado con éxito.'
                if es_ajax:
                    return JsonResponse({
                        'ok': True,
                        'message': mensaje_exito,
                        'egreso_id': egre.id,
                        'redirect_url': reverse('contable:egresos'),
                    }, status=201)

                messages.success(request, mensaje_exito)
                return redirect('contable:egresos')

            except IntegrityError as exc:
                detalle = f'Error de integridad al guardar el egreso (posible número de referencia duplicado): {exc}'
                if es_ajax:
                    return JsonResponse({
                        'ok': False,
                        'message': 'No se pudo registrar el egreso por un conflicto de datos duplicados.',
                        'detail': detalle,
                        'errors': {'numero_referencia': ['El número de referencia ya existe en el sistema.']},
                        'error_list': ['Número de Referencia: El número de referencia ya existe en el sistema.'],
                    }, status=400)
                messages.error(request, detalle)
                form.add_error(None, detalle)

            except Exception as exc:
                detalle = f'Ocurrió un error inesperado al registrar el egreso: {exc}'
                if es_ajax:
                    return JsonResponse({
                        'ok': False,
                        'message': 'No se pudo completar el registro del egreso.',
                        'detail': detalle,
                        'errors': {'__all__': [detalle]},
                        'error_list': [detalle],
                    }, status=500)
                messages.error(request, detalle)
                form.add_error(None, detalle)
        else:
            errores_dict = {}
            errores_lista = []
            for campo, errs in form.errors.items():
                etiqueta = form.fields[campo].label if campo in form.fields else 'General'
                msgs = [str(e) for e in errs]
                errores_dict[campo] = msgs
                for m in msgs:
                    errores_lista.append(f'{etiqueta}: {m}')

            if es_ajax:
                return JsonResponse({
                    'ok': False,
                    'message': 'No se pudo registrar el egreso. Revise los campos marcados.',
                    'detail': ' | '.join(errores_lista),
                    'errors': errores_dict,
                    'error_list': errores_lista,
                }, status=400)

            messages.error(
                request,
                'No se pudo registrar el egreso. ' + ' | '.join(errores_lista),
            )
    else:
        form = EgresoForm()

    context = {
        'form': form,
        'sucursal': sucursal,
        'title': 'Registro de Nuevo Egreso',
        'permisos': recorrer_los_permisos_usuario(request),
    }

    return render(request, template_name, context)