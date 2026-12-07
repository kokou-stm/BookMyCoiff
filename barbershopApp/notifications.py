import logging
from datetime import timedelta
from urllib.parse import urlencode

from django.conf import settings
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone

from .models import Booking

logger = logging.getLogger(__name__)

CLIENT_SUBJECTS = {
    "created": "Réservation confirmée : {salon}, {when}",
    "moved": "Rendez-vous déplacé : {salon}, {when}",
    "cancelled_client": "Réservation annulée : {salon}, {when}",
    "cancelled_salon": "Votre rendez-vous est annulé par {salon}",
    "reminder": "Rappel : rendez-vous demain à {time} chez {salon}",
}
OWNER_SUBJECTS = {
    "created": "Nouvelle réservation : {client}, {when}",
    "moved": "Rendez-vous déplacé : {client}, {when}",
    "cancelled_client": "Annulation : {client}, {when}",
    "late": "Retard : {client} à {time} (~{late} min)",
}


def _url(path):
    return f"{settings.SITE_URL}{path}"


def client_email(booking):
    if booking.client_email:
        return booking.client_email
    return booking.customer.email if booking.customer_id and booking.customer.email else ""


def _context(booking, **extra):
    return {
        "b": booking,
        "salon": booking.salon,
        "pro": booking.professional.display_name if booking.professional else "le salon",
        "currency": getattr(settings, "BOOKMYCOIFF_CURRENCY", ""),
        "booking_url": _url(f"{reverse('booking_lookup')}?{urlencode({'code': booking.code})}"),
        "manage_url": _url(f"{reverse('manage_bookings', args=[booking.salon.slug])}?date={booking.date.isoformat()}"),
        "rebook_url": _url(reverse("booking", args=[booking.salon.slug])),
        **extra,
    }


def _subject(template, booking):
    return template.format(
        salon=booking.salon.name, client=booking.client_name, time=f"{booking.start_time:%H:%M}",
        when=f"{booking.date:%d/%m} à {booking.start_time:%H:%M}", late=booking.late_minutes,
    )


def _send(subject, template, context, to):
    if not (settings.EMAIL_ENABLED and to):
        return False
    body = render_to_string(f"barbershopApp/emails/{template}.txt", context)
    try:
        return bool(send_mail(subject, body, None, [to]))
    except Exception:
        logger.exception("Envoi d'e-mail impossible : %s", subject)
        return False


def notify_client(event, booking, **extra):
    return _send(_subject(CLIENT_SUBJECTS[event], booking), f"client_{event}",
                 _context(booking, **extra), client_email(booking))


def notify_owner(event, booking, **extra):
    owner = booking.salon.owner
    return _send(_subject(OWNER_SUBJECTS[event], booking), f"owner_{event}",
                 _context(booking, **extra), owner.email if owner else "")


def booking_created(booking):
    notify_client("created", booking)
    notify_owner("created", booking)


def booking_moved(booking, old_date, old_time):
    notify_client("moved", booking, old_date=old_date, old_time=old_time)
    notify_owner("moved", booking, old_date=old_date, old_time=old_time)


def booking_cancelled_by_client(booking):
    notify_client("cancelled_client", booking)
    notify_owner("cancelled_client", booking)


def booking_cancelled_by_salon(booking):
    return notify_client("cancelled_salon", booking)


def booking_late(booking):
    notify_owner("late", booking)


def send_reminders(now=None):
    now = timezone.localtime(now) if now else timezone.localtime()
    tomorrow = now.date() + timedelta(days=1)
    due = Booking.objects.filter(
        date=tomorrow, status=Booking.Status.CONFIRMED, reminder_sent_at__isnull=True,
    ).select_related("salon", "professional", "customer")
    sent = 0
    for booking in due:
        if not client_email(booking):
            continue
        if notify_client("reminder", booking):
            Booking.objects.filter(pk=booking.pk).update(reminder_sent_at=timezone.now())
            sent += 1
    return sent
