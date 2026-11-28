
from django.contrib import admin
from django.urls import path, include

# Vistas
from . import views
from apps.actividades.views  import subida_documento

from django.contrib.auth import views as auth_views
from . import generate_pdf



# CONFIGURANCION PARA MANEJAR LOS STATICS Y MEDIA
from django.conf.urls.static import static
from django.conf import settings
from django.contrib.auth.decorators import login_required



from django.conf.urls import handler404, handler500, handler400, handler403
from .http import request_400

from django.core.mail import send_mail
from django.conf import settings

from django.urls import re_path
from django.views.static import serve
from django.conf import settings

# RUTAS
from .rutas import urlpatterns_apps, urlpatterns_api, urlpatterns_reports, urlpatterns_http


urlpatterns = [    
    path('',login_required(views.index),name='index'),
    path('accounts/login/',views.login_view, name='login'),
    path('verification/', views.verification, name='verification'),
    path('logout/',views.logout_view, name='logout'),
    path('admin/', admin.site.urls),
    path('search/', login_required(views.Search.as_view()), name='busqueda_general'),
    path('qr/<str:data>/', views.generate_qr, name='generate_qr'),
    path('pdf/<int:id>', generate_pdf.generar_pdf, name='pdf'),
    path('pdf/dashboad/', generate_pdf.generar_pdf_dash, name='pdf_dash'),

    # DOCUMENTOS WORD (.DOCX)
    path('documentos/', views.panel_descarga_pagare, name='panel_descarga_documentos'),
    path('documentos/pagare/', views.panel_descarga_pagare, name='panel_descarga_pagare'),
    path('documentos/pagare/ejemplo/', views.descargar_pagare_ejemplo, name='descargar_pagare_ejemplo'),
    path('documentos/pagare/<int:credit_id>/', views.descargar_pagare_credito, name='descargar_pagare_credito'),
    path('documentos/contrato/ejemplo/', views.descargar_contrato_ejemplo, name='descargar_contrato_ejemplo'),
    path('documentos/contrato/directo/ejemplo/', views.descargar_contrato_directo_ejemplo, name='descargar_contrato_directo_ejemplo'),
    path('documentos/contrato/directo/<int:credit_id>/', views.descargar_contrato_directo_credito, name='descargar_contrato_directo_credito'),
    path('documentos/contrato/fiador/ejemplo/', views.descargar_contrato_fiador_ejemplo, name='descargar_contrato_fiador_ejemplo'),
    path('documentos/contrato/fiador/<int:credit_id>/', views.descargar_contrato_fiador_credito, name='descargar_contrato_fiador_credito'),
    path('documentos/resolucion/ejemplo/', views.descargar_resolucion_ejemplo, name='descargar_resolucion_ejemplo'),
    path('documentos/resolucion/<int:credit_id>/', views.descargar_resolucion_credito, name='descargar_resolucion_credito'),
    path('documentos/acta/ejemplo/', views.descargar_acta_ejemplo, name='descargar_acta_ejemplo'),
    path('documentos/acta/<int:credit_id>/', views.descargar_acta_credito, name='descargar_acta_credito'),
    path('documentos/pagare-acreedor/ejemplo/', views.descargar_pagare_acreedor_ejemplo, name='descargar_pagare_acreedor_ejemplo'),
    path('documentos/pagare-acreedor/excel/', views.descargar_pagares_acreedores_excel, name='descargar_pagares_acreedores_excel'),
    path('documentos/pagare-acreedor/<int:creditor_id>/', views.descargar_pagare_acreedor, name='descargar_pagare_acreedor'),
    path('boleta_procesada/', views.agradecimeinto, name='boleta_procesada'),
    path('cliente/<str:uuid>/', subida_documento, name='subida_documento_cliente'),
    path('customer/checklist/<str:customer_code>/', views.check_list_customer, name='check_list_customer'),
    path('cambio_oficina/', views.cambio_oficina, name='cambio_oficina'),

    re_path(r'^media/(?P<path>.*)$', serve,{'document_root': settings.MEDIA_ROOT}),
    re_path(r'^static/(?P<path>.*)$', serve,{'document_root': settings.STATIC_ROOT}),
]+ static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)

if settings.DEBUG:    
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

urlpatterns += urlpatterns_apps + urlpatterns_api + urlpatterns_reports + urlpatterns_http

#template_name='user/autentication/password-reset.html'
#email_template_name='user/autentication/password-message.html'

handler404 = request_400.error404
