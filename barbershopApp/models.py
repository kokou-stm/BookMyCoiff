from datetime import date as date_type, time

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, Q


class Weekday(models.IntegerChoices):
    MONDAY = 0, "Lundi"
    TUESDAY = 1, "Mardi"
    WEDNESDAY = 2, "Mercredi"
    THURSDAY = 3, "Jeudi"
    FRIDAY = 4, "Vendredi"
    SATURDAY = 5, "Samedi"
    SUNDAY = 6, "Dimanche"


class TimestampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class TimeRangeMixin(models.Model):

    start_time = models.TimeField("début")
    end_time = models.TimeField("fin")

    class Meta:
        abstract = True

    def clean(self):
        super().clean()
        if self.start_time and self.end_time and self.end_time <= self.start_time:
            raise ValidationError({"end_time": "L'heure de fin doit être après l'heure de début."})


class Salon(TimestampedModel):
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="owned_salons",
        verbose_name="gérant",
    )
    name = models.CharField("nom", max_length=150)
    slug = models.SlugField(unique=True)
    description = models.TextField(blank=True)
    cover_photo = models.ImageField("photo de couverture", upload_to="salons/covers/", blank=True)

    phone = models.CharField("téléphone", max_length=30)
    whatsapp = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)

    address = models.CharField("adresse", max_length=255)
    city = models.CharField("ville", max_length=100)
    latitude = models.DecimalField(max_digits=9, decimal_places=6)
    longitude = models.DecimalField(max_digits=9, decimal_places=6)

    base_rating = models.DecimalField(
        "note de base",
        max_digits=2,
        decimal_places=1,
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(5)],
    )

    workstation_count = models.PositiveSmallIntegerField("nombre de postes", default=1)

    offers_home_service = models.BooleanField("propose des services à domicile", default=False)

    is_accepting_bookings = models.BooleanField("accepte les réservations", default=True)
    is_published = models.BooleanField("publié", default=True)

    class Meta:
        ordering = ["name"]
        indexes = [models.Index(fields=["city"]), models.Index(fields=["latitude", "longitude"])]

    def __str__(self):
        return self.name

    @property
    def cover_image(self):
        if self.cover_photo:
            return self.cover_photo
        photo = next((p for p in self.photos.all() if p.kind == SalonPhoto.Kind.SETTING), None)
        return photo.image if photo else None

    def opening_ranges_for(self, day: date_type) -> list[tuple[time, time]]:
        return [
            (h.start_time, h.end_time)
            for h in self.opening_hours.filter(weekday=day.weekday()).order_by("start_time")
        ]


class SalonPhoto(TimestampedModel):
    class Kind(models.TextChoices):
        SETTING = "setting", "Cadre"
        WORK = "work", "Réalisation"

    salon = models.ForeignKey(Salon, on_delete=models.CASCADE, related_name="photos")
    image = models.ImageField(upload_to="salons/%Y/%m/")
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.SETTING)
    caption = models.CharField("légende", max_length=200, blank=True)
    service = models.ForeignKey(
        "Service", on_delete=models.SET_NULL, null=True, blank=True, related_name="photos"
    )
    professional = models.ForeignKey(
        "Professional", on_delete=models.SET_NULL, null=True, blank=True, related_name="photos"
    )
    position = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["position", "id"]

    def __str__(self):
        return f"{self.salon} — {self.get_kind_display()} #{self.pk}"


class Equipment(models.Model):

    salon = models.ForeignKey(Salon, on_delete=models.CASCADE, related_name="equipment")
    name = models.CharField("nom", max_length=120)
    description = models.CharField(max_length=255, blank=True)

    class Meta:
        verbose_name = "équipement"
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["salon", "name"], name="unique_equipment_per_salon")
        ]

    def __str__(self):
        return self.name


class Professional(TimestampedModel):

    salon = models.ForeignKey(Salon, on_delete=models.CASCADE, related_name="professionals")
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="professional_profile",
    )
    display_name = models.CharField("nom affiché", max_length=100)
    photo = models.ImageField(upload_to="professionals/", blank=True)
    bio = models.TextField(blank=True)
    qualifications = models.TextField(
        blank=True, help_text="Diplômes, formations, spécialités (une par ligne)."
    )
    years_of_experience = models.PositiveSmallIntegerField("années d'expérience", default=0)
    services = models.ManyToManyField(
        "Service", related_name="professionals", blank=True, verbose_name="services réalisés"
    )

    is_active = models.BooleanField("actif", default=True)
    is_accepting_bookings = models.BooleanField("accepte les réservations", default=True)

    class Meta:
        verbose_name = "professionnel"
        ordering = ["display_name"]

    def __str__(self):
        return f"{self.display_name} ({self.salon})"

    def base_ranges_for(self, day: date_type) -> list[tuple[time, time]]:
        hours = list(self.working_hours.all())
        if not hours:
            return self.salon.opening_ranges_for(day)
        return sorted((h.start_time, h.end_time) for h in hours if h.weekday == day.weekday())

    def availability_for(self, day: date_type) -> list[tuple[time, time]]:
        if not (self.is_active and self.is_accepting_bookings and self.salon.is_accepting_bookings):
            return []

        overrides = list(self.overrides.filter(date=day))
        if any(o.kind == AvailabilityOverride.Kind.CLOSED and o.is_full_day for o in overrides):
            return []

        ranges = self.base_ranges_for(day) + [
            (o.start_time, o.end_time) for o in overrides if o.kind == AvailabilityOverride.Kind.OPEN
        ]
        ranges = _merge(ranges)
        for o in overrides:
            if o.kind == AvailabilityOverride.Kind.CLOSED:
                ranges = _subtract(ranges, (o.start_time, o.end_time))
        return ranges


class Service(TimestampedModel):
    class Category(models.TextChoices):
        HAIRCUT = "haircut", "Coupe"
        BEARD = "beard", "Barbe"
        BRAIDS = "braids", "Tresses / nattes"
        COLOR = "color", "Coloration"
        CARE = "care", "Soin"
        STYLING = "styling", "Coiffage"
        OTHER = "other", "Autre"

    salon = models.ForeignKey(Salon, on_delete=models.CASCADE, related_name="services")
    name = models.CharField("nom", max_length=120)
    category = models.CharField(
        "catégorie", max_length=20, choices=Category.choices, default=Category.HAIRCUT
    )
    description = models.TextField(blank=True)
    price = models.DecimalField("prix", max_digits=10, decimal_places=2, validators=[MinValueValidator(0)])
    duration_minutes = models.PositiveSmallIntegerField(
        "durée (min)", validators=[MinValueValidator(5)]
    )
    buffer_minutes = models.PositiveSmallIntegerField(
        "marge (min)", default=0, help_text="Temps tampon ajouté après la prestation."
    )
    available_at_home = models.BooleanField("disponible à domicile", default=False)
    is_active = models.BooleanField("actif", default=True)

    class Meta:
        ordering = ["category", "name"]
        constraints = [
            models.UniqueConstraint(fields=["salon", "name"], name="unique_service_per_salon")
        ]

    def __str__(self):
        return f"{self.name} — {self.salon}"

    @property
    def blocked_minutes(self) -> int:
        return self.duration_minutes + self.buffer_minutes

    def clean(self):
        super().clean()
        if self.available_at_home and self.salon_id and not self.salon.offers_home_service:
            raise ValidationError(
                {"available_at_home": "Le salon ne propose pas de services à domicile."}
            )


class OpeningHours(TimeRangeMixin):

    salon = models.ForeignKey(Salon, on_delete=models.CASCADE, related_name="opening_hours")
    weekday = models.PositiveSmallIntegerField("jour", choices=Weekday.choices)

    class Meta:
        verbose_name = "horaire d'ouverture"
        verbose_name_plural = "horaires d'ouverture"
        ordering = ["weekday", "start_time"]
        constraints = [
            models.CheckConstraint(
                condition=Q(end_time__gt=F("start_time")), name="opening_hours_end_after_start"
            )
        ]

    def __str__(self):
        return f"{self.get_weekday_display()} {self.start_time:%H:%M}–{self.end_time:%H:%M}"


class WorkingHours(TimeRangeMixin):

    professional = models.ForeignKey(
        Professional, on_delete=models.CASCADE, related_name="working_hours"
    )
    weekday = models.PositiveSmallIntegerField("jour", choices=Weekday.choices)

    class Meta:
        verbose_name = "horaire de travail"
        verbose_name_plural = "horaires de travail"
        ordering = ["weekday", "start_time"]
        constraints = [
            models.CheckConstraint(
                condition=Q(end_time__gt=F("start_time")), name="working_hours_end_after_start"
            )
        ]

    def __str__(self):
        return f"{self.professional.display_name} — {self.get_weekday_display()} {self.start_time:%H:%M}–{self.end_time:%H:%M}"


class AvailabilityOverride(TimestampedModel):

    class Kind(models.TextChoices):
        OPEN = "open", "Ouvert"
        CLOSED = "closed", "Fermé"

    professional = models.ForeignKey(
        Professional, on_delete=models.CASCADE, related_name="overrides"
    )
    date = models.DateField()
    kind = models.CharField("type", max_length=10, choices=Kind.choices)
    start_time = models.TimeField("début", null=True, blank=True)
    end_time = models.TimeField("fin", null=True, blank=True)
    reason = models.CharField("motif", max_length=200, blank=True)

    class Meta:
        verbose_name = "ajustement de disponibilité"
        verbose_name_plural = "ajustements de disponibilité"
        ordering = ["date", "start_time"]
        indexes = [models.Index(fields=["professional", "date"])]
        constraints = [
            models.CheckConstraint(
                condition=Q(start_time__isnull=True, end_time__isnull=True)
                | Q(start_time__isnull=False, end_time__isnull=False, end_time__gt=F("start_time")),
                name="override_valid_time_range",
            ),
            models.CheckConstraint(
                condition=~Q(kind="open") | Q(start_time__isnull=False),
                name="override_open_requires_times",
            ),
        ]

    def __str__(self):
        when = "toute la journée" if self.is_full_day else f"{self.start_time:%H:%M}–{self.end_time:%H:%M}"
        return f"{self.professional.display_name} — {self.date} — {self.get_kind_display()} {when}"

    @property
    def is_full_day(self) -> bool:
        return self.start_time is None and self.end_time is None

    def clean(self):
        super().clean()
        if (self.start_time is None) != (self.end_time is None):
            raise ValidationError("Renseignez les deux heures, ou aucune pour toute la journée.")
        if self.start_time and self.end_time <= self.start_time:
            raise ValidationError({"end_time": "L'heure de fin doit être après l'heure de début."})
        if self.kind == self.Kind.OPEN and self.is_full_day:
            raise ValidationError("Une ouverture exceptionnelle doit avoir des heures.")


def _merge(ranges: list[tuple[time, time]]) -> list[tuple[time, time]]:
    merged: list[tuple[time, time]] = []
    for start, end in sorted(ranges):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _subtract(ranges: list[tuple[time, time]], cut: tuple[time, time]) -> list[tuple[time, time]]:
    cut_start, cut_end = cut
    result = []
    for start, end in ranges:
        if cut_end <= start or cut_start >= end:
            result.append((start, end))
            continue
        if start < cut_start:
            result.append((start, cut_start))
        if cut_end < end:
            result.append((cut_end, end))
    return result

BOOKING_CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
BOOKING_CODE_LENGTH = 6


def new_booking_code() -> str:
    import secrets

    return "".join(secrets.choice(BOOKING_CODE_ALPHABET) for _ in range(BOOKING_CODE_LENGTH))


class CustomerProfile(TimestampedModel):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="customer")
    phone = models.CharField("téléphone", max_length=30)

    class Meta:
        verbose_name = "profil client"

    def __str__(self):
        return f"{self.user.get_full_name() or self.user.username} — {self.phone}"


class Conversation(TimestampedModel):
    salon = models.ForeignKey(Salon, on_delete=models.CASCADE, related_name="conversations")
    customer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="chat_conversations"
    )

    class Meta:
        ordering = ["-updated_at"]
        constraints = [
            models.UniqueConstraint(fields=["salon", "customer"], name="unique_salon_customer_conversation"),
        ]

    def __str__(self):
        return f"Conversation — {self.salon} — {self.customer}"


class Message(TimestampedModel):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="messages")
    sender = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="sent_chat_messages"
    )
    body = models.TextField("message", max_length=2000)
    read_at = models.DateTimeField("lu le", null=True, blank=True)

    class Meta:
        ordering = ["created_at", "pk"]

    def __str__(self):
        return f"Message #{self.pk} — {self.conversation}"
 

class Booking(TimestampedModel):
    class Status(models.TextChoices):
        CONFIRMED = "confirmed", "Confirmée"
        CANCELLED_BY_CLIENT = "cancelled_client", "Annulée par le client"
        CANCELLED_BY_SALON = "cancelled_salon", "Annulée par le salon"
        COMPLETED = "completed", "Venu"
        NO_SHOW = "no_show", "Absent"

    code =models.CharField(max_length=12, unique=True, editable=False)
    salon = models.ForeignKey(Salon, on_delete=models.CASCADE, related_name="bookings")
    professional = models.ForeignKey(
        Professional, on_delete=models.SET_NULL, null=True, related_name="bookings", verbose_name="coiffeur"
    )
    service = models.ForeignKey(Service, on_delete=models.SET_NULL, null=True, related_name="bookings")
    customer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="bookings", verbose_name="compte client",
    )
    service_name = models.CharField("prestation", max_length=120)
    price = models.DecimalField("prix", max_digits=10, decimal_places=2)
    duration_minutes = models.PositiveSmallIntegerField("durée (min)")

    date = models.DateField()
    start_time = models.TimeField("début")
    end_time = models.TimeField("fin (agenda)")

    client_name = models.CharField("nom du client", max_length=120)
    client_phone = models.CharField("téléphone du client", max_length=30)
    client_email = models.EmailField("e-mail du client", blank=True)
    note = models.CharField("message pour le salon", max_length=300, blank=True)

    status = models.CharField("statut", max_length=20, choices=Status.choices, default=Status.CONFIRMED)
    cancelled_at = models.DateTimeField("annulée le", null=True, blank=True)
    late_minutes = models.PositiveSmallIntegerField("retard annoncé (min)", null=True, blank=True)
    late_reported_at = models.DateTimeField("retard annoncé le", null=True, blank=True)
    reminder_sent_at = models.DateTimeField("rappel envoyé le", null=True, blank=True)

    class Meta:
        verbose_name = "réservation"
        ordering = ["date", "start_time"]
        indexes = [
            models.Index(fields=["professional", "date"]),
            models.Index(fields=["salon", "date"]),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(end_time__gt=F("start_time")), name="booking_end_after_start"),
        ]

    def __str__(self):
        return f"{self.code} — {self.client_name} — {self.date} {self.start_time:%H:%M}"

    def save(self, *args, **kwargs):
        if not self.code:
            self.code = new_booking_code()
            while Booking.objects.filter(code=self.code).exists():
                self.code = new_booking_code()
        super().save(*args, **kwargs)

    @property
    def is_active(self) -> bool:
        return self.status == self.Status.CONFIRMED

    @property
    def is_cancelled(self) -> bool:
        return self.status in (self.Status.CANCELLED_BY_CLIENT, self.Status.CANCELLED_BY_SALON)


class Review(TimestampedModel):
    booking = models.OneToOneField(Booking, on_delete=models.CASCADE, related_name="review")
    salon_rating = models.PositiveSmallIntegerField(
        "note du salon", validators=[MinValueValidator(1), MaxValueValidator(5)]
    )
    professional_rating = models.PositiveSmallIntegerField(
        "note du professionnel", null=True, blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(5)],
    )
    comment = models.CharField("commentaire", max_length=1000, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def clean(self):
        super().clean()
        if self.booking_id and self.booking.status != Booking.Status.COMPLETED:
            raise ValidationError({"booking": "Un avis est possible après un rendez-vous marqué « Venu »."})
        if self.booking_id and self.professional_rating is not None and not self.booking.professional_id:
            raise ValidationError({
                "professional_rating": "La réservation ne désigne pas de professionnel à noter."
            })

    def __str__(self):
        return f"Avis {self.salon_rating}/5 — {self.booking.code}"
