import re
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import URLValidator

# Serializador
from rest_framework import serializers

# Models
from apps.addresses.models import Address, Municiopio, Departamento
from apps.addresses.forms import extraer_coordenadas_maps


class AddressSerializaer(serializers.ModelSerializer):
    latitud = serializers.CharField(required=False, allow_blank=True, default='')
    longitud = serializers.CharField(required=False, allow_blank=True, default='')
    direccion_url = serializers.CharField(required=False, allow_blank=True, allow_null=True, default='')

    class Meta:
        model = Address
        fields = '__all__'

    def validate_direccion_url(self, value):
        url = (value or '').strip()
        if not url:
            return ''

        if not re.match(r'^https?://', url, flags=re.IGNORECASE):
            url = f'https://{url}'

        validador = URLValidator(schemes=['http', 'https'])
        try:
            validador(url)
        except DjangoValidationError:
            raise serializers.ValidationError(
                'Ingrese una URL válida de Google Maps (ej. https://maps.app.goo.gl/... o https://www.google.com/maps/...).'
            )

        return url

    def validate(self, attrs):
        instance = getattr(self, 'instance', None)

        direccion_url = attrs.get(
            'direccion_url',
            getattr(instance, 'direccion_url', '') if instance else '',
        )
        latitud = attrs.get(
            'latitud',
            getattr(instance, 'latitud', '') if instance else '',
        )
        longitud = attrs.get(
            'longitud',
            getattr(instance, 'longitud', '') if instance else '',
        )

        direccion_url = (direccion_url or '').strip()
        latitud = (latitud or '').strip()
        longitud = (longitud or '').strip()

        if direccion_url and (not latitud or not longitud):
            lat_extraida, lng_extraida = extraer_coordenadas_maps(direccion_url)
            if lat_extraida and not latitud:
                latitud = lat_extraida
            if lng_extraida and not longitud:
                longitud = lng_extraida

        if not direccion_url and (not latitud or not longitud):
            raise serializers.ValidationError({
                'direccion_url': 'Debe ingresar la URL de Google Maps (o en su defecto la latitud y longitud).'
            })

        attrs['direccion_url'] = direccion_url
        attrs['latitud'] = latitud
        attrs['longitud'] = longitud
        return attrs

    def to_representation(self, instance):
        from apps.customers.api.serializers import SubsidiarySerializer, CustomerSerializer
        sucursal = SubsidiarySerializer(instance.subsidiary).data if instance.subsidiary else None
        cliente = CustomerSerializer(instance.customer_id).data if instance.customer_id else None

        return {
            'id':instance.id,
            'street': instance.street,
            'number':instance.number,
            'city':instance.city,
            'state':instance.state,
            'country':instance.country,
            'type_address':instance.type_address,
            'latitud':instance.latitud,
            'longitud':instance.longitud,
            'direccion_url':instance.direccion_url,
            'customer_id':cliente,
            'subsidiary': sucursal,
            'codigo_postal':instance.codigo_postal
        }

class MunicipioSerializaer(serializers.ModelSerializer):
    class Meta:
        model = Municiopio
        fields = ['id','nombre','depart']

    def to_representation(self, instance):
        departamento = DepartamentoSerializaer(instance.depart).data if instance.depart else None
        
        return {
            'id':instance.id,
            'nombre': instance.nombre,
            'depart': departamento
            
        }

class DepartamentoSerializaer(serializers.ModelSerializer):
    class Meta:
        model = Departamento
        fields = ['id', 'nombre']

    def to_representation(self, instance):
        return {
            'id':instance.id,
            'nombre': instance.nombre,
            'codigo_postal':instance.codigo_postal
            
        }