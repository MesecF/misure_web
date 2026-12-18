from django.urls import path

from . import views

app_name = 'mes'

urlpatterns = [
    path('api/launch', views.launch_api, name='launch_api'),
    path('launch/<str:token>/', views.launch, name='launch'),
]
