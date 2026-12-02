# SERIALIZADOR
from rest_framework import serializers

# MODELS
from apps.InvestmentPlan.models import InvestmentPlan

class InvestmentPlanSerializer(serializers.ModelSerializer):
    class Meta:
        model = InvestmentPlan
        fields = [
            'type_of_product_or_service',
            'total_value_of_the_product_or_service',
            'investment_plan_description',
            'initial_amount',
            'monthly_amount',
            'transfers_or_transfer_of_funds',
            'type_of_transfers_or_transfer_of_funds',
            'customer_id',
            'asesor_responsable',
            'estado_aprobacion',
            'fecha_inicio',
            'plazo',
            'plazo_gracia',
            'forma_de_pago',
            'tasa_interes',
            'tipo_documento',
            'tipo_pagare',
            'fiador',
            'credito_anterior_vigente',
            'garantias',
            'sucursal',
            'notarios',
            'riesgo_comercial',
            'diganostico_oportunidad',
            'mitigadores',
            'evaluacion_mercado',
            'sub_destino',
            'clase_de_documento',
            'cargos_administrativos',
            'tipo_solicitud',
            'numero_de_cuenta',


        ]

    def to_internal_value(self, data):
        # Permitir recibir tipo_documento tanto como lista ['PAGARE', 'ACTA'] o string 'PAGARE, ACTA'
        if hasattr(data, 'copy'):
            data = data.copy()
        elif isinstance(data, dict):
            data = dict(data)

        if isinstance(data, dict) and isinstance(data.get('tipo_documento'), (list, tuple)):
            tipos_limpios = [str(t).strip().upper() for t in data['tipo_documento'] if str(t).strip()]
            data['tipo_documento'] = ', '.join(dict.fromkeys(tipos_limpios))

        return super().to_internal_value(data)

    def validate(self, attrs):
        instance = getattr(self, 'instance', None)

        tipo_documento = attrs.get(
            'tipo_documento',
            getattr(instance, 'tipo_documento', None) if instance else None,
        )
        clase_de_documento = attrs.get(
            'clase_de_documento',
            getattr(instance, 'clase_de_documento', None) if instance else None,
        )
        fiador_data = attrs.get(
            'fiador',
            getattr(instance, 'fiador', None) if instance else None,
        )
        garantias_data = attrs.get(
            'garantias',
            getattr(instance, 'garantias', None) if instance else None,
        )

        if isinstance(tipo_documento, (list, tuple)):
            tipos_doc = [str(t).strip().upper() for t in tipo_documento if str(t).strip()]
        else:
            tipos_doc = [str(t).strip().upper() for t in str(tipo_documento or '').split(',') if str(t).strip()]

        if 'tipo_documento' in attrs and tipos_doc:
            attrs['tipo_documento'] = ', '.join(dict.fromkeys(tipos_doc))

        clase_norm = str(clase_de_documento or '').strip().upper()

        if 'RECONOCIMIENTO DE DEUDA' in tipos_doc:
            if not clase_norm:
                raise serializers.ValidationError({
                    'clase_de_documento': 'Debe seleccionar la clase de documento para el Reconocimiento de Deuda.'
                })

            # Normalizar lista de fiadores
            if isinstance(fiador_data, dict):
                fiadores_lista = [fiador_data]
            elif isinstance(fiador_data, list):
                fiadores_lista = fiador_data
            else:
                fiadores_lista = []

            fiadores_validos = [
                f for f in fiadores_lista
                if (isinstance(f, dict) and f.get('id')) or isinstance(f, int)
            ]

            if clase_norm in ('FIDUCIARIO', 'FIDUCIARIA') and len(fiadores_validos) == 0:
                raise serializers.ValidationError({
                    'fiador': 'Para un Reconocimiento de Deuda de clase Fiduciario debe registrar al menos un fiador.'
                })

            if clase_norm in ('MOBILIARIO', 'MOBILIARIA'):
                todas_garantias = []
                if isinstance(garantias_data, list):
                    todas_garantias.extend(g for g in garantias_data if isinstance(g, dict))
                for f in fiadores_lista:
                    if isinstance(f, dict) and isinstance(f.get('garantias'), list):
                        todas_garantias.extend(g for g in f.get('garantias') if isinstance(g, dict))

                tiene_mobiliaria = any(
                    str(g.get('tipo') or g.get('tipo_garantia') or '').strip().upper() == 'MOBILIARIA'
                    for g in todas_garantias
                )
                if not tiene_mobiliaria:
                    raise serializers.ValidationError({
                        'garantias': 'Para un Reconocimiento de Deuda de clase Mobiliario debe registrar al menos una garantía de tipo MOBILIARIA (en el deudor o en algún fiador).'
                    })

        return attrs

    def to_representation(self, instance):
           
    
        return{
                "id":instance.id,
        }
    