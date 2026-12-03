from django.shortcuts import render, get_object_or_404, redirect
from django.http import JsonResponse
from django.urls import reverse
from django.db import IntegrityError

# Manejo de mensajes
from django.contrib import messages

# Models
from apps.accountings.models import Creditor, Insurance, Egress, Income
from apps.financings.models import Payment
from apps.subsidiaries.models import Subsidiary

# Decoradores
from django.contrib.auth.decorators import login_required
from project.decorador import usuario_activo, permiso_requerido
from django.utils.decorators import method_decorator

# HISTORIAL
from apps.actividades.models import ModelHistory
from scripts.conversion_datos import model_to_dict, cambios_realizados

# Formularios
from apps.accountings.forms import AcreedorForm, SeguroForm, IngresoForm, EgresoForm

# Scripts
from scripts.recoleccion_permisos import recorrer_los_permisos_usuario
from .create import _serializar_errores_form


@login_required
@permiso_requerido('puede_modificar_registro_egreso')
def actualizar_egresos(request, id):
    egreso = get_object_or_404(Egress, id=id)
    datos_viejos = model_to_dict(egreso)
    template_name = 'contable/egresos/create.html'
    sucursal = egreso.sucursal or Subsidiary.objects.filter(id=request.session.get('sucursal_id')).first()
    es_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'

    if request.method == 'POST':
        form = EgresoForm(request.POST, request.FILES, instance=egreso)
        if form.is_valid():
            try:
                egreso_actualizado = form.save()
                datos_nuevos = model_to_dict(egreso_actualizado)

                try:
                    ModelHistory.objects.create(
                        content_type='Egress',
                        object_id=id,
                        action='update',
                        data=datos_nuevos,
                        changes=cambios_realizados(datos_viejos, datos_nuevos),
                        user=request.user,
                    )
                except Exception:
                    pass

                mensaje_exito = f'Egreso #{egreso_actualizado.id} actualizado correctamente.'
                redirect_url = reverse('contable:egresos_detail', args=[egreso_actualizado.id])
                if es_ajax:
                    return JsonResponse({
                        'ok': True,
                        'message': mensaje_exito,
                        'egreso_id': egreso_actualizado.id,
                        'redirect_url': redirect_url,
                    }, status=200)

                messages.success(request, mensaje_exito)
                return redirect('contable:egresos_detail', egreso_actualizado.id)

            except IntegrityError as exc:
                detalle = f'Error de integridad al actualizar el egreso: {exc}'
                if es_ajax:
                    return JsonResponse({
                        'ok': False,
                        'message': 'No se pudo actualizar el egreso por un conflicto de datos duplicados.',
                        'detail': detalle,
                        'errors': {'numero_referencia': ['El número de referencia ya existe.']},
                        'error_list': ['Número de Referencia: Ya existe otro registro con este número de referencia.'],
                    }, status=400)
                messages.error(request, detalle)
                form.add_error(None, detalle)

            except Exception as exc:
                detalle = f'Ocurrió un error inesperado al actualizar el egreso: {exc}'
                if es_ajax:
                    return JsonResponse({
                        'ok': False,
                        'message': 'No se pudo actualizar el egreso.',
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
                    'message': 'No se pudo actualizar el egreso. Revise los campos marcados.',
                    'detail': ' | '.join(errores_lista),
                    'errors': errores_dict,
                    'error_list': errores_lista,
                }, status=400)
            messages.error(request, 'No se pudo actualizar el egreso. ' + ' | '.join(errores_lista))
    else:
        form = EgresoForm(instance=egreso)

    context = {
        'form': form,
        'egreso': egreso,
        'es_edicion': True,
        'sucursal': sucursal,
        'title': f'Editar Egreso #{egreso.id}',
        'permisos': recorrer_los_permisos_usuario(request),
    }
    return render(request, template_name, context)


@login_required
@permiso_requerido('puede_modificar_registro_ingreso')
def actualizar_ingresos(request, id):
    ingreso = get_object_or_404(Income, id=id)
    template_name = 'contable/ingresos/create.html'
    datos_viejos = model_to_dict(ingreso)
    sucursal = ingreso.sucursal or Subsidiary.objects.filter(id=request.session.get('sucursal_id')).first()
    es_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'

    if request.method == 'POST':
        form = IngresoForm(request.POST, request.FILES, instance=ingreso)
        if form.is_valid():
            try:
                ingreso_actualizado = form.save()
                datos_nuevos = model_to_dict(ingreso_actualizado)
                try:
                    ModelHistory.objects.create(
                        content_type='Income',
                        object_id=id,
                        action='update',
                        data=datos_nuevos,
                        changes=cambios_realizados(datos_viejos, datos_nuevos),
                        user=request.user,
                    )
                except Exception:
                    pass

                mensaje_exito = f'Ingreso #{ingreso_actualizado.id} actualizado correctamente.'
                redirect_url = reverse('contable:ingresos_detail', args=[ingreso_actualizado.id])
                if es_ajax:
                    return JsonResponse({
                        'ok': True,
                        'message': mensaje_exito,
                        'redirect_url': redirect_url,
                    }, status=200)

                messages.success(request, mensaje_exito)
                return redirect('contable:ingresos_detail', ingreso_actualizado.id)

            except IntegrityError as exc:
                detalle = f'Error de integridad al actualizar el ingreso: {exc}'
                if es_ajax:
                    return JsonResponse({
                        'ok': False,
                        'message': 'No se pudo actualizar el ingreso por un conflicto de datos duplicados.',
                        'detail': detalle,
                        'errors': {'numero_referencia': ['El número de referencia ya existe.']},
                        'error_list': ['Número de Referencia: Ya existe otro registro con este número de referencia.'],
                    }, status=400)
                messages.error(request, detalle)
                form.add_error(None, detalle)

            except Exception as exc:
                detalle = f'Ocurrió un error inesperado al actualizar el ingreso: {exc}'
                if es_ajax:
                    return JsonResponse({
                        'ok': False,
                        'message': 'No se pudo actualizar el ingreso.',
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
                    'message': 'No se pudo actualizar el ingreso. Revise los campos marcados.',
                    'detail': ' | '.join(errores_lista),
                    'errors': errores_dict,
                    'error_list': errores_lista,
                }, status=400)
            messages.error(request, 'No se pudo actualizar el ingreso. ' + ' | '.join(errores_lista))
    else:
        form = IngresoForm(instance=ingreso)

    context = {
        'form': form,
        'ingreso': ingreso,
        'sucursal': sucursal,
        'es_edicion': True,
        'title': f'Editar Ingreso #{ingreso.id}',
        'modulo_badge': 'MÓDULO CONTABLE · EDICIÓN DE INGRESO',
        'modulo_subtitulo': f'Actualice la información del ingreso ref. {ingreso.numero_referencia}.',
        'banner_theme': 'banner-ingreso',
        'volver_url': reverse('contable:ingresos_detail', args=[ingreso.id]),
        'volver_label': 'Volver al Detalle',
        'submit_label': 'Guardar Cambios',
        'permisos': recorrer_los_permisos_usuario(request),
    }
    return render(request, template_name, context)