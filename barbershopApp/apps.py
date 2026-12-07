from django.apps import AppConfig


class BarbershopappConfig(AppConfig):
    name = 'barbershopApp'

    def ready(self):
        from django.contrib.auth.signals import user_logged_in

        from .views import attach_session_bookings

        def on_login(sender, request, user, **kwargs):
            if request is not None and hasattr(request, "session"):
                attach_session_bookings(request, user)

        user_logged_in.connect(on_login, dispatch_uid="attach_session_bookings")
