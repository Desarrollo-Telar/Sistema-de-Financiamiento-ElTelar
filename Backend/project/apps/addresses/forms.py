import re
from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator

# Models
from .models import Address


def extraer_coordenadas_maps(url: str):
    """
    Intenta extraer (latitud, longitud) desde una URL de Google Maps.
    Soporta formatos comunes:
      - .../@15.4694,-90.3711,17z
      - ...!3d15.4694!4d-90.3711
      - ...?q=15.4694,-90.3711 / query= / ll= / destination=
    """
    if not url:
        return None, None

    patrones = [
        r"@(-?\d+(?:\.\d+)?),\s*(-?\d+(?:\.\d+)?)",
        r"!3d(-?\d+(?:\.\d+)?)!4d(-?\d+(?:\.\d+)?)",
        r"[?&](?:q|query|ll|destination)=(-?\d+(?:\.\d+)?)(?:,|%2C)\s*(-?\d+(?:\.\d+)?)",
    ]
    for patron in patrones:
        match = re.search(patron, url)
        if match:
            return match.group(1), match.group(2)
    return None, None


class AddressForms(forms.ModelForm):
    class Meta:
        model = Address
        fields = [
            'street',
            'number',
            'city',
            'state',
            'country',
            'direccion_url',
            'latitud',
            'longitud',
            'type_address',
        ]

        labels = {
            'street': 'Dirección particular o sede social completa (*)',
            'number': 'Zona (*)',
            'city': 'Departamento (*)',
            'state': 'Municipio (*)',
            'country': 'País (*)',
            'direccion_url': 'URL de Google Maps (*)',
            'type_address': 'Tipo de dirección (*)',
            'latitud': 'Latitud',
            'longitud': 'Longitud',
        }

        widgets = {
            'street': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Ej. 8a Avenida 1-12, Colonia Minerva',
            }),
            'number': forms.TextInput(attrs={
                'class': 'form-control',
                'type': 'number',
                'min': '0',
                'placeholder': 'Ej. 1',
            }),
            'city': forms.Select(attrs={'class': 'form-control city1'}),
            'state': forms.Select(attrs={'class': 'form-control state1'}),
            'country': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'GUATEMALA',
            }),
            'direccion_url': forms.TextInput(attrs={
                'class': 'form-control',
                'type': 'url',
                'placeholder': 'https://maps.app.goo.gl/... o https://www.google.com/maps/...',
            }),
            'type_address': forms.Select(attrs={'class': 'form-control'}),
            'latitud': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Ej. 15.469400 (se completa automáticamente si está en el enlace)',
            }),
            'longitud': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Ej. -90.371100 (se completa automáticamente si está en el enlace)',
            }),
        }

    def __init__(self, *args, **kwargs):
        super(AddressForms, self).__init__(*args, **kwargs)
        self.fields['latitud'].required = False
        self.fields['longitud'].required = False
        self.fields['direccion_url'].required = False

    def clean_direccion_url(self):
        url = (self.cleaned_data.get('direccion_url') or '').strip()
        if not url:
            return ''

        if not re.match(r'^https?://', url, flags=re.IGNORECASE):
            url = f'https://{url}'

        validador = URLValidator(schemes=['http', 'https'])
        try:
            validador(url)
        except ValidationError:
            raise forms.ValidationError(
                'Ingrese una URL válida de Google Maps (ej. https://maps.app.goo.gl/... o https://www.google.com/maps/...).'
            )

        return url

    def clean(self):
        cleaned_data = super().clean()
        direccion_url = (cleaned_data.get('direccion_url') or '').strip()
        latitud = (cleaned_data.get('latitud') or '').strip()
        longitud = (cleaned_data.get('longitud') or '').strip()

        if direccion_url and (not latitud or not longitud):
            lat_extraida, lng_extraida = extraer_coordenadas_maps(direccion_url)
            if lat_extraida and not latitud:
                latitud = lat_extraida
            if lng_extraida and not longitud:
                longitud = lng_extraida

        if not direccion_url and (not latitud or not longitud):
            self.add_error(
                'direccion_url',
                'Debe ingresar la URL de Google Maps (o en su defecto la latitud y longitud).',
            )

        cleaned_data['latitud'] = latitud
        cleaned_data['longitud'] = longitud
        cleaned_data['direccion_url'] = direccion_url
        return cleaned_data
