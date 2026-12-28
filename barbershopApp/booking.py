import re
from datetime import datetime, time, timedelta

from django.db import transaction
from django.utils import timezone

from .models import Booking, Salon, _subtract

SLOT_STEP_MINUTES = 15
MIN_NOTICE_MINUTES = 30
DAYS_AHEAD = 14
MAX_ACTIVE_BOOKINGS_PER_PHONE = 3


class BookingError(Exception):
    pass


def _minutes(t: time) -> int:
    return t.hour * 60 + t.minute


def _time(minutes: int) -> time:
    return time(minutes // 60, minutes % 60)


def phone_key(phone: str) -> str:
    return re.sub(r"\D", "", phone or "")[-8:]


def normalize_code(code: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", code or "").upper()


def local_now():
    return timezone.localtime()


def starts_at(booking: Booking):
    return timezone.make_aware(datetime.combine(booking.date, booking.start_time))


def booking_days(now=None):
    today = (now or local_now()).date()
    return [today + timedelta(days=i) for i in range(DAYS_AHEAD + 1)]


def bookable_professionals(salon, service):
    pros = salon.professionals.filter(is_active=True, is_accepting_bookings=True).prefetch_related("services")
    return [p for p in pros if not p.services.all() or any(s.pk == service.pk for s in p.services.all())]


def _confirmed(qs):
    return qs.filter(status=Booking.Status.CONFIRMED)


def available_times(salon, service, day, professional=None, now=None, ignore=None):
    now = now or local_now()
    today = now.date()
    if not (salon.is_published and salon.is_accepting_bookings and service.is_active):
        return {}
    if day < today or day > today + timedelta(days=DAYS_AHEAD):
        return {}

    bookable = bookable_professionals(salon, service)
    pros = bookable if professional is None else [p for p in bookable if p.pk == professional.pk]
    if not pros:
        return {}
    day_qs = _confirmed(salon.bookings.filter(date=day))
    if ignore is not None:
        day_qs = day_qs.exclude(pk=ignore.pk)
    day_bookings = list(day_qs.values_list("professional_id", "start_time", "end_time"))
    salon_busy = [(_minutes(s), _minutes(e)) for _, s, e in day_bookings]
    need = service.blocked_minutes
    earliest = now.hour * 60 + now.minute + MIN_NOTICE_MINUTES if day == today else 0

    times: dict[int, list] = {}
    for pro in pros:
        ranges = pro.availability_for(day)
        for pro_id, s, e in day_bookings:
            if pro_id == pro.pk:
                ranges = _subtract(ranges, (s, e))
        for start, end in ranges:
            m = -(-max(_minutes(start), earliest) // SLOT_STEP_MINUTES) * SLOT_STEP_MINUTES
            while m + need <= _minutes(end):
                busy_stations = sum(1 for bs, be in salon_busy if bs < m + need and be > m)
                if busy_stations < salon.workstation_count:
                    times.setdefault(m, []).append(pro)
                m += SLOT_STEP_MINUTES
    return dict(sorted(times.items()))


def days_with_slots(salon, service, professional=None, now=None, ignore=None):
    now = now or local_now()
    return [(day, len(available_times(salon, service, day, professional, now, ignore))) for day in booking_days(now)]


def create_booking(*, salon, service, professional, day, start, client_name, client_phone,
                   client_email="", note="", customer=None, now=None) -> Booking:
    if service.salon_id != salon.pk or (professional and professional.salon_id != salon.pk):
        raise BookingError("Cette prestation ou ce coiffeur n'appartient pas au salon.")

    with transaction.atomic():
        salon = Salon.objects.select_for_update().get(pk=salon.pk)

        key = phone_key(client_phone)
        upcoming = _confirmed(salon.bookings.filter(date__gte=(now or local_now()).date()))
        if sum(1 for p in upcoming.values_list("client_phone", flat=True) if phone_key(p) == key) >= MAX_ACTIVE_BOOKINGS_PER_PHONE:
            raise BookingError(
                f"Vous avez déjà {MAX_ACTIVE_BOOKINGS_PER_PHONE} réservations à venir dans ce salon. "
                "Annulez-en une ou contactez le salon."
            )

        free = available_times(salon, service, day, professional, now).get(_minutes(start))
        if not free:
            raise BookingError("Ce créneau n'est plus disponible. Choisissez une autre heure.")

        if professional is None:
            load = {p.pk: 0 for p in free}
            for pro_id in _confirmed(salon.bookings.filter(date=day)).values_list("professional_id", flat=True):
                if pro_id in load:
                    load[pro_id] += 1
            professional = min(free, key=lambda p: (load[p.pk], p.display_name))

        return Booking.objects.create(
            salon=salon, professional=professional, service=service,
            service_name=service.name, price=service.price, duration_minutes=service.duration_minutes,
            date=day, start_time=start, end_time=_time(_minutes(start) + service.blocked_minutes),
            client_name=client_name.strip(), client_phone=client_phone.strip(),
            client_email=client_email.strip(), note=note.strip(), customer=customer,
        )


def find_booking(code, phone):
    booking = Booking.objects.select_related("salon", "professional").filter(code=normalize_code(code)).first()
    if booking and phone_key(phone) and phone_key(booking.client_phone) == phone_key(phone):
        return booking
    return None


def can_cancel(booking, now=None) -> bool:
    return booking.status == Booking.Status.CONFIRMED and starts_at(booking) > (now or local_now())


def move_target(booking):
    service, salon = booking.service, booking.salon
    if service is None or not service.is_active or not (salon.is_published and salon.is_accepting_bookings):
        raise BookingError("Cette réservation ne peut pas être déplacée en ligne. Appelez le salon.")
    pros = bookable_professionals(salon, service)
    return service, next((p for p in pros if p.pk == booking.professional_id), None)


def move_booking(booking, *, professional, day, start, now=None) -> Booking:
    if not can_cancel(booking, now):
        raise BookingError("Cette réservation ne peut plus être modifiée.")
    service, _ = move_target(booking)
    with transaction.atomic():
        salon = Salon.objects.select_for_update().get(pk=booking.salon_id)
        booking = Booking.objects.select_for_update().get(pk=booking.pk)
        if booking.status != Booking.Status.CONFIRMED:
            raise BookingError("Cette réservation ne peut plus être modifiée.")
        free = available_times(salon, service, day, professional, now, ignore=booking).get(_minutes(start))
        if not free:
            raise BookingError("Ce créneau n'est plus disponible. Choisissez une autre heure.")
        if professional is None:
            current = next((p for p in free if p.pk == booking.professional_id), None)
            professional = current or min(free, key=lambda p: p.display_name)
        booking.professional = professional
        booking.date = day
        booking.start_time = start
        booking.end_time = _time(_minutes(start) + service.blocked_minutes)
        booking.reminder_sent_at = None
        booking.save(update_fields=["professional", "date", "start_time", "end_time", "reminder_sent_at",
                                    "updated_at"])
        return booking

LATE_CHOICES = (5, 10, 15, 20)
LATE_OPENS_BEFORE = timedelta(hours=3)
LATE_CLOSES_AFTER = timedelta(minutes=30)


def can_report_late(booking, now=None) -> bool:
    if booking.status != Booking.Status.CONFIRMED:
        return False
    start = starts_at(booking)
    return start - LATE_OPENS_BEFORE <= (now or local_now()) <= start + LATE_CLOSES_AFTER


def report_late(booking, minutes, now=None) -> None:
    if minutes not in LATE_CHOICES:
        raise BookingError("Choisissez une durée de retard.")
    if not can_report_late(booking, now):
        raise BookingError("Le retard se signale le jour même, à partir de 3 h avant le rendez-vous.")
    booking.late_minutes = minutes
    booking.late_reported_at = timezone.now()
    booking.save(update_fields=["late_minutes", "late_reported_at", "updated_at"])


def cancel_booking(booking, now=None) -> None:
    if not can_cancel(booking, now):
        raise BookingError("Cette réservation ne peut plus être annulée.")
    booking.status = Booking.Status.CANCELLED_BY_CLIENT
    booking.cancelled_at = timezone.now()
    booking.save(update_fields=["status", "cancelled_at", "updated_at"])
