# PATH
from django.urls import path, include

# API
from rest_framework import routers

# VIEWS
from . import views

router = routers.DefaultRouter()
router.register(r'plan_inversion', views.InvestmentPlanViewSet, 'plan_inversion')

urlpatterns = [
    path('api/', include(router.urls)),
    path('api/cliente-info-laboral/', views.CustomerWorkingInfoAPIView.as_view(), name='api_cliente_info_laboral_query'),
    path('api/cliente-info-laboral/<int:customer_id>/', views.CustomerWorkingInfoAPIView.as_view(), name='api_cliente_info_laboral'),
]