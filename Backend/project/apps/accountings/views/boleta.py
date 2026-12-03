
from django.shortcuts import render, redirect
from django.http import JsonResponse
from django.urls import reverse
from django.db import transaction, IntegrityError
from django.core.files.base import ContentFile

# Manejo de mensajes
from django.contrib import messages

# Models
from apps.accountings.models import Egress
from apps.subsidiaries.models import Subsidiary

# Decoradores
from django.contrib.auth.decorators import login_required
from project.decorador import usuario_activo, permiso_requerido
from django.utils.decorators import method_decorator

# Formularios
from apps.financings.forms import BoletaSeguroForm, BoletaAcreedorForm

# Scripts
from scripts.recoleccion_permisos import recorrer_los_permisos_usuario
from .create import _leer_bytes_archivo, _serializar_errores_form


@login_required
@permiso_requerido('puede_crear_boleta_pago')
def add_boleta_seguro(request):
    sucursal = Subsidiary.objects.get(id=request.session['sucursal_id'])
    template_name = 'contable/seguros/boleta_create.html'
    es_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'

    if request.method == 'POST':
        form = BoletaSeguroForm(request.POST, request.FILES)

        if form.is_valid():
            try:
                with transaction.atomic():
                    monto = form.cleaned_data.get('monto')
                    boleta = form.cleaned_data.get('boleta')
                    boleta_bytes, boleta_nombre = _leer_bytes_archivo(boleta)

                    instance = form.save(commit=False)
                    instance.tipo_pago = 'SEGURO'
                    instance.sucursal = sucursal
                    instance.save()

                    boleta_egreso = (
                        ContentFile(boleta_bytes, name=boleta_nombre)
                        if boleta_bytes is not None
                        else boleta
                    )
                    gasto = Egress(
                        monto=monto,
                        fecha=form.cleaned_data.get('fecha_emision'),
                        codigo_egreso='SEGUROS',
                        seguro=form.cleaned_data.get('seguro'),
                        observaciones=form.cleaned_data.get('descripcion'),
                        numero_referencia=form.cleaned_data.get('numero_referencia'),
                        boleta=boleta_egreso,
                        sucursal=sucursal,
                    )
                    gasto.save()

                mensaje_exito = f'Boleta de seguro por Q {monto:,.2f} registrada con éxito.'
                if es_ajax:
                    return JsonResponse({
                        'ok': True,
                        'message': mensaje_exito,
                        'redirect_url': reverse('contable:seguros'),
                    }, status=201)

                messages.success(request, mensaje_exito)
                return redirect('contable:seguros')

            except IntegrityError as exc:
                detalle = f'Error de integridad (posible número de referencia duplicado): {exc}'
                if es_ajax:
                    return JsonResponse({
                        'ok': False,
                        'message': 'No se pudo registrar la boleta porque el número de referencia ya existe.',
                        'detail': detalle,
                        'errors': {'numero_referencia': ['Este número de referencia ya está registrado.']},
                        'error_list': ['Número de Referencia: Ya existe una boleta o egreso con este número de referencia.'],
                    }, status=400)
                messages.error(request, detalle)
                form.add_error(None, detalle)

            except Exception as exc:
                detalle = f'Ocurrió un error inesperado al registrar la boleta: {exc}'
                if es_ajax:
                    return JsonResponse({
                        'ok': False,
                        'message': 'No se pudo completar el registro de la boleta.',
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
                    'message': 'No se pudo registrar la boleta. Revise los campos marcados.',
                    'detail': ' | '.join(errores_lista),
                    'errors': errores_dict,
                    'error_list': errores_lista,
                }, status=400)
            messages.error(request, 'No se pudo registrar la boleta. ' + ' | '.join(errores_lista))
    else:
        form = BoletaSeguroForm()

    context = {
        'form': form,
        'sucursal': sucursal,
        'title': 'Registro de Boleta para Seguro',
        'modulo_badge': 'MÓDULO CONTABLE · BOLETA DE SEGURO',
        'modulo_subtitulo': 'Registre el comprobante de pago de póliza y genere automáticamente su egreso contable.',
        'banner_theme': 'banner-seguro',
        'volver_url': reverse('contable:seguros'),
        'volver_label': 'Volver a Seguros',
        'submit_label': 'Registrar Boleta de Seguro',
        'permisos': recorrer_los_permisos_usuario(request),
    }

    return render(request, template_name, context)


@login_required
@permiso_requerido('puede_crear_boleta_pago')
def add_boleta_acreedor(request):
    template_name = 'contable/acreedores/boleta_create.html'
    sucursal = Subsidiary.objects.get(id=request.session['sucursal_id'])
    es_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'

    if request.method == 'POST':
        form = BoletaAcreedorForm(request.POST, request.FILES)

        if form.is_valid():
            try:
                with transaction.atomic():
                    monto = form.cleaned_data.get('monto')
                    boleta = form.cleaned_data.get('boleta')
                    boleta_bytes, boleta_nombre = _leer_bytes_archivo(boleta)

                    instance = form.save(commit=False)
                    instance.tipo_pago = 'ACREEDOR'
                    instance.sucursal = sucursal
                    instance.save()

                    boleta_egreso = (
                        ContentFile(boleta_bytes, name=boleta_nombre)
                        if boleta_bytes is not None
                        else boleta
                    )
                    gasto = Egress(
                        monto=monto,
                        fecha=form.cleaned_data.get('fecha_emision'),
                        codigo_egreso='ACREEDORES',
                        acreedor=form.cleaned_data.get('acreedor'),
                        observaciones=form.cleaned_data.get('descripcion'),
                        numero_referencia=form.cleaned_data.get('numero_referencia'),
                        boleta=boleta_egreso,
                        sucursal=sucursal,
                    )
                    gasto.save()

                mensaje_exito = f'Boleta de acreedor por Q {monto:,.2f} registrada con éxito.'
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
                        'message': 'No se pudo registrar la boleta porque el número de referencia ya existe.',
                        'detail': detalle,
                        'errors': {'numero_referencia': ['Este número de referencia ya está registrado.']},
                        'error_list': ['Número de Referencia: Ya existe una boleta o egreso con este número de referencia.'],
                    }, status=400)
                messages.error(request, detalle)
                form.add_error(None, detalle)

            except Exception as exc:
                detalle = f'Ocurrió un error inesperado al registrar la boleta: {exc}'
                if es_ajax:
                    return JsonResponse({
                        'ok': False,
                        'message': 'No se pudo completar el registro de la boleta.',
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
                    'message': 'No se pudo registrar la boleta. Revise los campos marcados.',
                    'detail': ' | '.join(errores_lista),
                    'errors': errores_dict,
                    'error_list': errores_lista,
                }, status=400)
            messages.error(request, 'No se pudo registrar la boleta. ' + ' | '.join(errores_lista))
    else:
        form = BoletaAcreedorForm()

    context = {
        'form': form,
        'sucursal': sucursal,
        'title': 'Registro de Boleta para Acreedor',
        'modulo_badge': 'MÓDULO CONTABLE · BOLETA DE ACREEDOR',
        'modulo_subtitulo': 'Registre el comprobante de pago a acreedor y genere automáticamente su egreso contable.',
        'banner_theme': 'banner-default',
        'volver_url': reverse('contable:acreedores'),
        'volver_label': 'Volver a Acreedores',
        'submit_label': 'Registrar Boleta de Acreedor',
        'permisos': recorrer_los_permisos_usuario(request),
    }

    return render(request, template_name, context)