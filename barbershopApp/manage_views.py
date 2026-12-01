"""Espace gérant : un salon, cinq onglets (rendez-vous, prestations, équipe, horaires, fiche)."""

from datetime import date, timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .booking import local_now, starts_at
from .manage_forms import AbsenceForm, ProfessionalForm, SalonHoursForm, SalonInfoForm, ServiceForm
from .models import AvailabilityOverride, Booking, OpeningHours, Salon

DAY_STRIP = 7  # jours affichés dans la barre des rendez-vous


def owned_salon(request, slug):
    """Le salon du gérant connecté (ou n'importe lequel pour un administrateur)."""
    salons = Salon.objects.all() if request.user.is_superuser else request.user.owned_salons.all()
    return get_object_or_404(salons, slug=slug)


def readiness(salon):
    """Ce qui manque pour que les clients puissent réserver en ligne."""
    missing = []
    if not salon.services.filter(is_active=True).exists():
        missing.append(("services", "Ajoutez au moins une prestation (prix et durée)."))
    if not salon.professionals.filter(is_active=True, is_accepting_bookings=True).exists():
        missing.append(("team", "Ajoutez au moins un coiffeur réservable."))
    if not salon.opening_hours.exists():
        missing.append(("hours", "Indiquez vos horaires d'ouverture."))
    if not salon.is_accepting_bookings:
        missing.append(("info", "Les réservations en ligne sont suspendues (onglet Fiche du salon)."))
    return missing


def render_tab(request, salon, tab, template, context=None):
    return render(request, f"barbershopApp/manage/{template}", {
        "salon": salon, "tab": tab, "missing": readiness(salon),
        "currency": getattr(settings, "BOOKMYCOIFF_CURRENCY", ""), **(context or {}),
    })


# --- Rendez-vous ---------------------------------------------------------------

@login_required
def bookings(request, slug):
    salon = owned_salon(request, slug)
    today = local_now().date()
    try:
        day = date.fromisoformat(request.GET.get("date", ""))
    except ValueError:
        day = today

    day_list = list(salon.bookings.filter(date=day).select_related("professional").order_by("start_time", "pk"))
    now = local_now()
    for b in day_list:
        b.started = starts_at(b) <= now

    strip_days = [today + timedelta(days=i) for i in range(DAY_STRIP)]
    counts = dict(
        salon.bookings.filter(date__in=strip_days, status=Booking.Status.CONFIRMED)
        .values_list("date").annotate(n=Count("pk"))
    )
    active = [b for b in day_list if not b.is_cancelled]
    return render_tab(request, salon, "bookings", "bookings.html", {
        "day": day, "today": today, "bookings": day_list,
        "prev_day": day - timedelta(days=1), "next_day": day + timedelta(days=1),
        "strip": [(d, counts.get(d, 0)) for d in strip_days],
        "day_total": sum(b.price for b in active), "day_count": len(active),
    })


BOOKING_ACTIONS = {
    # action: (statuts de départ autorisés, nouveau statut, faut-il que le rendez-vous ait commencé ?)
    "cancel": ({Booking.Status.CONFIRMED}, Booking.Status.CANCELLED_BY_SALON, False),
    "completed": ({Booking.Status.CONFIRMED, Booking.Status.NO_SHOW}, Booking.Status.COMPLETED, True),
    "no_show": ({Booking.Status.CONFIRMED, Booking.Status.COMPLETED}, Booking.Status.NO_SHOW, True),
    "reset": ({Booking.Status.COMPLETED, Booking.Status.NO_SHOW}, Booking.Status.CONFIRMED, True),
}


@login_required
@require_POST
def booking_action(request, slug, code, action):
    salon = owned_salon(request, slug)
    booking = get_object_or_404(salon.bookings, code=code)
    if action not in BOOKING_ACTIONS:
        raise Http404
    allowed, new_status, must_have_started = BOOKING_ACTIONS[action]
    started = starts_at(booking) <= local_now()
    if booking.status not in allowed or (must_have_started and not started) or (action == "cancel" and started):
        messages.error(request, "Action impossible pour ce rendez-vous.")
    else:
        booking.status = new_status
        booking.cancelled_at = timezone.now() if action == "cancel" else None
        booking.save(update_fields=["status", "cancelled_at", "updated_at"])
        messages.success(request, {
            "cancel": f"Rendez-vous de {booking.client_name} annulé. Pensez à le prévenir ({booking.client_phone}).",
            "completed": f"{booking.client_name} : venu.",
            "no_show": f"{booking.client_name} : absent.",
            "reset": f"{booking.client_name} : statut remis à « confirmé ».",
        }[action])
    return redirect(f"{reverse('manage_bookings', args=[salon.slug])}?date={booking.date.isoformat()}")


# --- Prestations ----------------------------------------------------------------

@login_required
def services(request, slug):
    salon = owned_salon(request, slug)
    items = salon.services.annotate(n_pros=Count("professionals")).order_by("-is_active", "category", "name")
    return render_tab(request, salon, "services", "services.html", {"services": items})


@login_required
def service_edit(request, slug, pk=None):
    salon = owned_salon(request, slug)
    service = get_object_or_404(salon.services, pk=pk) if pk else None
    form = ServiceForm(request.POST or None, instance=service, salon=salon)
    if request.method == "POST" and form.is_valid():
        saved = form.save()
        messages.success(request, f"Prestation « {saved.name} » enregistrée.")
        if "add_another" in request.POST:
            return redirect("manage_service_new", slug=salon.slug)
        return redirect("manage_services", slug=salon.slug)
    return render_tab(request, salon, "services", "service_form.html", {"form": form, "service": service})


@login_required
@require_POST
def service_delete(request, slug, pk):
    salon = owned_salon(request, slug)
    service = get_object_or_404(salon.services, pk=pk)
    # Les rendez-vous gardent une copie du nom, du prix et de la durée : la suppression ne les efface pas
    service.delete()
    messages.success(request, f"Prestation « {service.name} » supprimée.")
    return redirect("manage_services", slug=salon.slug)


# --- Équipe -----------------------------------------------------------------------

@login_required
def team(request, slug):
    salon = owned_salon(request, slug)
    pros = (salon.professionals.prefetch_related("services", "working_hours")
            .annotate(upcoming=Count("bookings", filter=Q(bookings__date__gte=local_now().date(),
                                                          bookings__status=Booking.Status.CONFIRMED)))
            .order_by("-is_active", "display_name"))
    return render_tab(request, salon, "team", "team.html", {"pros": pros, "n_services": salon.services.count()})


@login_required
def pro_edit(request, slug, pk=None):
    salon = owned_salon(request, slug)
    pro = get_object_or_404(salon.professionals, pk=pk) if pk else None
    form = ProfessionalForm(request.POST or None, request.FILES or None, instance=pro, salon=salon)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            saved = form.save()
        messages.success(request, f"{saved.display_name} : profil enregistré.")
        return redirect("manage_team", slug=salon.slug)
    return render_tab(request, salon, "team", "pro_form.html", {"form": form, "pro": pro})


@login_required
@require_POST
def pro_delete(request, slug, pk):
    salon = owned_salon(request, slug)
    pro = get_object_or_404(salon.professionals, pk=pk)
    if pro.bookings.exists():
        pro.is_active = False
        pro.save(update_fields=["is_active", "updated_at"])
        messages.success(request, f"{pro.display_name} a des rendez-vous dans l'historique : "
                                  "retiré de l'équipe plutôt que supprimé.")
    else:
        pro.delete()
        messages.success(request, f"{pro.display_name} supprimé de l'équipe.")
    return redirect("manage_team", slug=salon.slug)


# --- Horaires et absences ------------------------------------------------------------

def _hours_context(salon, hours_form=None, absence_form=None):
    upcoming = (AvailabilityOverride.objects.filter(professional__salon=salon, date__gte=local_now().date())
                .select_related("professional").order_by("date", "start_time", "professional__display_name"))
    return {
        "hours_form": hours_form or SalonHoursForm(salon=salon),
        "absence_form": absence_form or AbsenceForm(salon=salon),
        "overrides": upcoming,
    }


@login_required
def hours(request, slug):
    salon = owned_salon(request, slug)
    form = SalonHoursForm(request.POST or None, salon=salon)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            salon.opening_hours.all().delete()
            OpeningHours.objects.bulk_create(
                OpeningHours(salon=salon, weekday=d, start_time=s, end_time=e) for d, s, e in form.weekly_hours
            )
        messages.success(request, "Horaires d'ouverture enregistrés.")
        return redirect("manage_hours", slug=salon.slug)
    return render_tab(request, salon, "hours", "hours.html", _hours_context(salon, hours_form=form))


@login_required
@require_POST
def absence_add(request, slug):
    salon = owned_salon(request, slug)
    form = AbsenceForm(request.POST, salon=salon)
    if not form.is_valid():
        return render_tab(request, salon, "hours", "hours.html", _hours_context(salon, absence_form=form))
    form.save()
    data = form.cleaned_data
    messages.success(request, "Enregistré. Les créneaux en ligne sont mis à jour.")
    if data["kind"] == AvailabilityOverride.Kind.CLOSED:
        # Rendez-vous déjà pris pendant l'absence : le gérant doit prévenir les clients
        clash = salon.bookings.filter(status=Booking.Status.CONFIRMED, date__range=(data["date_from"], data["date_to"]),
                                      professional__in=form.targets())
        if data["start_time"]:
            clash = clash.filter(start_time__lt=data["end_time"], end_time__gt=data["start_time"])
        if n := clash.count():
            messages.warning(request, f"Attention : {n} rendez-vous déjà pris sur cette période. "
                                      "Ils ne sont pas annulés automatiquement : prévenez les clients depuis l'onglet Rendez-vous.")
    return redirect("manage_hours", slug=salon.slug)


@login_required
@require_POST
def absence_delete(request, slug, pk):
    salon = owned_salon(request, slug)
    get_object_or_404(AvailabilityOverride, pk=pk, professional__salon=salon).delete()
    messages.success(request, "Supprimé.")
    return redirect("manage_hours", slug=salon.slug)


# --- Fiche du salon -----------------------------------------------------------------

@login_required
def info(request, slug):
    salon = owned_salon(request, slug)
    form = SalonInfoForm(request.POST or None, request.FILES or None, instance=salon)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Fiche du salon enregistrée.")
        return redirect("manage_info", slug=salon.slug)
    return render_tab(request, salon, "info", "info.html", {"form": form})
