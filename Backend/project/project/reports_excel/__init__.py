from .bancos import report_banco

from .pagos_creditos import (
    report_pagos,
    report_pagos_generales,
    ReportePagosCreditos,
)

from .pagos_seguros import report_pagos_seguros, report_pagos_generales_seguros

from .pagos_acreedores import (
    report_pagos_acreedores,
    report_pagos_generales_acreedores,
    ReportePagosAcreedores,
)

from .creditos import report_creditos, ReporteCreditos

from .boletas import report_base_boletas, ReporteBaseBoletasExcelView

from .clientes import report_clientes, ReporteClientesExcelView

from .desembolso import report_desmbolso, ReporteDesembolsos, report_desmbolso_acreedor

from .asesores import ReporteAsesoresExcelView

from .ingresos import ReporteIngresosExcelView

from .egresos import ReporteEgresosExcelView

from .cierre_diario.generando_reporte import CierreDiario

from .cobranza import ReporteCobranza

from .descuento import ReporteDescuentosExcelView

from .acreedores_r import ReporteAcreedores