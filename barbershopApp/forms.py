from datetime import time

from django import forms
from django.contrib.auth import get_user_model, password_validation
from django.contrib.auth.forms import AuthenticationForm
from django.utils.text import slugify

from .models import CustomerProfile, Message, OpeningHours, Professional, Review, Salon, Service, Weekday

User = get_user_model()


class LoginForm(AuthenticationForm):

    username = forms.CharField(label="E-mail ou identifiant", max_length=254,
                               widget=forms.TextInput(attrs={"autofocus": True, "autocomplete": "username", "autocapitalize": "none"}))
    error_messages = {
        **AuthenticationForm.error_messages,
        "invalid_login": "E-mail (ou identifiant) ou mot de passe incorrect.",
        "inactive": "Ce compte est désactivé.",
    }

    def clean_username(self):
        return self.cleaned_data["username"].strip()


class OwnerSignupForm(forms.Form):

    first_name = forms.CharField(label="Prénom", max_length=150, widget=forms.TextInput(attrs={"autocomplete": "given-name"}))
    last_name = forms.CharField(label="Nom", max_length=150, widget=forms.TextInput(attrs={"autocomplete": "family-name"}))
    email = forms.EmailField(label="E-mail", widget=forms.EmailInput(attrs={"autocomplete": "email"}))
    password1 = forms.CharField(label="Mot de passe", widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))
    password2 = forms.CharField(label="Confirmez le mot de passe", widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(username__iexact=email).exists() or User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("Un compte existe déjà avec cet e-mail. Connectez-vous pour ajouter votre salon.")
        return email

    def clean(self):
        cleaned = super().clean()
        p1, p2 = cleaned.get("password1"), cleaned.get("password2")
        if p1 and p2 and p1 != p2:
            self.add_error("password2", "Les deux mots de passe ne correspondent pas.")
        elif p1:
            user = User(username=cleaned.get("email", ""), email=cleaned.get("email", ""),
                        first_name=cleaned.get("first_name", ""), last_name=cleaned.get("last_name", ""))
            try:
                password_validation.validate_password(p1, user)
            except forms.ValidationError as error:
                self.add_error("password1", error)
        return cleaned

    def save(self):
        data = self.cleaned_data
        return User.objects.create_user(
            username=data["email"], email=data["email"], password=data["password1"],
            first_name=data["first_name"], last_name=data["last_name"],
        )

DEFAULT_START, DEFAULT_END = time(8), time(20)


class WeeklyHoursMixin:

    hours_required = True

    def add_hours_fields(self, initial=None):
        for day in Weekday:
            if initial is None:
                is_open, start, end = day != Weekday.SUNDAY, DEFAULT_START, DEFAULT_END
            else:
                is_open = day.value in initial
                start, end = initial.get(day.value, (DEFAULT_START, DEFAULT_END))
            self.fields[f"day{day.value}_open"] = forms.BooleanField(label=day.label, required=False, initial=is_open)
            self.fields[f"day{day.value}_start"] = forms.TimeField(
                required=False, initial=start, widget=forms.TimeInput(attrs={"type": "time"}, format="%H:%M"))
            self.fields[f"day{day.value}_end"] = forms.TimeField(
                required=False, initial=end, widget=forms.TimeInput(attrs={"type": "time"}, format="%H:%M"))

    def hours_rows(self):
        return [
            {"label": day.label, "open": self[f"day{day.value}_open"],
             "start": self[f"day{day.value}_start"], "end": self[f"day{day.value}_end"]}
            for day in Weekday
        ]

    def clean_weekly_hours(self, cleaned):
        self.weekly_hours = []
        for day in Weekday:
            if not cleaned.get(f"day{day.value}_open"):
                continue
            start, end = cleaned.get(f"day{day.value}_start"), cleaned.get(f"day{day.value}_end")
            if not start or not end:
                self.add_error(f"day{day.value}_start", f"{day.label} : indiquez l'heure de début et de fin.")
            elif end <= start:
                self.add_error(f"day{day.value}_end", f"{day.label} : la fin doit être après le début.")
            else:
                self.weekly_hours.append((day.value, start, end))
        if self.hours_required and not self.weekly_hours and not self.errors:
            raise forms.ValidationError("Indiquez au moins un jour d'ouverture.")


def hours_by_day(rows):
    result = {}
    for h in rows:
        start, end = result.get(h.weekday, (h.start_time, h.end_time))
        result[h.weekday] = (min(start, h.start_time), max(end, h.end_time))
    return result


class SalonForm(WeeklyHoursMixin, forms.ModelForm):

    owner_is_pro = forms.BooleanField(
        label="Je coiffe aussi dans ce salon", required=False, initial=True,
        help_text="Crée votre profil de coiffeur pour que les clients puissent réserver avec vous.",
    )
    service_name = forms.CharField(
        label="Nom de la prestation", max_length=120,
        widget=forms.TextInput(attrs={"placeholder": "Ex. Coupe homme"}),
        error_messages={"required": "Ajoutez au moins une prestation."},
    )
    service_category = forms.ChoiceField(label="Catégorie", choices=Service.Category.choices, initial=Service.Category.HAIRCUT)
    service_price = forms.DecimalField(
        label="Prix (FCFA)", min_value=0, max_digits=10, decimal_places=2,
        widget=forms.NumberInput(attrs={"min": 0, "step": 50, "placeholder": "2000"}),
        error_messages={"required": "Indiquez le prix."},
    )
    service_duration = forms.IntegerField(
        label="Durée (minutes)", min_value=5, max_value=600,
        widget=forms.NumberInput(attrs={"min": 5, "step": 5, "placeholder": "30"}),
        error_messages={"required": "Indiquez la durée."},
    )

    class Meta:
        model = Salon
        fields = [
            "name", "description", "cover_photo", "phone", "whatsapp", "email",
            "address", "city", "latitude", "longitude", "workstation_count", "offers_home_service",
        ]
        labels = {
            "name": "Nom du salon", "description": "Présentation", "phone": "Téléphone",
            "whatsapp": "WhatsApp", "email": "E-mail du salon", "address": "Adresse",
            "city": "Ville", "workstation_count": "Nombre de postes",
            "offers_home_service": "Je me déplace aussi à domicile",
        }
        widgets = {
            "description": forms.Textarea(attrs={"rows": 3, "placeholder": "Spécialités, ambiance, ce qui vous distingue…"}),
            "latitude": forms.HiddenInput(),
            "longitude": forms.HiddenInput(),
            "phone": forms.TextInput(attrs={"type": "tel", "autocomplete": "tel", "placeholder": "+228 90 00 00 00"}),
            "whatsapp": forms.TextInput(attrs={"type": "tel", "placeholder": "Si différent du téléphone"}),
            "address": forms.TextInput(attrs={"placeholder": "Rue, quartier, repère"}),
            "cover_photo": forms.ClearableFileInput(attrs={"accept": "image/*"}),
            "workstation_count": forms.NumberInput(attrs={"min": 1, "max": 50}),
        }
        error_messages = {
            "latitude": {"required": "Placez votre salon sur la carte."},
            "longitude": {"required": "Placez votre salon sur la carte."},
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["city"].initial = "Lomé"
        self.fields["cover_photo"].label = "Photo de couverture"
        self.fields["cover_photo"].help_text = "La photo affichée sur votre carte dans les résultats."
        self.add_hours_fields()

    def clean(self):
        cleaned = super().clean()
        self.clean_weekly_hours(cleaned)
        return cleaned

    def save(self, owner):
        salon = super().save(commit=False)
        salon.owner = owner
        salon.slug = unique_salon_slug(salon.name)
        salon.is_published = True
        salon.save()
        OpeningHours.objects.bulk_create(
            OpeningHours(salon=salon, weekday=day, start_time=start, end_time=end)
            for day, start, end in self.weekly_hours
        )
        Service.objects.create(
            salon=salon, name=self.cleaned_data["service_name"].strip(),
            category=self.cleaned_data["service_category"],
            price=self.cleaned_data["service_price"],
            duration_minutes=self.cleaned_data["service_duration"],
            available_at_home=salon.offers_home_service,
        )
        if self.cleaned_data.get("owner_is_pro") and not hasattr(owner, "professional_profile"):
            Professional.objects.create(salon=salon, user=owner, display_name=owner.first_name or salon.name)
        return salon


def unique_salon_slug(name):
    base = slugify(name)[:40] or "salon"
    slug, n = base, 2
    while Salon.objects.filter(slug=slug).exists():
        slug, n = f"{base}-{n}", n + 1
    return slug


def _clean_phone(value):
    import re

    if len(re.sub(r"\D", "", value)) < 8:
        raise forms.ValidationError("Numéro de téléphone incomplet.")
    return value.strip()


class BookingContactForm(forms.Form):
    client_name = forms.CharField(label="Votre nom", max_length=120,
                                  widget=forms.TextInput(attrs={"autocomplete": "name"}))
    client_phone = forms.CharField(
        label="Téléphone", max_length=30,
        help_text="Avec votre code, il permet de retrouver ou d'annuler la réservation.",
        widget=forms.TextInput(attrs={"type": "tel", "autocomplete": "tel", "placeholder": "+228 90 00 00 00"}),
    )
    client_email = forms.EmailField(label="E-mail", required=False,
                                    widget=forms.EmailInput(attrs={"autocomplete": "email"}))
    note = forms.CharField(label="Message pour le salon", max_length=300, required=False,
                           widget=forms.Textarea(attrs={"rows": 2, "placeholder": "Ex. : coupe courte sur les côtés"}))

    def clean_client_phone(self):
        return _clean_phone(self.cleaned_data["client_phone"])


class CustomerSignupForm(OwnerSignupForm):
    phone = forms.CharField(
        label="Téléphone", max_length=30,
        help_text="Pour que le salon puisse vous joindre. Il préremplit vos réservations.",
        widget=forms.TextInput(attrs={"type": "tel", "autocomplete": "tel", "placeholder": "+228 90 00 00 00"}),
    )
    field_order = ["first_name", "last_name", "email", "phone", "password1", "password2"]

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(username__iexact=email).exists() or User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("Un compte existe déjà avec cet e-mail. Connectez-vous.")
        return email

    def clean_phone(self):
        return _clean_phone(self.cleaned_data["phone"])

    def save(self):
        user = super().save()
        CustomerProfile.objects.create(user=user, phone=self.cleaned_data["phone"])
        return user


class BookingLookupForm(forms.Form):
    code = forms.CharField(label="Code de réservation", max_length=12,
                           widget=forms.TextInput(attrs={"autocapitalize": "characters", "autocomplete": "off",
                                                         "placeholder": "Ex. : K7M2QX"}))
    phone = forms.CharField(label="Téléphone utilisé pour réserver", max_length=30,
                            widget=forms.TextInput(attrs={"type": "tel", "autocomplete": "tel"}))

    def clean_phone(self):
        return _clean_phone(self.cleaned_data["phone"])



class ChatMessageForm(forms.ModelForm):
    body = forms.CharField(
        label="Votre message",
        max_length=2000,
        widget=forms.Textarea(attrs={
            "rows": 3,
            "placeholder": "Écrivez votre message au salon…",
            "class": "chat-textarea",
        }),
    )

    class Meta:
        model = Message
        fields = ["body"]


class ReviewForm(forms.ModelForm):
    def __init__(self, *args, booking=None, **kwargs):
        super().__init__(*args, **kwargs)
        if booking is not None and not booking.professional_id:
            self.fields.pop("professional_rating", None)

    class Meta:
        model = Review
        fields = ["salon_rating", "professional_rating", "comment"]
        labels = {
            "salon_rating": "Note du salon (1 à 5)",
            "professional_rating": "Note du professionnel (facultatif)",
            "comment": "Votre commentaire (facultatif)",
        }
        widgets = {
            "salon_rating": forms.Select(choices=[(n, f"{n}/5") for n in range(1, 6)]),
            "professional_rating": forms.Select(
                choices=[("", "Non noté")] + [(n, f"{n}/5") for n in range(1, 6)]
            ),
            "comment": forms.Textarea(attrs={"rows": 4, "maxlength": 1000}),
        }
