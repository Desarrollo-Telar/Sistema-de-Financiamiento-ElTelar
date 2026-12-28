from datetime import datetime
from decimal import Decimal

from django.db.models import Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.generic import TemplateView
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from apps.financings.formato import formatear_numero
from apps.financings.models import AccountStatement, Banco, Payment, Recibo

def report_pagos_generales(request, anio, mes):
    filtro_seleccionado = f'BOLETAS GENERALES {mes} {anio}'
    sucursal = request.session['sucursal_id']
    filters = Q()
    filters &= Q(fecha__year=anio)
    filters &= Q(fecha__month=mes)
    filters &= Q(pago__credit__isnull=False)
    #filters &= Q(pago__registro_ficticio=False)
    reportes = Recibo.objects.filter(filters,sucursal=sucursal).order_by('id')

     # Crear el archivo Excel
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = f"Reporte de {filtro_seleccionado}"

    # Agregar encabezados
    sheet['A1'] = f'REPORTE SOBRE {filtro_seleccionado}'
    
    sheet.append(["#", "FECHA", "FECHA DE PAGO","CODIGO DEL CREDITO", "CLIENTE", "NIT","No. RECIBO","NO. REFERENCIA", "MONTO PAGADO", "MORA PAGADA", "INTERES VENCIDO", "INTERES DEL MES",
                  "INTERES TOTAL","INTERES PAGADO", "PAGO DEL INTERES VENCIDO","PAGO DEL INTERES DEL MES","CAPITAL APORTADO","DIFERENCIA","BOLETA FICTICIA","STATUS DEL CREDITO", "ASESOR DE CREDITO"])

    # Agregar los datos al archivo Excel
    for idx, reporte in enumerate(reportes, start=1):
        monto = reporte.total
        diferencia = 0

        # Agregar los datos a la fila correspondiente
        mensaje = None
        if reporte.pago.credit.estado_aportacion:
            mensaje = 'VIGENTE'
        elif reporte.pago.credit.estado_aportacion is None:
            mensaje = 'SIN APORTACIONES'
        else:
            mensaje = 'EN ATRASO'

        aportacion = mensaje
        s_fecha = 'VIGENTE' if reporte.pago.credit.estados_fechas else 'EN ATRASO'
        estados_credito = f'Status de Aportación: {aportacion},\nStatus por Fecha: {s_fecha}'

        diferencia = reporte.total - (reporte.mora_pagada + reporte.interes_pagado + reporte.aporte_capital)

        interes_mes = Decimal(reporte.interes) - Decimal(reporte.interes_vencido())

        sheet.append([
            idx, 
            str(reporte.fecha),
            str(reporte.pago.fecha_emision.date()),
            str(reporte.pago.credit.codigo_credito),
            str(reporte.cliente),
            str(reporte.cliente.number_nit),
            str(reporte.recibo),
            str(reporte.pago.numero_referencia),
            str(reporte.Ftotal()),
            str(reporte.Fmora_pagada()),
            str(formatear_numero(reporte.interes_vencido())),
            str(formatear_numero(interes_mes)),
            str(formatear_numero(reporte.interes)),
            str(reporte.Finteres_pagado()),
            str(formatear_numero(reporte.calculo_interes_vencido_pagado())),
            str(formatear_numero(reporte.calculo_interes_mes_pagado())),
            str(reporte.Faporte_capital()),
            str(formatear_numero(diferencia)),
            str(reporte.pago.get_registro_ficticio()),
            estados_credito,
            str(reporte.cliente.new_asesor_credito)
        ])

    # Crear respuesta HTTP para descargar el archivo Excel
    response = HttpResponse(content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    response['Content-Disposition'] = f'attachment; filename="reportes_sobre_pagos_{filtro_seleccionado}.xlsx"'

    # Guardar el archivo en la respuesta
    workbook.save(response)
    return response


def report_pagos(request, filtro_seleccionado, anio, mes, total):
    # Mapeo de filtros válidos
    filtros_validos = {
        'mora_pagada': 'mora_pagada__gt',
        'interes_pagado': 'interes_pagado__gt',
        'aporte_capital': 'aporte_capital__gt',
        'general':'general'
    }
    filters = Q()
    filters &= Q(fecha__year=anio)
    filters &= Q(fecha__month=mes)
    #filters &= Q(pago__registro_ficticio=False)
    filters &= Q(pago__credit__isnull=False)
    sucursal = request.session['sucursal_id']
    filters &= Q(sucursal=sucursal)

   

    # Filtrar los reportes
    reportes = None
    
    # Si el filtro seleccionado es válido, aplicar el filtro adicional
    if filtro_seleccionado in filtros_validos:
        if filtro_seleccionado == 'general':
            return redirect('report_pagos_generales',str(anio), str(mes))
        
        filtro_dinamico = {filtros_validos[filtro_seleccionado]: 0}
        reportes = Recibo.objects.filter(filters).filter(**filtro_dinamico)
        

    # Crear el archivo Excel
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = f"Reporte de {filtro_seleccionado}"

    # Agregar encabezados
    sheet['A1'] = f'REPORTE SOBRE {filtro_seleccionado}'
    sheet['F1'] = str(total)
    sheet.append(["#", "FECHA", "CODIGO DEL CREDITO", "CLIENTE", "NO. REFERENCIA", "MONTO PAGADO", "BOLETA FICTICIA","STATUS DEL CREDITO APORTACION", "STATUS DEL CREDITO POR FECHA", "OFICINA"])

    # Agregar los datos al archivo Excel
    for idx, reporte in enumerate(reportes, start=1):
        monto = None

        # Seleccionar el monto correcto según el filtro
        if filtro_seleccionado == 'mora_pagada':
            monto = reporte.mora_pagada
        elif filtro_seleccionado == 'interes_pagado':
            monto = reporte.interes_pagado
        elif filtro_seleccionado == 'aporte_capital':
            monto = reporte.aporte_capital

        # Agregar los datos a la fila correspondiente
        mensaje = None
        if reporte.pago.credit.estado_aportacion:
            mensaje = 'VIGENTE'
        elif reporte.pago.credit.estado_aportacion is None:
            mensaje = 'SIN APORTACIONES'
        else:
            mensaje = 'EN ATRASO'

        aportacion = mensaje
        s_fecha = 'VIGENTE' if reporte.pago.credit.estados_fechas else 'EN ATRASO'
       
        sheet.append([
            idx, 
            str(reporte.fecha),
            str(reporte.pago.credit.codigo_credito),
            str(reporte.cliente),
            str(reporte.pago.numero_referencia),
            str(monto),
            str(reporte.pago.get_registro_ficticio()),
            str(aportacion),
            str(s_fecha),
            str(reporte.sucursal.nombre)
            
        ])

    # Crear respuesta HTTP para descargar el archivo Excel
    response = HttpResponse(content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    response['Content-Disposition'] = f'attachment; filename="reportes_sobre_pagos_{filtro_seleccionado}.xlsx"'

    # Guardar el archivo en la respuesta
    workbook.save(response)
    return response


class ReportePagosCreditos(TemplateView):
    """
    Genera un reporte dinámico en Excel de los pagos de créditos.

    Parámetros opcionales vía GET:
        - filtro: 'mora_pagada', 'interes_pagado', 'aporte_capital', 'todos' (por defecto 'todos')
        - mes: número de mes (1-12)
        - anio: año (ej. 2026)
        - q: búsqueda opcional por código de crédito, cliente, NIT, número de recibo o referencia
    """

    FILTROS_CONFIG = {
        'mora_pagada': {
            'lookup': 'mora_pagada__gt',
            'titulo': 'MORA PAGADA',
            'hoja': 'Pagos Creditos - Mora',
            'columna': 'MORA PAGADA',
        },
        'interes_pagado': {
            'lookup': 'interes_pagado__gt',
            'titulo': 'INTERES PAGADO',
            'hoja': 'Pagos Creditos - Interes',
            'columna': 'INTERES PAGADO',
        },
        'aporte_capital': {
            'lookup': 'aporte_capital__gt',
            'titulo': 'APORTE A CAPITAL',
            'hoja': 'Pagos Creditos - Capital',
            'columna': 'CAPITAL APORTADO',
        },
    }

    def query_filtro(self):
        filtro = (
            self.request.GET.get('filtro')
            or self.request.GET.get('filtro_seleccionado')
            or 'todos'
        ).strip().lower()

        if filtro in self.FILTROS_CONFIG:
            return filtro
        return 'todos'

    def query_mes(self):
        mes = (self.request.GET.get('mes') or '').strip()
        if mes.isdigit() and 1 <= int(mes) <= 12:
            return int(mes)
        return None

    def query_anio(self):
        anio = (self.request.GET.get('anio') or '').strip()
        if anio.isdigit():
            return int(anio)
        return None

    def query(self):
        return (self.request.GET.get('q') or '').strip()

    def get_queryset(self):
        try:
            sucursal_id = self.request.session.get('sucursal_id')
            filtro = self.query_filtro()
            mes = self.query_mes()
            anio = self.query_anio()
            query = self.query()

            filters = Q(pago__credit__isnull=False)

            if sucursal_id:
                filters &= Q(sucursal_id=sucursal_id)

            if anio:
                filters &= Q(fecha__year=anio)

            if mes:
                filters &= Q(fecha__month=mes)

            if query:
                query_filters = (
                    Q(pago__credit__codigo_credito__icontains=query)
                    | Q(pago__numero_referencia__icontains=query)
                    | Q(cliente__first_name__icontains=query)
                    | Q(cliente__last_name__icontains=query)
                    | Q(cliente__customer_code__icontains=query)
                    | Q(cliente__number_nit__icontains=query)
                )
                if query.isdigit():
                    query_filters |= Q(recibo=int(query))
                filters &= query_filters

            queryset = Recibo.objects.filter(filters).select_related(
                'pago',
                'pago__credit',
                'pago__credit__customer_id',
                'cliente',
                'cliente__new_asesor_credito',
                'cuota',
                'sucursal',
            )

            if filtro in self.FILTROS_CONFIG:
                lookup = self.FILTROS_CONFIG[filtro]['lookup']
                queryset = queryset.filter(**{lookup: 0})

            return queryset.order_by('fecha', 'id')
        except Exception as e:
            print(f"Error al filtrar el queryset de pagos de creditos: {e}")
            return Recibo.objects.none()

    @staticmethod
    def _obtener_estados_credito(credito):
        if credito.estado_aportacion:
            aportacion = 'VIGENTE'
        elif credito.estado_aportacion is None:
            aportacion = 'SIN APORTACIONES'
        else:
            aportacion = 'EN ATRASO'

        s_fecha = 'VIGENTE' if credito.estados_fechas else 'EN ATRASO'
        return aportacion, s_fecha

    @staticmethod
    def _descripcion_periodo(mes, anio):
        partes = []
        if mes:
            partes.append(f"Mes: {mes:02d}")
        if anio:
            partes.append(f"Año: {anio}")
        return " | ".join(partes) if partes else "Todos los periodos"

    @staticmethod
    def _obtener_saldos_estado_cuenta(reportes_list):
        """
        Obtiene en una sola consulta el saldo_pendiente de AccountStatement
        indexado por numero_referencia.
        """
        referencias = [
            r.pago.numero_referencia
            for r in reportes_list
            if r.pago and r.pago.numero_referencia
        ]
        if not referencias:
            return {}
        return dict(
            AccountStatement.objects.filter(
                numero_referencia__in=referencias
            ).values_list('numero_referencia', 'saldo_pendiente')
        )

    def get(self, request, *args, **kwargs):
        filtro = self.query_filtro()
        mes = self.query_mes()
        anio = self.query_anio()
        queryset = self.get_queryset()
        periodo = self._descripcion_periodo(mes, anio)

        workbook = Workbook()
        sheet = workbook.active

        header_font = Font(bold=True, color="FFFFFF")
        header_fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
        bold_font = Font(bold=True)
        currency_format = '#,##0.00'

        if filtro in self.FILTROS_CONFIG:
            config = self.FILTROS_CONFIG[filtro]
            sheet.title = config['hoja']

            total_monto = queryset.aggregate(total=Sum(filtro))['total'] or Decimal('0.00')
            reportes_list = list(queryset)
            incluir_saldo_restante = (filtro == 'aporte_capital')
            saldos_por_referencia = (
                self._obtener_saldos_estado_cuenta(reportes_list)
                if incluir_saldo_restante
                else {}
            )

            sheet['A1'] = f"REPORTE DE PAGOS CREDITOS - {config['titulo']} ({periodo})"
            sheet['A1'].font = bold_font
            sheet['F1'] = f"Total: Q{formatear_numero(total_monto)}"
            sheet['F1'].font = bold_font

            encabezados = [
                "#",
                "FECHA",
                "CODIGO DEL CREDITO",
                "CLIENTE",
                "NO. REFERENCIA",
                config['columna'],
            ]
            if incluir_saldo_restante:
                encabezados.append("SALDO CAPITAL RESTANTE")
            encabezados.extend([
                "BOLETA FICTICIA",
                "STATUS DEL CREDITO APORTACION",
                "STATUS DEL CREDITO POR FECHA",
                "OFICINA",
            ])

            sheet.append(encabezados)
            for cell in sheet[2]:
                cell.font = header_font
                cell.fill = header_fill
                cell.alignment = Alignment(horizontal="center", vertical="center")

            for idx, reporte in enumerate(reportes_list, start=1):
                credito = reporte.pago.credit
                cliente = reporte.cliente or credito.customer_id
                aportacion, s_fecha = self._obtener_estados_credito(credito)
                monto = getattr(reporte, filtro, Decimal('0.00')) or Decimal('0.00')

                fila = [
                    idx,
                    str(reporte.fecha),
                    str(credito.codigo_credito),
                    str(cliente) if cliente else "",
                    str(reporte.pago.numero_referencia or ''),
                    float(monto),
                ]
                saldo_restante = None
                if incluir_saldo_restante:
                    saldo_restante = saldos_por_referencia.get(reporte.pago.numero_referencia)
                    fila.append(float(saldo_restante) if saldo_restante is not None else "---")

                fila.extend([
                    str(reporte.pago.get_registro_ficticio()),
                    aportacion,
                    s_fecha,
                    str(reporte.sucursal.nombre) if reporte.sucursal else "",
                ])
                sheet.append(fila)

                row_idx = sheet.max_row
                sheet.cell(row=row_idx, column=6).number_format = currency_format
                if incluir_saldo_restante and saldo_restante is not None:
                    sheet.cell(row=row_idx, column=7).number_format = currency_format

            # Fila de total
            fila_total = ["", "", "", "", "TOTAL", float(total_monto)]
            if incluir_saldo_restante:
                fila_total.append("")
            fila_total.extend(["", "", "", ""])
            sheet.append(fila_total)

            total_row = sheet.max_row
            sheet.cell(row=total_row, column=5).font = bold_font
            sheet.cell(row=total_row, column=6).font = bold_font
            sheet.cell(row=total_row, column=6).number_format = currency_format
        else:
            sheet.title = "Pagos Creditos - Todos"

            reportes_list = list(queryset)
            saldos_por_referencia = self._obtener_saldos_estado_cuenta(reportes_list)

            sheet['A1'] = f"REPORTE DE PAGOS CREDITOS - TODOS ({periodo})"
            sheet['A1'].font = bold_font

            encabezados = [
                "#",
                "FECHA",
                "FECHA DE PAGO",
                "CODIGO DEL CREDITO",
                "CLIENTE",
                "NIT",
                "No. RECIBO",
                "NO. REFERENCIA",
                "MONTO PAGADO",
                "MORA PAGADA",
                "INTERES VENCIDO",
                "INTERES DEL MES",
                "INTERES TOTAL",
                "INTERES PAGADO",
                "PAGO DEL INTERES VENCIDO",
                "PAGO DEL INTERES DEL MES",
                "CAPITAL APORTADO",
                "SALDO CAPITAL RESTANTE",
                "DIFERENCIA",
                "BOLETA FICTICIA",
                "STATUS DEL CREDITO",
                "ASESOR DE CREDITO",
                "OFICINA"
            ]
            sheet.append(encabezados)
            for cell in sheet[2]:
                cell.font = header_font
                cell.fill = header_fill
                cell.alignment = Alignment(horizontal="center", vertical="center")

            total_pagado = Decimal('0.00')
            total_mora = Decimal('0.00')
            total_interes_vencido = Decimal('0.00')
            total_interes_mes = Decimal('0.00')
            total_interes = Decimal('0.00')
            total_interes_pagado = Decimal('0.00')
            total_pago_interes_vencido = Decimal('0.00')
            total_pago_interes_mes = Decimal('0.00')
            total_capital = Decimal('0.00')
            total_diferencia = Decimal('0.00')

            for idx, reporte in enumerate(reportes_list, start=1):
                credito = reporte.pago.credit
                cliente = reporte.cliente or credito.customer_id
                aportacion, s_fecha = self._obtener_estados_credito(credito)
                estados_credito = f"Status de Aportación: {aportacion},\nStatus por Fecha: {s_fecha}"

                monto_total = Decimal(reporte.total or 0)
                mora_pagada = Decimal(reporte.mora_pagada or 0)
                interes_total = Decimal(reporte.interes or 0)
                interes_pagado = Decimal(reporte.interes_pagado or 0)
                aporte_capital = Decimal(reporte.aporte_capital or 0)
                diferencia = monto_total - (mora_pagada + interes_pagado + aporte_capital)

                if reporte.cuota:
                    interes_vencido = Decimal(reporte.interes_vencido())
                    interes_mes = interes_total - interes_vencido
                    pago_interes_vencido = Decimal(reporte.calculo_interes_vencido_pagado())
                    pago_interes_mes = Decimal(reporte.calculo_interes_mes_pagado())
                else:
                    interes_vencido = Decimal('0.00')
                    interes_mes = interes_total
                    pago_interes_vencido = Decimal('0.00')
                    pago_interes_mes = interes_pagado

                saldo_restante = saldos_por_referencia.get(reporte.pago.numero_referencia)

                total_pagado += monto_total
                total_mora += mora_pagada
                total_interes_vencido += interes_vencido
                total_interes_mes += interes_mes
                total_interes += interes_total
                total_interes_pagado += interes_pagado
                total_pago_interes_vencido += pago_interes_vencido
                total_pago_interes_mes += pago_interes_mes
                total_capital += aporte_capital
                total_diferencia += diferencia

                fecha_pago = (
                    str(reporte.pago.fecha_emision.date())
                    if reporte.pago and reporte.pago.fecha_emision
                    else ""
                )

                sheet.append([
                    idx,
                    str(reporte.fecha),
                    fecha_pago,
                    str(credito.codigo_credito),
                    str(cliente) if cliente else "",
                    str(cliente.number_nit) if cliente else "",
                    str(reporte.recibo),
                    str(reporte.pago.numero_referencia or ''),
                    float(monto_total),
                    float(mora_pagada),
                    float(interes_vencido),
                    float(interes_mes),
                    float(interes_total),
                    float(interes_pagado),
                    float(pago_interes_vencido),
                    float(pago_interes_mes),
                    float(aporte_capital),
                    float(saldo_restante) if saldo_restante is not None else "---",
                    float(diferencia),
                    str(reporte.pago.get_registro_ficticio()),
                    estados_credito,
                    str(cliente.new_asesor_credito) if cliente else "",
                    str(reporte.sucursal.nombre) if reporte.sucursal else "",
                ])

                row_idx = sheet.max_row
                for col_idx in range(9, 20):
                    if col_idx == 18 and saldo_restante is None:
                        continue
                    sheet.cell(row=row_idx, column=col_idx).number_format = currency_format

            # Fila de totales
            sheet.append([
                "", "", "", "", "", "", "", "TOTALES",
                float(total_pagado),
                float(total_mora),
                float(total_interes_vencido),
                float(total_interes_mes),
                float(total_interes),
                float(total_interes_pagado),
                float(total_pago_interes_vencido),
                float(total_pago_interes_mes),
                float(total_capital),
                "",
                float(total_diferencia),
                "", "", "",
            ])
            total_row = sheet.max_row
            sheet.cell(row=total_row, column=8).font = bold_font
            for col_idx in list(range(9, 18)) + [19]:
                cell = sheet.cell(row=total_row, column=col_idx)
                cell.font = bold_font
                cell.number_format = currency_format

        # Ajustar ancho de columnas automáticamente (omitiendo fila 1 de título largo)
        for col in sheet.columns:
            col_letter = col[0].column_letter
            max_len = max((len(str(cell.value or '')) for cell in col[1:]), default=10)
            sheet.column_dimensions[col_letter].width = min(max(max_len + 3, 12), 50)

        # Construir nombre dinámico del archivo
        nombre_partes = ["reporte_pagos_creditos", filtro]
        if mes:
            nombre_partes.append(f"mes_{mes:02d}")
        if anio:
            nombre_partes.append(f"anio_{anio}")
        nombre_partes.append(datetime.now().strftime('%Y-%m-%d_%H-%M-%S'))
        filename = "_".join(nombre_partes) + ".xlsx"

        response = HttpResponse(
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        workbook.save(response)
        return response
