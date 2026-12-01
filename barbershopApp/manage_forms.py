"""Formulaires de l'espace gérant (prestations, équipe, horaires, absences, fiche du salon)."""

from datetime import timedelta

from django import forms
from django.conf import settings

from .booking import local_now
from .forms import SalonForm, WeeklyHoursMixin, hours_by_day
from .models import AvailabilityOverride, Professional, Service

MAX_ABSENCE_DAYS = 60


class SalonInfoForm(forms.ModelForm):
    """Fiche du salon, sans les horaires (onglet à part)."""

    class Meta(SalonForm.Meta):
        fields = SalonForm.Meta.fields + ["is_accepting_bookings"]
        labels = {**SalonForm.Meta.labels, "is_accepting_bookings": "Accepter les réservations en ligne"}
        help_texts = {
            "is_accepting_bookings": "Décochez pour suspendre les réservations (vacances, travaux…). "
                                     "Le salon reste visible.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["cover_photo"].label = "Photo de couverture"


class SalonHoursForm(WeeklyHoursMixin, forms.Form):
    def __init__(self, *args, salon, **kwargs):
        super().__init__(*args, **kwargs)
        rows = list(salon.opening_hours.all())
        self.add_hours_fields(hours_by_day(rows))
        # La grille n'a qu'une plage par jour : une pause de midi enregistrée serait fusionnée
        self.has_breaks = len(rows) > len({h.weekday for h in rows})

    def clean(self):
        cleaned = super().clean()
        self.clean_weekly_hours(cleaned)
        return cleaned


class ServiceForm(forms.ModelForm):
    class Meta:
        model = Service
        fields = ["name", "category", "price", "duration_minutes", "buffer_minutes", "description",
                  "available_at_home", "is_active"]
        labels = {
            "name": "Nom de la prestation", "category": "Catégorie", "price": "Prix",
            "duration_minutes": "Durée (minutes)", "buffer_minutes": "Marge après (minutes)",
            "available_at_home": "Aussi à domicile", "is_active": "Proposée à la réservation",
        }
        help_texts = {
            "buffer_minutes": "Temps de battement ajouté dans l'agenda (nettoyage, retard…).",
            "is_active": "Décochez pour la retirer temporairement sans la supprimer.",
        }
        widgets = {
            "description": forms.Textarea(attrs={"rows": 2}),
            "price": forms.NumberInput(attrs={"min": 0, "step": 50}),
            "duration_minutes": forms.NumberInput(attrs={"min": 5, "step": 5}),
            "buffer_minutes": forms.NumberInput(attrs={"min": 0, "step": 5}),
        }

    def __init__(self, *args, salon, **kwargs):
        super().__init__(*args, **kwargs)
        self.salon = salon
        self.instance.salon = salon
        currency = getattr(settings, "BOOKMYCOIFF_CURRENCY", "")
        if currency:
            self.fields["price"].label = f"Prix ({currency})"
        if not salon.offers_home_service:
            del self.fields["available_at_home"]

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        others = self.salon.services.filter(name__iexact=name).exclude(pk=self.instance.pk)
        if others.exists():
            raise forms.ValidationError("Vous avez déjà une prestation avec ce nom.")
        return name


class ProfessionalForm(WeeklyHoursMixin, forms.ModelForm):
    custom_hours = forms.BooleanField(
        label="Horaires différents de ceux du salon", required=False,
        help_text="Sinon, il travaille aux horaires d'ouverture du salon.",
    )

    class Meta:
        model = Professional
        fields = ["display_name", "photo", "bio", "years_of_experience", "services",
                  "is_active", "is_accepting_bookings"]
        labels = {
            "display_name": "Nom affiché", "bio": "Présentation", "years_of_experience": "Années d'expérience",
            "services": "Prestations réalisées", "is_active": "Fait partie de l'équipe",
            "is_accepting_bookings": "Réservable en ligne",
        }
        help_texts = {
            "services": "Aucune case cochée = il réalise toutes les prestations du salon.",
            "is_active": "Décochez s'il a quitté le salon : ses anciens rendez-vous restent dans l'historique.",
        }
        widgets = {
            "bio": forms.Textarea(attrs={"rows": 2}),
            "services": forms.CheckboxSelectMultiple,
            "photo": forms.ClearableFileInput(attrs={"accept": "image/*"}),
            "years_of_experience": forms.NumberInput(attrs={"min": 0, "max": 60}),
        }

    hours_required = False

    def __init__(self, *args, salon, **kwargs):
        super().__init__(*args, **kwargs)
        self.salon = salon
        self.instance.salon = salon
        self.fields["services"].queryset = salon.services.order_by("category", "name")
        self.fields["services"].label_from_instance = lambda service: service.name
        own = list(self.instance.working_hours.all()) if self.instance.pk else []
        self.fields["custom_hours"].initial = bool(own)
        self.add_hours_fields(hours_by_day(own or salon.opening_hours.all()))

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("custom_hours"):
            self.clean_weekly_hours(cleaned)
            if not self.weekly_hours and not self.errors:
                self.add_error("custom_hours", "Indiquez au moins un jour de travail.")
        else:
            # Grille ignorée : on ne la valide pas
            for name in list(self.errors):
                if name.startswith("day"):
                    del self.errors[name]
            self.weekly_hours = []
        return cleaned

    def save(self, commit=True):
        pro = super().save(commit=commit)
        if commit:
            pro.working_hours.all().delete()
            pro.working_hours.bulk_create(
                pro.working_hours.model(professional=pro, weekday=d, start_time=s, end_time=e)
                for d, s, e in self.weekly_hours
            )
        return pro


class AbsenceForm(forms.Form):
    """Absence, fermeture ou ouverture exceptionnelle, pour un coiffeur ou tout le salon."""

    ALL = "all"

    who = forms.ChoiceField(label="Pour")
    kind = forms.ChoiceField(label="Type", choices=[
        (AvailabilityOverride.Kind.CLOSED, "Fermé / absent"),
        (AvailabilityOverride.Kind.OPEN, "Ouverture exceptionnelle"),
    ], initial=AvailabilityOverride.Kind.CLOSED)
    date_from = forms.DateField(label="Du", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    date_to = forms.DateField(label="Au", required=False, help_text="Laisser vide pour un seul jour.",
                              widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    all_day = forms.BooleanField(label="Toute la journée", required=False, initial=True)
    start_time = forms.TimeField(label="De", required=False,
                                 widget=forms.TimeInput(attrs={"type": "time"}, format="%H:%M"))
    end_time = forms.TimeField(label="À", required=False,
                               widget=forms.TimeInput(attrs={"type": "time"}, format="%H:%M"))
    reason = forms.CharField(label="Motif", max_length=200, required=False,
                             widget=forms.TextInput(attrs={"placeholder": "Congés, formation, jour férié…"}))

    def __init__(self, *args, salon, **kwargs):
        super().__init__(*args, **kwargs)
        self.salon = salon
        self.pros = list(salon.professionals.filter(is_active=True))
        self.fields["who"].choices = [(self.ALL, "Tout le salon")] + [(str(p.pk), p.display_name) for p in self.pros]
        self.fields["date_from"].initial = local_now().date()

    def clean(self):
        cleaned = super().clean()
        today = local_now().date()
        start_day, end_day = cleaned.get("date_from"), cleaned.get("date_to") or cleaned.get("date_from")
        if start_day:
            if start_day < today:
                self.add_error("date_from", "Choisissez une date à partir d'aujourd'hui.")
            elif end_day < start_day:
                self.add_error("date_to", "La date de fin doit être après la date de début.")
            elif (end_day - start_day).days >= MAX_ABSENCE_DAYS:
                self.add_error("date_to", f"{MAX_ABSENCE_DAYS} jours maximum à la fois.")
        cleaned["date_to"] = end_day

        if cleaned.get("kind") == AvailabilityOverride.Kind.OPEN:
            cleaned["all_day"] = False
        if cleaned.get("all_day"):
            cleaned["start_time"] = cleaned["end_time"] = None
        else:
            start, end = cleaned.get("start_time"), cleaned.get("end_time")
            if not start or not end:
                self.add_error("start_time", "Indiquez les heures, ou cochez « Toute la journée ».")
            elif end <= start:
                self.add_error("end_time", "L'heure de fin doit être après l'heure de début.")
        if not self.pros:
            raise forms.ValidationError("Ajoutez d'abord un coiffeur dans l'onglet Équipe.")
        return cleaned

    def targets(self):
        who = self.cleaned_data["who"]
        return self.pros if who == self.ALL else [p for p in self.pros if str(p.pk) == who]

    def days(self):
        day, last = self.cleaned_data["date_from"], self.cleaned_data["date_to"]
        while day <= last:
            yield day
            day += timedelta(days=1)

    def save(self):
        data = self.cleaned_data
        return AvailabilityOverride.objects.bulk_create(
            AvailabilityOverride(professional=pro, date=day, kind=data["kind"], start_time=data["start_time"],
                                 end_time=data["end_time"], reason=data["reason"].strip())
            for pro in self.targets() for day in self.days()
        )
