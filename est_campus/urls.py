# -*- coding: utf-8 -*-
"""URLs del proyecto."""
from django.conf import settings
from django.contrib import admin
from django.urls import path

from estaciones import comparar, excel, views
from estaciones import predictor_vistas, views_ambient
from estaciones.api import ambient_gestion, ambient_vistas, endpoints

urlpatterns = [
    # Dashboard
    path('', views.dashboard, name='dashboard'),

    # Comparador de periodos
    path('comparar/', comparar.pagina, name='comparar'),
    path('api/v1/comparar/', comparar.api_comparar, name='api_comparar'),
    path('api/v1/comparar/excel/', excel.excel_comparar,
         name='excel_comparar'),
    path('api/v1/comparar/parecidos/', comparar.api_parecidos,
         name='api_parecidos'),

    # Panel Ambient (modulo aislado, estacion 99)
    path('ambient/', views_ambient.ambient, name='ambient'),

    # API de consulta (alimenta las graficas)
    path('api/v1/estaciones/ultima/', views.api_ultima, name='api_ultima'),
    path('api/v1/estaciones/serie/', views.api_serie, name='api_serie'),
    path('api/v1/estaciones/pronostico/', views.api_pronostico,
         name='api_pronostico'),
    path('api/v1/estaciones/historial/', views.api_historial,
         name='api_historial'),
    path('api/v1/estaciones/historial/excel/', excel.excel_historial,
         name='excel_historial'),
    path('api/v1/estaciones/contexto/', views.api_contexto,
         name='api_contexto'),

    path('api/v1/ambient/consolas/',
         ambient_vistas.ambient_consolas, name='ambient_consolas'),
    path('api/v1/ambient/ultima/',
         ambient_vistas.ambient_ultima, name='ambient_ultima'),
    path('api/v1/ambient/serie/',
         ambient_vistas.ambient_serie, name='ambient_serie'),
    path('api/v1/ambient/csv/',
         ambient_vistas.ambient_csv, name='ambient_csv'),
    path('api/v1/ambient/excel/', excel.excel_ambient,
         name='excel_ambient'),
    path('api/v1/ambient/pronostico/',
         ambient_vistas.ambient_pronostico, name='ambient_pronostico'),
    path('api/v1/ambient/prediccion/',
         ambient_vistas.ambient_prediccion, name='ambient_prediccion'),
]

# El chat del Predictor: en este PC, o por el enlace si se compartio con chat.
if not settings.SOLO_LECTURA or settings.CHAT_ABIERTO:
    urlpatterns += [
        path('api/v1/predictor/ia/', predictor_vistas.api_ia,
             name='predictor_ia'),
        path('api/v1/predictor/ia/historial/', predictor_vistas.api_historial_ia,
             name='predictor_ia_historial'),
        path('api/v1/predictor/ia/borrar/', predictor_vistas.api_borrar_ia,
             name='predictor_ia_borrar'),
    ]

# Predictor: los numeros no usan claves ni escriben. Va despues del chat, que
# comparte el principio de la ruta.
urlpatterns += [
    path('predictor/', predictor_vistas.pagina, name='predictor'),
    path('api/v1/predictor/<slug:tipo>/', predictor_vistas.api_predictor,
         name='api_predictor'),
]

# Lo que escribe datos solo existe en el servidor local, no en internet.
if not settings.SOLO_LECTURA:
    urlpatterns += [
        path('admin/', admin.site.urls),

        # Endpoint de recepcion: aqui POSTean las estaciones
        path('api/v1/estaciones/datos/', endpoints.recibir_datos,
             name='api_recibir_datos'),

        # Receptor Ambient Weather (protocolo Wunderground, estacion 99)
        path('weatherstation/updateweatherstation.php',
             ambient_vistas.ambient_recibir, name='ambient_recibir'),

        # Agregar, editar, eliminar y probar consolas (solo desde este PC)
        path('api/v1/ambient/consolas/crear/', ambient_gestion.crear,
             name='consola_crear'),
        path('api/v1/ambient/consolas/editar/', ambient_gestion.editar,
             name='consola_editar'),
        path('api/v1/ambient/consolas/eliminar/', ambient_gestion.eliminar,
             name='consola_eliminar'),
        path('api/v1/ambient/consolas/probar/', ambient_gestion.probar,
             name='consola_probar'),
    ]
