from datetime import date, time, timedelta
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.contrib.messages.views import SuccessMessageMixin
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Prefetch, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.safestring import mark_safe
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
import segno
from rest_framework import permissions, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from .booking import (
    BookingError,
    available_times,
    bookable_professionals,
    LATE_CHOICES,
    can_cancel,
    can_report_late,
    cancel_booking,
    create_booking,
    days_with_slots,
    find_booking,
    local_now,
    move_booking,
    move_target,
    normalize_code,
    report_late,
)
from .forms import BookingContactForm, BookingLookupForm, ChatMessageForm, CustomerSignupForm, OwnerSignupForm, ReviewForm, SalonForm
from .models import (
    AvailabilityOverride,
    Booking,
    Conversation,
    Equipment,
    OpeningHours,
    Professional,
    Salon,
    SalonPhoto,
    Message,
    Review,
    Service,
    WorkingHours,
)
from . import notifications
from .manage_views import readiness
from .search import SearchError, search_salons
from .serializers import (
    AvailabilityOverrideSerializer,
    EquipmentSerializer,
    OpeningHoursSerializer,
    ProfessionalSerializer,
    SalonDetailSerializer,
    SalonListSerializer,
    SalonPhotoSerializer,
    SalonSerializer,
    ServiceSerializer,
    WorkingHoursSerializer,
)

MAX_AVAILABILITY_DAYS = 14


def managed_professionals(user):
    if not user.is_authenticated:
        return Professional.objects.none()
    return Professional.objects.filter(Q(salon__owner=user) | Q(user=user)).distinct()


class SalonViewSet(viewsets.ReadOnlyModelViewSet):

    permission_classes = [permissions.AllowAny]
    lookup_field = "slug"

    def get_serializer_class(self):
        return SalonDetailSerializer if self.action == "retrieve" else SalonListSerializer

    def get_queryset(self):
        return Salon.objects.filter(is_published=True).prefetch_related(
            "photos", "services", "equipment", "opening_hours",
            Prefetch("professionals", queryset=Professional.objects.prefetch_related("services")),
        )

    def list(self, request, *args, **kwargs):
        try:
            salons = search_salons(request.query_params)
        except SearchError as exc:
            raise serializers.ValidationError(exc.args[0])
        page = self.paginate_queryset(salons)
        serializer = self.get_serializer(page if page is not None else salons, many=True)
        return self.get_paginated_response(serializer.data) if page is not None else Response(serializer.data)


class ProfessionalAvailabilityViewSet(viewsets.GenericViewSet):
    permission_classes = [permissions.AllowAny]
    queryset = Professional.objects.filter(salon__is_published=True).select_related("salon")

    @action(detail=True, methods=["get"])
    def availability(self, request, pk=None):
        professional = self.get_object()
        try:
            start = date.fromisoformat(request.query_params.get("date", date.today().isoformat()))
            days = int(request.query_params.get("days", 1))
        except ValueError:
            raise serializers.ValidationError("Paramètres invalides : date=AAAA-MM-JJ, days=entier.")
        if not 1 <= days <= MAX_AVAILABILITY_DAYS:
            raise serializers.ValidationError({"days": f"Entre 1 et {MAX_AVAILABILITY_DAYS}."})

        result = []
        for offset in range(days):
            day = start + timedelta(days=offset)
            result.append({
                "date": day.isoformat(),
                "ranges": [
                    {"start": s.strftime("%H:%M"), "end": e.strftime("%H:%M")}
                    for s, e in professional.availability_for(day)
                ],
            })
        return Response({"professional": professional.id, "days": result})


class ManageSalonViewSet(viewsets.ModelViewSet):

    serializer_class = SalonSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return Salon.objects.filter(owner=self.request.user)

    def perform_create(self, serializer):
        serializer.save(owner=self.request.user)


class OwnedBySalonViewSet(viewsets.ModelViewSet):

    permission_classes = [permissions.IsAuthenticated]
    model = None

    def get_queryset(self):
        qs = self.model.objects.filter(salon__owner=self.request.user)
        if salon := self.request.query_params.get("salon"):
            qs = qs.filter(salon_id=salon)
        return qs


class ManageServiceViewSet(OwnedBySalonViewSet):
    model = Service
    serializer_class = ServiceSerializer


class ManageEquipmentViewSet(OwnedBySalonViewSet):
    model = Equipment
    serializer_class = EquipmentSerializer


class ManageSalonPhotoViewSet(OwnedBySalonViewSet):
    model = SalonPhoto
    serializer_class = SalonPhotoSerializer


class ManageOpeningHoursViewSet(OwnedBySalonViewSet):
    model = OpeningHours
    serializer_class = OpeningHoursSerializer


class IsSalonOwnerForDestructive(permissions.BasePermission):

    def has_permission(self, request, view):
        return view.action not in ("create", "destroy") or Salon.objects.filter(owner=request.user).exists()

    def has_object_permission(self, request, view, obj):
        return view.action != "destroy" or obj.salon.owner_id == request.user.id


class ManageProfessionalViewSet(viewsets.ModelViewSet):
    serializer_class = ProfessionalSerializer
    permission_classes = [permissions.IsAuthenticated, IsSalonOwnerForDestructive]

    def get_queryset(self):
        qs = managed_professionals(self.request.user).select_related("salon").prefetch_related("services")
        if salon := self.request.query_params.get("salon"):
            qs = qs.filter(salon_id=salon)
        return qs

    @action(detail=True, methods=["post"])
    def toggle_bookings(self, request, pk=None):
        professional = self.get_object()
        professional.is_accepting_bookings = not professional.is_accepting_bookings
        professional.save(update_fields=["is_accepting_bookings", "updated_at"])
        return Response({"is_accepting_bookings": professional.is_accepting_bookings})


class OwnedByProfessionalViewSet(viewsets.ModelViewSet):

    permission_classes = [permissions.IsAuthenticated]
    model = None

    def get_queryset(self):
        qs = self.model.objects.filter(professional__in=managed_professionals(self.request.user))
        if professional := self.request.query_params.get("professional"):
            qs = qs.filter(professional_id=professional)
        return qs


class ManageWorkingHoursViewSet(OwnedByProfessionalViewSet):
    model = WorkingHours
    serializer_class = WorkingHoursSerializer


class ManageAvailabilityOverrideViewSet(OwnedByProfessionalViewSet):

    model = AvailabilityOverride
    serializer_class = AvailabilityOverrideSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        if day := self.request.query_params.get("date"):
            qs = qs.filter(date=day)
        return qs

HOME_PAGE_SIZE = 12


def is_salon_owner(user):
    return user.is_authenticated and user.owned_salons.exists()


def home(request):
    try:
        salons = search_salons(request.GET)
    except SearchError:
        params = request.GET.copy()
        for key in ("lat", "lng", "radius_km", "min_rating"):
            params.pop(key, None)
        salons = search_salons(params)

    page = Paginator(salons, HOME_PAGE_SIZE).get_page(request.GET.get("page"))
    query = request.GET.copy()
    query.pop("page", None)
    query.pop("salon", None)

    return render(request, "barbershopApp/home.html", {
        "page": page,
        "service_tiles": _service_tiles(query),
        "filters": {
            "search": request.GET.get("search", ""),
            "where": request.GET.get("where", ""),
            "service_category": request.GET.get("service_category", ""),
            "home_service": request.GET.get("home_service") == "true",
            "open": request.GET.get("open") == "true",
            "min_rating": request.GET.get("min_rating", ""),
            "lat": request.GET.get("lat", ""),
            "lng": request.GET.get("lng", ""),
        },
        "located": isinstance(salons, list),
        "can_book": not is_salon_owner(request.user),
        "active_filters": sum((
            bool(request.GET.get("service_category")),
            request.GET.get("home_service") == "true",
            request.GET.get("open") == "true",
            bool(request.GET.get("min_rating")),
        )),
        "querystring": query.urlencode(),
        "currency": getattr(settings, "BOOKMYCOIFF_CURRENCY", ""),
    })


def _service_tiles(query):
    current = query.get("service_category", "")
    tiles = []
    for value, label in Service.Category.choices:
        params = query.copy()
        params.pop("service_category", None)
        if value != current:
            params["service_category"] = value
        tiles.append({"key": value, "label": label, "active": value == current, "url": "?" + params.urlencode()})

    return tiles


class PasswordChangeView(SuccessMessageMixin, auth_views.PasswordChangeView):
    template_name = "barbershopApp/password_change.html"
    success_url = reverse_lazy("account_home")
    success_message = "Votre mot de passe a été modifié."


class PasswordResetView(auth_views.PasswordResetView):

    template_name = "barbershopApp/password_reset.html"
    email_template_name = "barbershopApp/emails/password_reset.txt"
    subject_template_name = "barbershopApp/emails/password_reset_subject.txt"
    success_url = reverse_lazy("password_reset_done")
    extra_email_context = {"site_name": "BookMyCoiff"}

    def get_context_data(self, **kwargs):
        return {**super().get_context_data(**kwargs), "enabled": settings.EMAIL_ENABLED}

    def post(self, request, *args, **kwargs):
        if not settings.EMAIL_ENABLED:
            return self.get(request, *args, **kwargs)
        return super().post(request, *args, **kwargs)


def _login_existing_owner(request):
    email = request.POST.get("account-email", "").strip().lower()
    password = request.POST.get("account-password1", "")
    if not email or not password:
        return False
    user = authenticate(request, username=email, password=password)
    if user is None:
        return False
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    return True


def salon_register(request):
    needs_account = not request.user.is_authenticated
    if request.method == "POST":
        if needs_account and _login_existing_owner(request):
            needs_account = False
            recent = request.user.owned_salons.filter(
                name__iexact=request.POST.get("name", "").strip(),
                created_at__gte=timezone.now() - timedelta(minutes=15),
            ).first()
            if recent:
                messages.success(request, f"« {recent.name} » est en ligne : les clients peuvent déjà le trouver.")
                return redirect("my_salons")
        account_form = OwnerSignupForm(request.POST, prefix="account") if needs_account else None
        salon_form = SalonForm(request.POST, request.FILES)
        if salon_form.is_valid() and (account_form is None or account_form.is_valid()):
            with transaction.atomic():
                owner = account_form.save() if account_form else request.user
                salon = salon_form.save(owner=owner)
            if account_form:
                login(request, owner, backend="django.contrib.auth.backends.ModelBackend")
            messages.success(request, f"« {salon.name} » est en ligne : les clients peuvent déjà le trouver.")
            return redirect("my_salons")
    else:
        account_form = OwnerSignupForm(prefix="account") if needs_account else None
        salon_form = SalonForm()
    return render(request, "barbershopApp/salon_register.html", {
        "account_form": account_form, "form": salon_form,
    })


@login_required
def my_salons(request):
    upcoming = Booking.objects.filter(date__gte=local_now().date()).select_related("professional").order_by("date", "start_time")
    salons = request.user.owned_salons.prefetch_related(
        "opening_hours", "professionals", Prefetch("bookings", queryset=upcoming, to_attr="upcoming_bookings"),
    ).order_by("-created_at")
    salons = list(salons)
    for salon in salons:
        salon.missing = readiness(salon)
        salon.open_days = len({h.weekday for h in salon.opening_hours.all()})
    return render(request, "barbershopApp/my_salons.html", {
        "salons": salons, "currency": getattr(settings, "BOOKMYCOIFF_CURRENCY", ""),
    })

SESSION_BOOKINGS = "booking_codes"


def _remember_booking(request, code):
    codes = [c for c in request.session.get(SESSION_BOOKINGS, []) if c != code]
    request.session[SESSION_BOOKINGS] = (codes + [code])[-20:]
    if request.user.is_authenticated:
        Booking.objects.filter(code=code, customer__isnull=True).update(customer=request.user)


def attach_session_bookings(request, user):
    codes = request.session.get(SESSION_BOOKINGS, [])
    if codes:
        Booking.objects.filter(code__in=codes, customer__isnull=True).update(customer=user)


def _has_access(request, code):
    if code in request.session.get(SESSION_BOOKINGS, []):
        return True
    return request.user.is_authenticated and Booking.objects.filter(code=code, customer=request.user).exists()


@login_required
def account_home(request):
    if request.user.owned_salons.exists() or not hasattr(request.user, "customer"):
        return redirect("my_salons")
    return redirect("my_bookings")


def customer_signup(request):
    if request.user.is_authenticated:
        return redirect("account_home")
    next_url = request.POST.get("next") or request.GET.get("next", "")
    if not url_has_allowed_host_and_scheme(next_url, {request.get_host()}, request.is_secure()):
        next_url = ""
    form = CustomerSignupForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        messages.success(request, "Votre compte est créé. Vos réservations sont maintenant regroupées ici.")
        return redirect(next_url or "my_bookings")
    return render(request, "barbershopApp/customer_signup.html", {"form": form, "next": next_url})


@login_required
def my_bookings(request):
    today = local_now().date()
    bookings = list(request.user.bookings.select_related("salon", "professional").order_by("date", "start_time"))
    upcoming = [b for b in bookings if b.date >= today and b.status == Booking.Status.CONFIRMED]
    past = [b for b in reversed(bookings) if b not in upcoming][:30]
    return render(request, "barbershopApp/my_bookings.html", {
        "upcoming": upcoming, "past": past, "currency": getattr(settings, "BOOKMYCOIFF_CURRENCY", ""),
    })


def _parse_day(value, allowed):
    try:
        day = date.fromisoformat(value or "")
    except ValueError:
        return None
    return day if day in allowed else None


def _group_times(minutes):
    groups = {"Matin": [], "Après-midi": [], "Soir": []}
    for m in minutes:
        label = f"{m // 60:02d}:{m % 60:02d}"
        groups["Matin" if m < 12 * 60 else "Après-midi" if m < 17 * 60 else "Soir"].append(label)
    return [(name, items) for name, items in groups.items() if items]


def _contact_initial(user):
    if not user.is_authenticated:
        return {}
    profile = getattr(user, "customer", None)
    return {"client_name": user.get_full_name(), "client_phone": profile.phone if profile else "",
            "client_email": user.email}


def booking_page(request, slug):
    salon = get_object_or_404(Salon.objects.filter(is_published=True), slug=slug)
    if is_salon_owner(request.user):
        messages.error(request, "La réservation en ligne est réservée aux clients. Connectez-vous avec un compte client pour réserver.")
        return redirect("my_salons")
    params = request.POST if request.method == "POST" else request.GET
    services = list(salon.services.filter(is_active=True))
    service = next((s for s in services if str(s.pk) == params.get("service")), None)

    pros = bookable_professionals(salon, service) if service else []
    pro_param = params.get("pro", "")
    professional = next((p for p in pros if str(p.pk) == pro_param), None)
    if service and len(pros) == 1:
        professional, pro_param = pros[0], str(pros[0].pk)
    pro_chosen = bool(service and (professional or (pro_param == "any" and pros)))

    now = local_now()
    days = days_with_slots(salon, service, professional, now) if pro_chosen else []
    day = _parse_day(params.get("date"), [d for d, count in days if count])
    times = available_times(salon, service, day, professional, now) if day else {}
    start_label = params.get("time", "")
    start = next((m for m in times if f"{m // 60:02d}:{m % 60:02d}" == start_label), None)

    error = None
    form = None
    if start is not None:
        form = BookingContactForm(request.POST if request.method == "POST" else None, initial=_contact_initial(request.user))
    if request.method == "POST":
        if start is None:
            error = "Ce créneau n'est plus disponible. Choisissez une autre heure."
        elif form.is_valid():
            try:
                booking = create_booking(
                    salon=salon, service=service, professional=professional, day=day,
                    start=time(start // 60, start % 60), now=now,
                    customer=request.user if request.user.is_authenticated else None, **form.cleaned_data,
                )
            except BookingError as exc:
                error = str(exc)
            else:
                _remember_booking(request, booking.code)
                notifications.booking_created(booking)
                return redirect(f"{reverse('booking_detail', args=[booking.code])}?new=1")

    def link(**choices):
        return "?" + urlencode({k: v for k, v in choices.items() if v not in (None, "")})

    return render(request, "barbershopApp/booking.html", {
        "salon": salon,
        "currency": getattr(settings, "BOOKMYCOIFF_CURRENCY", ""),
        "services": [{"obj": s, "url": link(service=s.pk), "active": s == service} for s in services],
        "service": service,
        "pros": [{"obj": p, "url": link(service=service.pk, pro=p.pk), "active": p == professional} for p in pros] if service else [],
        "any_pro_url": link(service=service.pk, pro="any") if service else "",
        "any_pro_active": pro_param == "any" and professional is None,
        "professional": professional,
        "pro_param": pro_param,
        "pro_chosen": pro_chosen,
        "days": [{"day": d, "count": c, "active": d == day,
                  "url": link(service=service.pk, pro=pro_param, date=d.isoformat())} for d, c in days],
        "day": day,
        "has_slots": any(count for _, count in days),
        "time_groups": [
            (name, [{"label": t, "active": t == start_label and start is not None,
                     "url": link(service=service.pk, pro=pro_param, date=day.isoformat(), time=t)} for t in items])
            for name, items in _group_times(times)
        ] if day else [],
        "start_label": start_label if start is not None else "",
        "form": form,
        "error": error,
    })


def booking_qr_svg(request, code):
    url = request.build_absolute_uri(f"{reverse('booking_lookup')}?{urlencode({'code': code})}")
    svg = segno.make(url, error="m").svg_inline(scale=5, border=2, dark="#16181d", omitsize=True)
    return mark_safe(svg.replace("<svg ", '<svg role="img" aria-label="QR code de la réservation" ', 1))


def booking_detail(request, code):
    code = normalize_code(code)
    if not _has_access(request, code):
        return redirect(f"{reverse('booking_lookup')}?{urlencode({'code': code})}")
    booking = get_object_or_404(Booking.objects.select_related("salon", "professional"), code=code)
    return render(request, "barbershopApp/booking_detail.html", {
        "booking": booking,
        "qr_svg": booking_qr_svg(request, code),
        "can_cancel": can_cancel(booking),
        "can_report_late": can_report_late(booking),
        "late_choices": LATE_CHOICES,
        "just_booked": request.GET.get("new") == "1",
        "currency": getattr(settings, "BOOKMYCOIFF_CURRENCY", ""),
    })


def booking_move(request, code):
    code = normalize_code(code)
    if not _has_access(request, code):
        return redirect(f"{reverse('booking_lookup')}?{urlencode({'code': code})}")
    booking = get_object_or_404(Booking.objects.select_related("salon", "professional", "service"), code=code)
    detail_url = reverse("booking_detail", args=[code])
    if not can_cancel(booking):
        messages.error(request, "Cette réservation ne peut plus être modifiée.")
        return redirect(detail_url)
    try:
        service, same_pro = move_target(booking)
    except BookingError as exc:
        messages.error(request, str(exc))
        return redirect(detail_url)

    params = request.POST if request.method == "POST" else request.GET
    any_pro = params.get("pro") == "any" or same_pro is None
    professional = None if any_pro else same_pro
    pro_param = "any" if any_pro and same_pro else ""

    now = local_now()
    days = days_with_slots(booking.salon, service, professional, now, ignore=booking)
    day = _parse_day(params.get("date"), [d for d, count in days if count])
    times = available_times(booking.salon, service, day, professional, now, ignore=booking) if day else {}
    start_label = params.get("time", "")
    start = next((m for m in times if f"{m // 60:02d}:{m % 60:02d}" == start_label), None)

    error = None
    if request.method == "POST":
        if start is None:
            error = "Ce créneau n'est plus disponible. Choisissez une autre heure."
        else:
            old_date, old_time = booking.date, booking.start_time
            try:
                booking = move_booking(booking, professional=professional, day=day,
                                       start=time(start // 60, start % 60), now=now)
            except BookingError as exc:
                error = str(exc)
            else:
                notifications.booking_moved(booking, old_date, old_time)
                messages.success(request, "Votre rendez-vous est déplacé. Votre code ne change pas.")
                return redirect(detail_url)

    def link(**choices):
        return "?" + urlencode({k: v for k, v in choices.items() if v not in (None, "")})

    return render(request, "barbershopApp/booking_move.html", {
        "booking": booking,
        "salon": booking.salon,
        "same_pro": same_pro,
        "any_pro": any_pro,
        "pro_param": pro_param,
        "any_pro_url": link(pro="any"),
        "days": [{"day": d, "count": c, "active": d == day,
                  "url": link(pro=pro_param, date=d.isoformat())} for d, c in days],
        "day": day,
        "has_slots": any(count for _, count in days),
        "time_groups": [
            (name, [{"label": t, "active": t == start_label and start is not None,
                     "url": link(pro=pro_param, date=day.isoformat(), time=t)} for t in items])
            for name, items in _group_times(times)
        ] if day else [],
        "start_label": start_label if start is not None else "",
        "error": error,
    })


def booking_cancel(request, code):
    code = normalize_code(code)
    if request.method != "POST" or not _has_access(request, code):
        return redirect("booking_detail", code=code)
    booking = get_object_or_404(Booking.objects.select_related("salon__owner", "professional", "customer"), code=code)
    try:
        cancel_booking(booking)
    except BookingError as exc:
        messages.error(request, str(exc))
    else:
        notifications.booking_cancelled_by_client(booking)
        messages.success(request, "Votre réservation est annulée. Le créneau est libéré pour d'autres clients.")
    return redirect("booking_detail", code=code)


def booking_late(request, code):
    code = normalize_code(code)
    if request.method != "POST" or not _has_access(request, code):
        return redirect("booking_detail", code=code)
    booking = get_object_or_404(Booking.objects.select_related("salon__owner", "professional"), code=code)
    try:
        minutes = int(request.POST.get("minutes", ""))
    except ValueError:
        minutes = 0
    try:
        report_late(booking, minutes)
    except BookingError as exc:
        messages.error(request, str(exc))
    else:
        notifications.booking_late(booking)
        messages.success(request, f"Le salon est prévenu : retard d'environ {minutes} minutes.")
    return redirect("booking_detail", code=code)


def booking_lookup(request):
    form = BookingLookupForm(request.POST or None, initial={"code": request.GET.get("code", "")})
    not_found = False
    if request.method == "POST" and form.is_valid():
        booking = find_booking(form.cleaned_data["code"], form.cleaned_data["phone"])
        if booking:
            _remember_booking(request, booking.code)
            return redirect("booking_detail", code=booking.code)
        not_found = True
    return render(request, "barbershopApp/booking_lookup.html", {"form": form, "not_found": not_found})


@csrf_exempt
@require_POST
def cron_reminders(request):
    token = request.headers.get("X-Cron-Token", "")
    if not settings.CRON_TOKEN or not constant_time_compare(token, settings.CRON_TOKEN):
        return JsonResponse({"error": "forbidden"}, status=403)
    return JsonResponse({"sent": notifications.send_reminders()})



@login_required
def chat_inbox(request):
    conversations = Conversation.objects.filter(
        Q(customer=request.user) | Q(salon__owner=request.user)
    ).select_related("salon", "customer").annotate(
        unread_count=Count(
            "messages",
            filter=Q(messages__read_at__isnull=True) & ~Q(messages__sender=request.user),
        )
    )
    for conversation in conversations:
        conversation.other_label = (
            conversation.salon.name
            if conversation.salon.owner_id != request.user.id
            else (conversation.customer.get_full_name() or conversation.customer.username)
        )
    return render(request, "barbershopApp/chat_list.html", {"conversations": conversations})


@login_required
def chat_start(request, slug):
    salon = get_object_or_404(Salon.objects.filter(is_published=True), slug=slug)
    if salon.owner_id == request.user.id:
        messages.info(request, "Vous gérez ce salon. Consultez les conversations depuis votre messagerie.")
        return redirect("chat_inbox")
    if not hasattr(request.user, "customer"):
        messages.error(request, "Un compte client est nécessaire pour écrire à un salon.")
        return redirect("account_home")
    conversation, _ = Conversation.objects.get_or_create(salon=salon, customer=request.user)
    return redirect("chat_detail", pk=conversation.pk)


@login_required
def chat_detail(request, pk):
    conversation = get_object_or_404(
        Conversation.objects.select_related("salon", "customer", "salon__owner").filter(
            Q(customer=request.user) | Q(salon__owner=request.user)
        ),
        pk=pk,
    )
    conversation.messages.exclude(sender=request.user).filter(read_at__isnull=True).update(read_at=timezone.now())
    other_label = (
        conversation.salon.name
        if conversation.salon.owner_id != request.user.id
        else (conversation.customer.get_full_name() or conversation.customer.username)
    )
    form = ChatMessageForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        message = form.save(commit=False)
        message.conversation = conversation
        message.sender = request.user
        message.save()
        conversation.save(update_fields=["updated_at"])
        return redirect("chat_detail", pk=conversation.pk)
    return render(request, "barbershopApp/chat_detail.html", {
        "conversation": conversation,
        "other_label": other_label,
        "form": form,
    })


@login_required
def booking_review(request, code):
    code = normalize_code(code)
    booking = get_object_or_404(
        Booking.objects.select_related("salon", "professional", "customer"),
        code=code,
        customer=request.user,
        status=Booking.Status.COMPLETED,
    )
    review = Review.objects.filter(booking=booking).first()
    if request.method == "POST" and review is None:
        review = Review(booking=booking)
    form = ReviewForm(request.POST or None, instance=review, booking=booking)
    if request.method == "POST" and form.is_valid():
        saved_review = form.save(commit=False)
        saved_review.booking = booking
        if not booking.professional_id:
            saved_review.professional_rating = None
        saved_review.full_clean()
        saved_review.save()
        messages.success(request, "Votre avis a été enregistré.")
        return redirect("booking_detail", code=booking.code)
    return render(request, "barbershopApp/booking_review.html", {"booking": booking, "form": form})
