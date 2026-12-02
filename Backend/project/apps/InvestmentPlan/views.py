from django.shortcuts import render, get_object_or_404, redirect
import json

# FORMULARIO
from .forms import InvestmentPlanForms
# FORMATO
from apps.financings.formato import formatear_numero

# MODELOS
from apps.customers.models import Customer, CreditCounselor
from .models import InvestmentPlan, ExpedientePlanNotario
from apps.users.models import User
from apps.FinancialInformation.models import Reference, WorkingInformation, OtherSourcesOfIncome
from apps.addresses.models import Address
from apps.subsidiaries.models import Subsidiary
from apps.documents.models import DocumentExpediente, DocumentCustomer
from apps.pictures.models import ImagenCustomer
from apps.financings.models import Credit as Credito

# LIBRERIAS PARA CRUD
from django.contrib import messages

# Decoradores
from django.contrib.auth.decorators import login_required
from project.decorador import usuario_activo
from dateutil.relativedelta import relativedelta
#SCRIPTS
from scripts.recoleccion_permisos import recorrer_los_permisos_usuario
from project.send_mail import send_email_new_customer
from scripts.conversion_datos import model_to_dict
# Create your views here.
from apps.financings.views.creditos.funciones import generar_codigo_seguridad
from django.views.decorators.csrf import ensure_csrf_cookie 


# Generando Plan de pagos
from apps.financings.clases.paymentplan import PaymentPlan
from apps.financings.clases.credit import Credit
# Tiempo
from datetime import datetime,timedelta, date

def _serializar_working_info_cliente(customer_obj):
    """Serializa WorkingInformation y Dirección de Trabajo (Address) del cliente para autocompletar garantía LABORAL."""
    data = {}
    wi = WorkingInformation.objects.filter(customer_id=customer_obj).first()
    if wi:
        data.update({
            'position': wi.position or '',
            'company_name': wi.company_name or '',
            'start_date': wi.start_date.strftime('%Y-%m-%d') if wi.start_date else '',
            'description': wi.description or '',
            'salary': float(wi.salary) if wi.salary is not None else '',
            'working_hours': wi.working_hours or '',
            'phone_number': wi.phone_number or '',
            'source_of_income': wi.source_of_income or '',
            'income_detail': wi.income_detail or '',
            'employment_status': wi.employment_status or '',
        })

    addr = Address.objects.filter(customer_id=customer_obj, type_address='Dirección de Trabajo').first()
    if addr:
        data.update({
            'street': addr.street or '',
            'number': addr.number or '',
            'city': addr.city or '',
            'state': addr.state or '',
            'country': addr.country or 'GUATEMALA',
            'type_address': addr.type_address or 'Dirección de Trabajo',
            'codigo_postal': addr.codigo_postal or '',
            'latitud': addr.latitud or '',
            'longitud': addr.longitud or '',
            'direccion_url': addr.direccion_url or '',
        })

    return data


@login_required
@usuario_activo
def create_plan_financiamiento(request, customer_code):
    customer_id = get_object_or_404(Customer, customer_code=customer_code)
    cantidad = Reference.objects.filter(customer_id=customer_id)
    template_name = 'InvestmentPlan/create.html'
    sucursal = Subsidiary.objects.get(id=request.session['sucursal_id'])

    asesor_autenticado = CreditCounselor.objects.filter(usuario=request.user).first()
    es_asesor = False

    if asesor_autenticado is not None and request.user.rol.role_name == 'Asesor de Crédito':
        es_asesor = True
    
    #num = generar_codigo_seguridad(usuario_regis=request.user, accion='Solicitud de Credito.')
    request.session['codigo_migracion'] = 2026

   
    
    context = {
        'customer_id':customer_id,
        'sucursal': sucursal,
        'customer_code':customer_code,
        'es_asesor':es_asesor,
        'permisos':recorrer_los_permisos_usuario(request),
        'disponibilidad_efectiva': formatear_numero(customer_id.disponibilidad_efectiva()),
        'working_info_json': json.dumps(_serializar_working_info_cliente(customer_id), default=str),

    }
    return render(request, template_name, context)

@login_required
@usuario_activo
def delete_plan_financiamiento(request, id,customer_code):
    plan = get_object_or_404(InvestmentPlan, id = id)
    plan.delete()
    return redirect('customers:detail',customer_code)


@login_required
@usuario_activo
def gestion_de_expedientes_notarios(request, id):
    plan = get_object_or_404(InvestmentPlan, id=id)
    customer_code = plan.customer_id.customer_code

    if plan.estado_aprobacion != 'ACEPTADO':
        return redirect('customers:detail',customer_code)

    notarios_lista = plan.notarios or []
    expediente_existente = ExpedientePlanNotario.objects.filter(investment_plan=plan)

    if not notarios_lista and not expediente_existente.exists():
        
        # Manejar el caso cuando no hay notarios asignados
        return redirect('customers:detail',customer_code)

    ids_notarios = [notario.get('id') for notario in notarios_lista if notario.get('id')]

    ids_unicos = set(ids_notarios)

    if len(ids_unicos) == 1:
        # CASO 1: Todos los módulos están asignados al mismo notario (ej. ID 1 y ID 1)
        id_unico = list(ids_unicos)[0]
        try:
            user_notario = User.objects.get(id=id_unico)

            return redirect('investment_plan:subir_archivos', plan.id, user_notario.id)
            
        except User.DoesNotExist:
            pass  # Manejo de error si el usuario no existe en la base de datos

   
    usando_ids_unicos = User.objects.filter(id__in=ids_unicos)

    if not usando_ids_unicos:
        messages.error(request, 'Esta Solicitud De Credito No Tiene Notario.')
        return redirect('investment_plan:lista_expedientes_notarios', expediente_existente.uuid)


    template_name = 'InvestmentPlan/gestion_de_expedientes_notarios.html'
    context = {
        'plan_id': plan.id,
        'permisos': recorrer_los_permisos_usuario(request),
        'sucursales': usando_ids_unicos,
    }
    return render(request, template_name, context)



@login_required
@usuario_activo
@ensure_csrf_cookie
def subir_archivos_expedientes_notarios(request,plan_id,user_id):
  
    template_name = 'InvestmentPlan/expediente.html'

    plan = get_object_or_404(InvestmentPlan, id=plan_id)
    notario = get_object_or_404(User, id=user_id)

   
    expediente_existente, created = ExpedientePlanNotario.objects.get_or_create(investment_plan=plan, notario=notario)


    context = {
        'plan': plan,
        'notario': notario, 
        'expediente_id':expediente_existente.id,
        'permisos': recorrer_los_permisos_usuario(request),
        'codigo': expediente_existente.uuid,
    }
    
    return render(request, template_name, context)

    
@login_required
@usuario_activo
def editar_asunto_expediente(request, plan_id):
    expedientes = ExpedientePlanNotario.objects.get(id=plan_id)
    

    if request.method == 'POST':
        asunto_expediente = request.POST.get('asunto_expediente')
        expedientes.asunto_expediente = asunto_expediente
        expedientes.save()
        messages.success(request, 'Asunto del expediente actualizado correctamente.')
        return redirect('investment_plan:lista_expedientes_notarios', expedientes.uuid)

    context = {
        'expedientes': expedientes,
        'permisos': recorrer_los_permisos_usuario(request),
    }
    return render(request, 'InvestmentPlan/editar_asunto_expediente.html', context)


def lista_expedientes_notarios(request, uuid):
    
    template_name = 'InvestmentPlan/lista_expedientes_notarios.html'
    expedientes = ExpedientePlanNotario.objects.get(uuid=uuid)

    plan = expedientes.investment_plan
    notarios = plan.listado_de_notarios()
    siguiente_expediente = None
    if notarios:

        siguiente_expediente = ExpedientePlanNotario.objects.filter(
            notario__id__in = notarios, investment_plan = plan

        ).exclude(id=expedientes.id)
    es_autenticado = request.user.is_authenticated

    
    customer_code = plan.customer_id.customer_code

    fiadores_lista = plan.fiador or []
    fiadores = None
    informacion_laboral = None
    imagen = None
    document = None

    if  fiadores_lista:
        ids_fiadores = [fiador.get('id') for fiador in fiadores_lista if fiador.get('id')]
        ids_unicos_fiadores = set(ids_fiadores)
        fiadores = Customer.objects.filter(id__in = ids_unicos_fiadores)
        informacion_laboral = WorkingInformation.objects.filter(customer_id__id__in = ids_unicos_fiadores)
        imagen = ImagenCustomer.objects.filter(customer_id__id__in = ids_unicos_fiadores)
        document = DocumentCustomer.objects.filter(customer_id__id__in = ids_unicos_fiadores)

    cliente = Customer.objects.get(customer_code = customer_code)




    context = {
        'expedientes': expedientes,
        'expediente_id': expedientes.id,
        'documentos':DocumentExpediente.objects.filter(expediente=expedientes),
        'es_autenticado': es_autenticado,
        'permisos': recorrer_los_permisos_usuario(request),
        'plan': plan,
        'customer_code': customer_code,
        'cliente': cliente,
        'fiadores': fiadores,
        'informacion_laboral':informacion_laboral,
        'imagen': imagen,
        'document': document,
        'siguiente_expediente':siguiente_expediente
    }

    return render(request, template_name, context)


@login_required
@usuario_activo
def update_plan_financiamiento(request, id, customer_code):
    num = generar_codigo_seguridad(usuario_regis=request.user, accion='Solicitud de Credito.')
    request.session['codigo_migracion'] = num
    template_name = 'InvestmentPlan/create.html'
    get_plan = get_object_or_404(InvestmentPlan, id=id)
    customer_id = get_object_or_404(Customer, customer_code=customer_code)
    sucursal = Subsidiary.objects.get(id=request.session['sucursal_id'])
    asesor_autenticado = CreditCounselor.objects.filter(usuario=request.user).first()
    es_asesor = False

    if asesor_autenticado is not None and request.user.rol.role_name == 'Asesor de Crédito':
        es_asesor = True

    fiadores_preload = []
    fiadores_raw = get_plan.fiador or []
    if isinstance(fiadores_raw, dict):
        fiadores_raw = [fiadores_raw]
    fiador_ids = [f.get('id') for f in fiadores_raw if isinstance(f, dict) and f.get('id')]
    fiadores_db = {
        c.id: f"{c.customer_code} - {c.first_name} {c.last_name}".strip()
        for c in Customer.objects.filter(id__in=fiador_ids)
    }
    for f in fiadores_raw:
        if isinstance(f, dict) and f.get('id'):
            fid = f.get('id')
            fiadores_preload.append({
                'id': fid,
                'nombre': fiadores_db.get(fid, f.get('nombre') or f"Cliente #{fid}"),
                'garantias': f.get('garantias') or [],
            })

    creditos_preload = []
    creditos_raw = get_plan.credito_anterior_vigente or []
    if isinstance(creditos_raw, dict):
        creditos_raw = [creditos_raw]
    credito_ids = [c.get('id') for c in creditos_raw if isinstance(c, dict) and c.get('id')]
    creditos_db = {
        cr.id: f"Crédito: {cr.codigo_credito}"
        for cr in Credito.objects.filter(id__in=credito_ids)
    }
    for c in creditos_raw:
        if isinstance(c, dict) and c.get('id'):
            cid = c.get('id')
            creditos_preload.append({
                'id': cid,
                'codigo_credito': creditos_db.get(cid, c.get('codigo_credito') or f"Crédito #{cid}"),
            })

    preload_data = {
        'id': get_plan.id,
        'estado_aprobacion': get_plan.estado_aprobacion or 'PENDIENTE',
        'tipo_solicitud': get_plan.tipo_solicitud or '',
        'cargos_administrativos': get_plan.cargos_administrativos or [],
        'numero_de_cuenta': get_plan.numero_de_cuenta or {},
        'tipo_documento': get_plan.tipo_documento or '',
        'tipos_documento': get_plan.get_tipos_documento(),
        'clase_de_documento': get_plan.clase_de_documento or '',
        'tipo_pagare': get_plan.tipo_pagare or '',
        'fiadores': fiadores_preload,
        'creditos': creditos_preload,
        'garantias': get_plan.garantias or [],
        'notarios': get_plan.notarios or [],
    }

    context = {
        'plan': get_plan,  # <-- AGREGADO: Enviamos el objeto con los datos existentes
        'preload_data_json': json.dumps(preload_data, default=str),
        'working_info_json': json.dumps(_serializar_working_info_cliente(customer_id), default=str),
        'customer_id': customer_id,
        'cliente': customer_id, # Asegura compatibilidad si usabas cliente.id en el hidden input
        'sucursal': sucursal,
        'customer_code': customer_code,
        'es_asesor':es_asesor,
        'permisos': recorrer_los_permisos_usuario(request),
        'disponibilidad_efectiva': formatear_numero(customer_id.disponibilidad_efectiva()),
    }
    return render(request, template_name, context)

@login_required
@usuario_activo
def detalle_plan_inversion(request, plan_id):
    plan = get_object_or_404(InvestmentPlan, id=plan_id)
    template_name = 'InvestmentPlan/investment_plan_detail.html'
    cliente = plan.customer_id
    sucursal = plan.sucursal
    gracia = plan.plazo_gracia if plan.plazo_gracia else 0
    dia = datetime.now().date()
    
    plazo = plan.plazo if plan.plazo else 1
    tasa_interes = plan.get_tasa()
    forma_pago = plan.forma_de_pago if plan.forma_de_pago else 'NIVELADA'
    fecha_inicio = plan.fecha_inicio if plan.fecha_inicio else dia
    
    credito = Credit('', plan.total_value_of_the_product_or_service, plazo, tasa_interes, forma_pago, 'MENSUAL', fecha_inicio.strftime('%Y-%m-%d'), 'CONSUMO', cliente, None,None,gracia)
    plan_pago = PaymentPlan(credito)
    
    cuotas = plan_pago.generar_plan()     # <--- AJUSTA si tu método es otro

    fiadores_lista = plan.fiador or []
    fiadores = None

    credito_anterior_vigente_lista = plan.credito_anterior_vigente or []
    credito_anterior_vigente = None
   
    
    if fiadores_lista:
        ids_fiadores = [fiador.get('id') for fiador in fiadores_lista if fiador.get('id')]
        ids_unicos_fiadores = set(ids_fiadores)
        fiadores = Customer.objects.filter(id__in = ids_unicos_fiadores)

    if credito_anterior_vigente_lista:
        ids_credito_anterior_vigente = [credito.get('id') for credito in credito_anterior_vigente_lista if credito.get('id')]
        ids_unicos_credito_anterior_vigente = set(ids_credito_anterior_vigente)
        credito_anterior_vigente = Credito.objects.filter(id__in = ids_unicos_credito_anterior_vigente)
    
    context = {
        'plan': plan,  # <-- AGREGADO: Enviamos el objeto con los datos existentes
        'permisos': recorrer_los_permisos_usuario(request),
        'plan_pagos': cuotas,
        'total_cuota':formatear_numero(plan_pago.calcular_total_cuotas()),
        'total_capital':formatear_numero(plan_pago.calcular_total_capital()),
        'total_interes':formatear_numero(plan_pago.calcular_total_interes()),
        'customer_code': cliente.customer_code,
        'fiadores':fiadores,
        'credito_anterior_vigente':credito_anterior_vigente,
    }
    return render(request, template_name, context)

