from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path, reverse_lazy

from barbershopApp import manage_views as manage
from barbershopApp.forms import LoginForm
from barbershopApp.views import (
    PasswordChangeView,
    PasswordResetView,
    account_home,
    booking_cancel,
    booking_late,
    booking_move,
    booking_review,
    booking_detail,
    booking_lookup,
    booking_page,
    cron_reminders,
    chat_detail,
    chat_inbox,
    chat_start,
    customer_signup,
    home,
    my_bookings,
    my_salons,
    salon_register,
)

urlpatterns = [
    path('', home, name='home'),
    path('inscrire-mon-salon/', salon_register, name='salon_register'),
    path('mes-salons/', my_salons, name='my_salons'),
    path('mon-compte/', account_home, name='account_home'),
    path('creer-un-compte/', customer_signup, name='customer_signup'),
    path('mes-reservations/', my_bookings, name='my_bookings'),
    path('messagerie/', chat_inbox, name='chat_inbox'),
    path('messagerie/<int:pk>/', chat_detail, name='chat_detail'),
    path('salons/<slug:slug>/messagerie/', chat_start, name='chat_start'),
    path('mes-salons/<slug:slug>/', manage.bookings, name='manage_bookings'),
    path('mes-salons/<slug:slug>/rdv/<str:code>/<str:action>/', manage.booking_action, name='manage_booking_action'),
    path('mes-salons/<slug:slug>/prestations/', manage.services, name='manage_services'),
    path('mes-salons/<slug:slug>/prestations/nouvelle/', manage.service_edit, name='manage_service_new'),
    path('mes-salons/<slug:slug>/prestations/<int:pk>/', manage.service_edit, name='manage_service_edit'),
    path('mes-salons/<slug:slug>/prestations/<int:pk>/supprimer/', manage.service_delete, name='manage_service_delete'),
    path('mes-salons/<slug:slug>/equipe/', manage.team, name='manage_team'),
    path('mes-salons/<slug:slug>/equipe/nouveau/', manage.pro_edit, name='manage_pro_new'),
    path('mes-salons/<slug:slug>/equipe/<int:pk>/', manage.pro_edit, name='manage_pro_edit'),
    path('mes-salons/<slug:slug>/equipe/<int:pk>/supprimer/', manage.pro_delete, name='manage_pro_delete'),
    path('mes-salons/<slug:slug>/horaires/', manage.hours, name='manage_hours'),
    path('mes-salons/<slug:slug>/absences/', manage.absence_add, name='manage_absence_add'),
    path('mes-salons/<slug:slug>/absences/<int:pk>/supprimer/', manage.absence_delete, name='manage_absence_delete'),
    path('mes-salons/<slug:slug>/fiche/', manage.info, name='manage_info'),
    path('salons/<slug:slug>/reserver/', booking_page, name='booking'),
    path('reservation/', booking_lookup, name='booking_lookup'),
    path('reservation/<str:code>/', booking_detail, name='booking_detail'),
    path('reservation/<str:code>/avis/', booking_review, name='booking_review'),
    path('reservation/<str:code>/annuler/', booking_cancel, name='booking_cancel'),
    path('reservation/<str:code>/deplacer/', booking_move, name='booking_move'),
    path('reservation/<str:code>/retard/', booking_late, name='booking_late'),
    path('connexion/', auth_views.LoginView.as_view(
        template_name='barbershopApp/login.html', authentication_form=LoginForm, redirect_authenticated_user=True,
        extra_context={'password_reset_enabled': settings.EMAIL_ENABLED},
    ), name='login'),
    path('deconnexion/', auth_views.LogoutView.as_view(), name='logout'),
    path('mot-de-passe/', PasswordChangeView.as_view(), name='password_change'),
    path('mot-de-passe-oublie/', PasswordResetView.as_view(), name='password_reset'),
    path('mot-de-passe-oublie/envoye/', auth_views.PasswordResetDoneView.as_view(
        template_name='barbershopApp/password_reset_done.html',
    ), name='password_reset_done'),
    path('mot-de-passe-oublie/<uidb64>/<token>/', auth_views.PasswordResetConfirmView.as_view(
        template_name='barbershopApp/password_reset_confirm.html', post_reset_login=True,
        post_reset_login_backend='django.contrib.auth.backends.ModelBackend', success_url=reverse_lazy('account_home'),
    ), name='password_reset_confirm'),
    path('taches/rappels/', cron_reminders, name='cron_reminders'),
    path('admin/', admin.site.urls),
    path('api/', include('barbershopApp.urls')),
    path('api-auth/', include('rest_framework.urls')),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
