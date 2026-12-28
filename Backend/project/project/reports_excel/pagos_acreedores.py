from datetime import datetime
from decimal import Decimal

from django.db.models import Q, Sum
from django.http import HttpResponse
from django.views.generic import TemplateView
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from apps.financings.formato import formatear_numero
from apps.financings.models import Banco, Payment, Recibo

def report_pagos_generales_acreedores(request, anio, mes):
    filtro_seleccionado = f'BOLETAS GENERALES {mes} {anio}'
    sucursal = request.session['sucursal_id']
    filters = Q()
    filters &= Q(fecha__year=anio)
    filters &= Q(fecha__month=mes)
    filters &= Q(pago__acreedor__isnull=False)

    reportes = Recibo.objects.filter(filters,sucursal=sucursal)

     # Crear el archivo Excel
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = f"Reporte de {filtro_seleccionado}"

    # Agregar encabezados
    sheet['A1'] = f'REPORTE SOBRE {filtro_seleccionado}'
    
    sheet.append(["#", "FECHA", "CODIGO DEL ACREEDOR", "NOMBRE", "NO. REFERENCIA", "MONTO PAGADO", "MORA PAGADA"
                  ,"INTERES PAGADO", "CAPITAL APORTADO","SALDO CAPITAL PENDIENTE","SALDO ACTUAL","STATUS DEL ACREEDOR"])

    # Agregar los datos al archivo Excel
    for idx, reporte in enumerate(reportes, start=1):
        monto = reporte.total

        # Agregar los datos a la fila correspondiente
        mensaje = None
        if reporte.pago.acreedor.estado_aportacion:
            mensaje = 'VIGENTE'
        elif reporte.pago.acreedor.estado_aportacion is None:
            mensaje = 'SIN APORTACIONES'
        else:
            mensaje = 'EN ATRASO'

        aportacion = mensaje
        s_fecha = 'VIGENTE' if reporte.pago.acreedor.estados_fechas else 'EN ATRASO'
        sheet.append([
            idx, 
            str(reporte.fecha),
            str(reporte.pago.acreedor.codigo_acreedor),
            str(reporte.pago.acreedor.nombre_acreedor),
            str(reporte.pago.numero_referencia),
            str(reporte.Ftotal()),
            str(reporte.Fmora_pagada()),
            str(reporte.Finteres_pagado()),
            str(reporte.Faporte_capital()),
            str(reporte.cuota.acreedor.formato_saldo_pendiente()),
            str(reporte.cuota.acreedor.formato_saldo_actual()),
            f"Status de Aportación: {aportacion}, "
            f"Status por Fecha: {s_fecha}"
        ])

    # Crear respuesta HTTP para descargar el archivo Excel
    response = HttpResponse(content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    response['Content-Disposition'] = f'attachment; filename="reportes_sobre_pagos_{filtro_seleccionado}.xlsx"'

    # Guardar el archivo en la respuesta
    workbook.save(response)
    return response




def report_pagos_acreedores(request, filtro_seleccionado, anio, mes, total):
    # Mapeo de filtros válidos
    filtros_validos = {
        'mora_pagada': 'mora_pagada__gt',
        'interes_pagado': 'interes_pagado__gt',
        'aporte_capital': 'aporte_capital__gt',
    }
    filters = Q()
    filters &= Q(fecha__year=anio)
    filters &= Q(fecha__month=mes)
    filters &= Q(pago__registro_ficticio=False)
    filters &= Q(pago__acreedor__isnull=False)

   

    # Filtrar los reportes
    reportes = None
    
    # Si el filtro seleccionado es válido, aplicar el filtro adicional
    if filtro_seleccionado in filtros_validos:
        filtro_dinamico = {filtros_validos[filtro_seleccionado]: 0}
        reportes = Recibo.objects.filter(filters).filter(**filtro_dinamico)
        

    # Crear el archivo Excel
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = f"Reporte de {filtro_seleccionado}"

    # Agregar encabezados
    sheet['A1'] = f'REPORTE SOBRE {filtro_seleccionado}'
    sheet['F1'] = str(total)
    sheet.append(["#", "FECHA", "CODIGO DEL ACREEDOR", "NOMBRE DEL ACREEDOR", "NO. REFERENCIA", "MONTO PAGADO", "STATUS DEL ACREEDOR"])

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
        if reporte.pago.acreedor.estado_aportacion:
            mensaje = 'VIGENTE'
        elif reporte.pago.acreedor.estado_aportacion is None:
            mensaje = 'SIN APORTACIONES'
        else:
            mensaje = 'EN ATRASO'

        aportacion = mensaje
        s_fecha = 'VIGENTE' if reporte.pago.acreedor.estados_fechas else 'EN ATRASO'
        sheet.append([
            idx, 
            str(reporte.fecha),
            str(reporte.pago.acreedor.codigo_acreedor),
            str(reporte.pago.acreedor.nombre_acreedor),
            str(reporte.pago.numero_referencia),
            str(monto),
            f"Status de Aportación: {aportacion}, "
            f"Status por Fecha: {s_fecha}"
        ])

    # Crear respuesta HTTP para descargar el archivo Excel
    response = HttpResponse(content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    response['Content-Disposition'] = f'attachment; filename="reportes_sobre_pagos_{filtro_seleccionado}.xlsx"'

    # Guardar el archivo en la respuesta
    workbook.save(response)
    return response


class ReportePagosAcreedores(TemplateView):
    """
    Genera un reporte dinámico en Excel de los pagos de acreedores.

    Parámetros opcionales vía GET:
        - filtro: 'mora_pagada', 'interes_pagado', 'aporte_capital', 'todos' (por defecto 'todos')
        - mes: número de mes (1-12)
        - anio: año (ej. 2026)
        - q: búsqueda opcional por código, nombre del acreedor o número de referencia
    """

    FILTROS_CONFIG = {
        'mora_pagada': {
            'lookup': 'mora_pagada__gt',
            'titulo': 'MORA PAGADA',
            'hoja': 'Pagos Acreedores - Mora',
            'columna': 'MORA PAGADA',
        },
        'interes_pagado': {
            'lookup': 'interes_pagado__gt',
            'titulo': 'INTERES PAGADO',
            'hoja': 'Pagos Acreedores - Interes',
            'columna': 'INTERES PAGADO',
        },
        'aporte_capital': {
            'lookup': 'aporte_capital__gt',
            'titulo': 'APORTE A CAPITAL',
            'hoja': 'Pagos Acreedores - Capital',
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

            filters = Q(
                pago__registro_ficticio=False,
                pago__acreedor__isnull=False,
            )

            if sucursal_id:
                filters &= Q(sucursal_id=sucursal_id)

            if anio:
                filters &= Q(fecha__year=anio)

            if mes:
                filters &= Q(fecha__month=mes)

            if query:
                filters &= (
                    Q(pago__acreedor__codigo_acreedor__icontains=query)
                    | Q(pago__acreedor__nombre_acreedor__icontains=query)
                    | Q(pago__numero_referencia__icontains=query)
                )

            queryset = Recibo.objects.filter(filters).select_related(
                'pago', 'pago__acreedor', 'sucursal'
            )

            if filtro in self.FILTROS_CONFIG:
                lookup = self.FILTROS_CONFIG[filtro]['lookup']
                queryset = queryset.filter(**{lookup: 0})

            return queryset.order_by('fecha', 'id')
        except Exception as e:
            print(f"Error al filtrar el queryset de pagos de acreedores: {e}")
            return Recibo.objects.none()

    @staticmethod
    def _obtener_status_acreedor(acreedor):
        if acreedor.estado_aportacion:
            aportacion = 'VIGENTE'
        elif acreedor.estado_aportacion is None:
            aportacion = 'SIN APORTACIONES'
        else:
            aportacion = 'EN ATRASO'

        s_fecha = 'VIGENTE' if acreedor.estados_fechas else 'EN ATRASO'
        return f"Status de Aportación: {aportacion}, Status por Fecha: {s_fecha}"

    @staticmethod
    def _descripcion_periodo(mes, anio):
        partes = []
        if mes:
            partes.append(f"Mes: {mes:02d}")
        if anio:
            partes.append(f"Año: {anio}")
        return " | ".join(partes) if partes else "Todos los periodos"

    def get(self, request, *args, **kwargs):
        filtro = self.query_filtro()
        mes = self.query_mes()
        anio = self.query_anio()
        reportes = self.get_queryset()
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

            total_monto = reportes.aggregate(total=Sum(filtro))['total'] or Decimal('0.00')

            sheet['A1'] = f"REPORTE DE PAGOS ACREEDORES - {config['titulo']} ({periodo})"
            sheet['A1'].font = bold_font
            sheet['F1'] = f"Total: Q{formatear_numero(total_monto)}"
            sheet['F1'].font = bold_font

            encabezados = [
                "#",
                "FECHA",
                "CODIGO DEL ACREEDOR",
                "NOMBRE DEL ACREEDOR",
                "NO. REFERENCIA",
                config['columna'],
                "STATUS DEL ACREEDOR",
                "OFICINA"
            ]
            sheet.append(encabezados)
            for cell in sheet[2]:
                cell.font = header_font
                cell.fill = header_fill
                cell.alignment = Alignment(horizontal="center", vertical="center")

            for idx, reporte in enumerate(reportes, start=1):
                acreedor = reporte.pago.acreedor
                monto = getattr(reporte, filtro, Decimal('0.00')) or Decimal('0.00')
                sheet.append([
                    idx,
                    str(reporte.fecha),
                    str(acreedor.codigo_acreedor),
                    str(acreedor.nombre_acreedor),
                    str(reporte.pago.numero_referencia or ''),
                    float(monto),
                    self._obtener_status_acreedor(acreedor),
                    str(reporte.sucursal.nombre if reporte.sucursal else 'N/A')
                ])
                sheet.cell(row=sheet.max_row, column=6).number_format = currency_format

            # Fila de total
            sheet.append(["", "", "", "", "TOTAL", float(total_monto), ""])
            total_row = sheet.max_row
            sheet.cell(row=total_row, column=5).font = bold_font
            sheet.cell(row=total_row, column=6).font = bold_font
            sheet.cell(row=total_row, column=6).number_format = currency_format
        else:
            sheet.title = "Pagos Acreedores - Todos"

            totales = reportes.aggregate(
                total_pagado=Sum('total'),
                total_mora=Sum('mora_pagada'),
                total_interes=Sum('interes_pagado'),
                total_capital=Sum('aporte_capital'),
            )
            total_pagado = totales['total_pagado'] or Decimal('0.00')
            total_mora = totales['total_mora'] or Decimal('0.00')
            total_interes = totales['total_interes'] or Decimal('0.00')
            total_capital = totales['total_capital'] or Decimal('0.00')

            sheet['A1'] = f"REPORTE DE PAGOS ACREEDORES - TODOS ({periodo})"
            sheet['A1'].font = bold_font

            encabezados = [
                "#",
                "FECHA",
                "CODIGO DEL ACREEDOR",
                "NOMBRE DEL ACREEDOR",
                "NO. REFERENCIA",
                "MONTO PAGADO",
                "MORA PAGADA",
                "INTERES PAGADO",
                "CAPITAL APORTADO",
                "SALDO CAPITAL PENDIENTE",
                "SALDO ACTUAL",
                "STATUS DEL ACREEDOR",
                "OFICINA"
            ]
            sheet.append(encabezados)
            for cell in sheet[2]:
                cell.font = header_font
                cell.fill = header_fill
                cell.alignment = Alignment(horizontal="center", vertical="center")

            for idx, reporte in enumerate(reportes, start=1):
                acreedor = reporte.pago.acreedor
                sheet.append([
                    idx,
                    str(reporte.fecha),
                    str(acreedor.codigo_acreedor),
                    str(acreedor.nombre_acreedor),
                    str(reporte.pago.numero_referencia or ''),
                    float(reporte.total or 0),
                    float(reporte.mora_pagada or 0),
                    float(reporte.interes_pagado or 0),
                    float(reporte.aporte_capital or 0),
                    float(acreedor.saldo_pendiente or 0),
                    float(acreedor.saldo_actual or 0),
                    self._obtener_status_acreedor(acreedor),
                    str(reporte.sucursal.nombre if reporte.sucursal else 'N/A')
                ])
                row_idx = sheet.max_row
                for col_idx in range(6, 12):
                    sheet.cell(row=row_idx, column=col_idx).number_format = currency_format

            # Fila de totales
            sheet.append([
                "", "", "", "", "TOTALES",
                float(total_pagado),
                float(total_mora),
                float(total_interes),
                float(total_capital),
                "", "", "",
            ])
            total_row = sheet.max_row
            sheet.cell(row=total_row, column=5).font = bold_font
            for col_idx in range(6, 10):
                cell = sheet.cell(row=total_row, column=col_idx)
                cell.font = bold_font
                cell.number_format = currency_format

        # Ajustar ancho de columnas automáticamente (omitiendo fila 1 de título largo)
        for col in sheet.columns:
            col_letter = col[0].column_letter
            max_len = max((len(str(cell.value or '')) for cell in col[1:]), default=10)
            sheet.column_dimensions[col_letter].width = min(max(max_len + 3, 12), 50)

        # Construir nombre dinámico del archivo
        nombre_partes = ["reporte_pagos_acreedores", filtro]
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
