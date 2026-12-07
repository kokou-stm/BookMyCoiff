from datetime import date, time

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import Client, TestCase
from rest_framework.test import APITestCase

from .models import AvailabilityOverride, Booking, OpeningHours, Professional, Salon, Service, WorkingHours

MONDAY = date(2026, 11, 23)


class AvailabilityTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        owner = get_user_model().objects.create_user("gerant")
        cls.salon = Salon.objects.create(
            owner=owner, name="Salon Test", slug="salon-test", phone="000",
            address="1 rue X", city="Lomé", latitude=6.13, longitude=1.22,
        )
        OpeningHours.objects.create(salon=cls.salon, weekday=0, start_time=time(9), end_time=time(12))
        OpeningHours.objects.create(salon=cls.salon, weekday=0, start_time=time(14), end_time=time(19))
        cls.pro = Professional.objects.create(salon=cls.salon, display_name="Koffi")

    def test_falls_back_to_salon_hours(self):
        self.assertEqual(
            self.pro.availability_for(MONDAY),
            [(time(9), time(12)), (time(14), time(19))],
        )

    def test_closed_on_day_without_hours(self):
        self.assertEqual(self.pro.availability_for(date(2026, 11, 24)), [])

    def test_own_working_hours_replace_salon_hours(self):
        WorkingHours.objects.create(professional=self.pro, weekday=0, start_time=time(10), end_time=time(16))
        self.assertEqual(self.pro.availability_for(MONDAY), [(time(10), time(16))])

    def test_morning_adjustments(self):
        AvailabilityOverride.objects.create(
            professional=self.pro, date=MONDAY, kind="open", start_time=time(12), end_time=time(14)
        )
        AvailabilityOverride.objects.create(
            professional=self.pro, date=MONDAY, kind="closed", start_time=time(16), end_time=time(17)
        )
        self.assertEqual(
            self.pro.availability_for(MONDAY),
            [(time(9), time(16)), (time(17), time(19))],
        )

    def test_full_day_closed(self):
        AvailabilityOverride.objects.create(professional=self.pro, date=MONDAY, kind="closed")
        self.assertEqual(self.pro.availability_for(MONDAY), [])

    def test_flags_disable_bookings(self):
        self.pro.is_accepting_bookings = False
        self.assertEqual(self.pro.availability_for(MONDAY), [])
        self.pro.is_accepting_bookings = True
        self.salon.is_accepting_bookings = False
        self.assertEqual(self.pro.availability_for(MONDAY), [])

    def test_db_rejects_invalid_override(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            AvailabilityOverride.objects.create(professional=self.pro, date=MONDAY, kind="open")
        with self.assertRaises(IntegrityError), transaction.atomic():
            AvailabilityOverride.objects.create(
                professional=self.pro, date=MONDAY, kind="closed", start_time=time(15), end_time=time(14)
            )


def make_salon(owner, slug, lat=6.13, lng=1.22, published=True):
    return Salon.objects.create(
        owner=owner, name=slug.title(), slug=slug, phone="000", address="rue",
        city="Lomé", latitude=lat, longitude=lng, is_published=published,
    )


class PublicApiTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        owner = get_user_model().objects.create_user("gerant")
        cls.near = make_salon(owner, "proche", 6.13, 1.22)
        cls.far = make_salon(owner, "loin", 6.30, 1.40)
        make_salon(owner, "cache", published=False)
        OpeningHours.objects.create(salon=cls.near, weekday=0, start_time=time(9), end_time=time(12))
        Service.objects.create(salon=cls.near, name="Coupe", price=2000, duration_minutes=30)
        cls.pro = Professional.objects.create(salon=cls.near, display_name="Koffi")

    def test_list_only_published_sorted_by_distance(self):
        r = self.client.get("/api/salons/", {"lat": 6.13, "lng": 1.22})
        self.assertEqual(r.status_code, 200)
        self.assertEqual([s["slug"] for s in r.data["results"]], ["proche", "loin"])
        self.assertEqual(r.data["results"][0]["distance_km"], 0)

    def test_radius_filter(self):
        r = self.client.get("/api/salons/", {"lat": 6.13, "lng": 1.22, "radius_km": 5})
        self.assertEqual([s["slug"] for s in r.data["results"]], ["proche"])

    def test_detail(self):
        r = self.client.get("/api/salons/proche/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["services"][0]["blocked_minutes"], 30)
        self.assertEqual(r.data["professionals"][0]["display_name"], "Koffi")
        self.assertEqual(self.client.get("/api/salons/cache/").status_code, 404)

    def test_availability(self):
        r = self.client.get(f"/api/professionals/{self.pro.id}/availability/", {"date": "2026-11-23", "days": 2})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["days"][0]["ranges"], [{"start": "09:00", "end": "12:00"}])
        self.assertEqual(r.data["days"][1]["ranges"], [])
        bad = self.client.get(f"/api/professionals/{self.pro.id}/availability/", {"days": 99})
        self.assertEqual(bad.status_code, 400)


class ManageApiTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.owner = User.objects.create_user("gerant")
        cls.other = User.objects.create_user("autre")
        cls.barber = User.objects.create_user("barbier")
        cls.salon = make_salon(cls.owner, "mon-salon")
        cls.other_salon = make_salon(cls.other, "autre-salon")
        cls.pro = Professional.objects.create(salon=cls.salon, display_name="Koffi", user=cls.barber)
        cls.other_service = Service.objects.create(
            salon=cls.other_salon, name="Coupe", price=1000, duration_minutes=20
        )

    def test_requires_login(self):
        self.assertEqual(self.client.get("/api/manage/salons/").status_code, 403)

    def test_create_salon_sets_owner_and_ignores_platform_fields(self):
        self.client.force_authenticate(self.other)
        r = self.client.post("/api/manage/salons/", {
            "name": "Neuf", "slug": "neuf", "phone": "1", "address": "a", "city": "Lomé",
            "latitude": "6.1", "longitude": "1.2", "is_published": False, "base_rating": "5.0",
        })
        self.assertEqual(r.status_code, 201, r.data)
        salon = Salon.objects.get(slug="neuf")
        self.assertEqual(salon.owner, self.other)
        self.assertTrue(salon.is_published)
        self.assertIsNone(salon.base_rating)

    def test_owner_sees_only_own_salons(self):
        self.client.force_authenticate(self.owner)
        r = self.client.get("/api/manage/salons/")
        self.assertEqual([s["slug"] for s in r.data["results"]], ["mon-salon"])

    def test_cannot_add_service_to_someone_else_salon(self):
        self.client.force_authenticate(self.owner)
        r = self.client.post("/api/manage/services/", {
            "salon": self.other_salon.id, "name": "X", "price": 10, "duration_minutes": 15,
        })
        self.assertEqual(r.status_code, 400)

    def test_home_service_rule_applied(self):
        self.client.force_authenticate(self.owner)
        r = self.client.post("/api/manage/services/", {
            "salon": self.salon.id, "name": "Domicile", "price": 10, "duration_minutes": 15,
            "available_at_home": True,
        })
        self.assertEqual(r.status_code, 400)
        self.assertIn("available_at_home", r.data)

    def test_professional_services_must_belong_to_salon(self):
        self.client.force_authenticate(self.owner)
        r = self.client.patch(
            f"/api/manage/professionals/{self.pro.id}/", {"services": [self.other_service.id]}, format="json"
        )
        self.assertEqual(r.status_code, 400)

    def test_barber_manages_own_profile_but_cannot_delete(self):
        self.client.force_authenticate(self.barber)
        r = self.client.post(f"/api/manage/professionals/{self.pro.id}/toggle_bookings/")
        self.assertEqual(r.data, {"is_accepting_bookings": False})
        r = self.client.patch(f"/api/manage/professionals/{self.pro.id}/", {"bio": "Expert dégradés", "is_active": False})
        self.assertEqual(r.status_code, 200)
        self.pro.refresh_from_db()
        self.assertEqual(self.pro.bio, "Expert dégradés")
        self.assertTrue(self.pro.is_active)
        self.assertEqual(self.client.delete(f"/api/manage/professionals/{self.pro.id}/").status_code, 403)

    def test_barber_sets_morning_override(self):
        self.client.force_authenticate(self.barber)
        r = self.client.post("/api/manage/overrides/", {
            "professional": self.pro.id, "date": "2026-11-23", "kind": "closed", "reason": "malade",
        })
        self.assertEqual(r.status_code, 201, r.data)
        r = self.client.post("/api/manage/overrides/", {
            "professional": self.pro.id, "date": "2026-11-23", "kind": "open",
        })
        self.assertEqual(r.status_code, 400)

    def test_stranger_cannot_touch_professional(self):
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.get(f"/api/manage/professionals/{self.pro.id}/").status_code, 404)
        r = self.client.post("/api/manage/overrides/", {
            "professional": self.pro.id, "date": "2026-11-23", "kind": "closed",
        })
        self.assertEqual(r.status_code, 400)


class HomePageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        owner = get_user_model().objects.create_user("gerant")
        cls.salon = make_salon(owner, "tresses-ama")
        Service.objects.create(salon=cls.salon, name="Nattes", category="braids", price=5000, duration_minutes=90)
        make_salon(owner, "coupe-yao", 6.2, 1.3)
        make_salon(owner, "invisible", published=False)

    def test_lists_published_salons(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Tresses-Ama")
        self.assertContains(r, "Coupe-Yao")
        self.assertNotContains(r, "Invisible")
        self.assertContains(r, "À partir de")

    def test_category_filter(self):
        r = self.client.get("/", {"service_category": "braids"})
        self.assertContains(r, "Tresses-Ama")
        self.assertNotContains(r, "Coupe-Yao")

    def test_geolocation_sorts_and_bad_coordinates_are_ignored(self):
        r = self.client.get("/", {"lat": 6.2, "lng": 1.3})
        self.assertEqual([s.slug for s in r.context["page"].object_list], ["coupe-yao", "tresses-ama"])
        self.assertContains(r, " km")
        r = self.client.get("/", {"lat": "abc", "lng": "1"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context["page"].paginator.count, 2)

    def test_what_and_where_search(self):
        r = self.client.get("/", {"search": "natt"})
        self.assertEqual([s.slug for s in r.context["page"].object_list], ["tresses-ama"])
        r = self.client.get("/", {"where": "lom"})
        self.assertEqual(r.context["page"].paginator.count, 2)
        r = self.client.get("/", {"where": "Paris"})
        self.assertEqual(r.context["page"].paginator.count, 0)

    def test_service_tiles_toggle_filter(self):
        r = self.client.get("/", {"service_category": "braids", "where": "lom"})
        tiles = {t["key"]: t for t in r.context["service_tiles"]}
        self.assertTrue(tiles["braids"]["active"])
        self.assertNotIn("service_category", tiles["braids"]["url"])
        self.assertIn("where=lom", tiles["braids"]["url"])
        self.assertIn("service_category=beard", tiles["beard"]["url"])

    def test_quick_filters(self):
        Salon.objects.filter(slug="tresses-ama").update(base_rating=4.5)
        Salon.objects.filter(slug="coupe-yao").update(base_rating=3.5, is_accepting_bookings=False)
        r = self.client.get("/", {"min_rating": 4})
        self.assertEqual([s.slug for s in r.context["page"].object_list], ["tresses-ama"])
        r = self.client.get("/", {"open": "true"})
        self.assertEqual([s.slug for s in r.context["page"].object_list], ["tresses-ama"])
        r = self.client.get("/", {"min_rating": "x"})
        self.assertEqual(r.context["page"].paginator.count, 2)
        self.assertContains(r, 'name="min_rating"')

    def test_active_filters_count(self):
        r = self.client.get("/", {"service_category": "braids", "open": "true", "search": "x"})
        self.assertEqual(r.context["active_filters"], 2)
        self.assertContains(r, 'class="filters-count">2<')


class CoverPhotoTests(TestCase):
    def test_cover_photo_wins_over_gallery_and_falls_back(self):
        owner = get_user_model().objects.create_user("gerant")
        salon = make_salon(owner, "cover")
        self.assertIsNone(salon.cover_image)
        salon.photos.create(image="salons/cadre.jpg", kind="setting")
        salon.photos.create(image="salons/coupe.jpg", kind="work", position=0)
        self.assertEqual(Salon.objects.get(pk=salon.pk).cover_image.name, "salons/cadre.jpg")
        salon.cover_photo = "salons/covers/facade.jpg"
        salon.save()
        self.assertEqual(Salon.objects.get(pk=salon.pk).cover_image.name, "salons/covers/facade.jpg")
        r = self.client.get("/")
        self.assertContains(r, "/media/salons/covers/facade.jpg")
        r = self.client.get("/api/salons/cover/")
        self.assertTrue(r.data["cover_photo"].endswith("/media/salons/covers/facade.jpg"))


class SalonRegisterTests(TestCase):
    URL = "/inscrire-mon-salon/"

    def salon_data(self, **extra):
        data = {
            "name": "Coupe Royale", "phone": "+228 90 11 22 33", "address": "5 rue des Palmiers",
            "city": "Lomé", "latitude": "6.130000", "longitude": "1.220000", "workstation_count": "2",
            "service_name": "Coupe homme", "service_category": "haircut", "service_price": "2000", "service_duration": "30",
            "owner_is_pro": "on",
            "day0_open": "on", "day0_start": "09:00", "day0_end": "18:00",
        }
        data.update(extra)
        return data

    def account_data(self, **extra):
        data = {
            "account-first_name": "Kossi", "account-last_name": "Mensah", "account-email": "Kossi@Example.com",
            "account-password1": "coupe-royale-2026", "account-password2": "coupe-royale-2026",
        }
        data.update(extra)
        return data

    def test_requires_first_service(self):
        data = {**self.salon_data(), **self.account_data()}
        data.pop("service_name")
        self.assertContains(self.client.post(self.URL, data), "Ajoutez au moins une prestation.")
        self.assertFalse(Salon.objects.filter(name="Coupe Royale").exists())

    def test_first_service_is_created(self):
        self.client.post(self.URL, {**self.salon_data(), **self.account_data()})
        service = Salon.objects.get(name="Coupe Royale").services.get()
        self.assertEqual((service.name, service.price, service.duration_minutes), ("Coupe homme", 2000, 30))

    def test_page_is_public(self):
        response = self.client.get(self.URL)
        self.assertContains(response, "Votre compte")
        self.assertContains(response, "Horaires d'ouverture")

    def test_new_owner_creates_account_and_salon(self):
        response = self.client.post(self.URL, {**self.salon_data(), **self.account_data()})
        self.assertRedirects(response, "/mes-salons/")

        user = get_user_model().objects.get(username="kossi@example.com")
        self.assertTrue(user.check_password("coupe-royale-2026"))
        salon = Salon.objects.get(owner=user)
        self.assertEqual(salon.slug, "coupe-royale")
        self.assertTrue(salon.is_published)
        self.assertEqual(list(salon.opening_hours.values_list("weekday", "start_time", "end_time")),
                         [(0, time(9), time(18))])
        self.assertEqual(salon.professionals.get().user, user)
        self.assertContains(self.client.get("/mes-salons/"), "Publié")

    def test_double_submit_does_not_duplicate_or_fail(self):
        data = {**self.salon_data(), **self.account_data()}
        self.client.post(self.URL, data)
        second = Client().post(self.URL, data, follow=True)
        self.assertRedirects(second, "/mes-salons/")
        self.assertContains(second, "est en ligne")
        self.assertEqual(Salon.objects.count(), 1)
        self.assertEqual(get_user_model().objects.count(), 1)

    def test_existing_account_with_right_password_adds_salon(self):
        self.client.post(self.URL, {**self.salon_data(), **self.account_data()})
        response = Client().post(self.URL, {**self.salon_data(name="Coupe Royale 2"), **self.account_data()})
        self.assertRedirects(response, "/mes-salons/")
        self.assertEqual(Salon.objects.filter(owner__username="kossi@example.com").count(), 2)

    def test_existing_account_with_wrong_password_is_refused(self):
        self.client.post(self.URL, {**self.salon_data(), **self.account_data()})
        response = Client().post(self.URL, {**self.salon_data(name="Autre"), **self.account_data(
            **{"account-password1": "pas-le-bon-1234", "account-password2": "pas-le-bon-1234"})})
        self.assertContains(response, "Un compte existe déjà")
        self.assertEqual(Salon.objects.count(), 1)

    def test_logged_in_owner_skips_account(self):
        owner = get_user_model().objects.create_user("gerant", password="x")
        Salon.objects.create(owner=owner, name="Coupe Royale", slug="coupe-royale", phone="0",
                             address="a", city="Lomé", latitude=6.1, longitude=1.2)
        self.client.force_login(owner)
        self.assertNotContains(self.client.get(self.URL), "Votre compte")

        response = self.client.post(self.URL, self.salon_data(owner_is_pro=""))
        self.assertRedirects(response, "/mes-salons/")
        salon = Salon.objects.exclude(slug="coupe-royale").get()
        self.assertEqual(salon.slug, "coupe-royale-2")
        self.assertEqual(salon.owner, owner)
        self.assertFalse(salon.professionals.exists())

    def test_errors_create_nothing(self):
        get_user_model().objects.create_user("kossi@example.com")
        data = {
            **self.salon_data(latitude="", longitude="", day0_end="08:00"),
            **self.account_data(**{"account-password2": "autre"}),
        }
        response = self.client.post(self.URL, data)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Placez votre salon sur la carte.")
        self.assertContains(response, "la fin doit être après le d")
        self.assertContains(response, "Un compte existe déjà")
        self.assertFalse(Salon.objects.exists())

    def test_requires_one_open_day(self):
        data = self.salon_data(day0_open="")
        self.client.force_login(get_user_model().objects.create_user("gerant"))
        self.assertContains(self.client.post(self.URL, data), "au moins un jour d")
        self.assertFalse(Salon.objects.exists())

    def test_login_with_email_and_my_salons_requires_login(self):
        self.assertRedirects(self.client.get("/mes-salons/"), "/connexion/?next=/mes-salons/")
        get_user_model().objects.create_user("kossi@example.com", password="coupe-royale-2026")
        response = self.client.post("/connexion/", {"username": "Kossi@example.com", "password": "coupe-royale-2026"})
        self.assertRedirects(response, "/mon-compte/", target_status_code=302)

    def test_home_links_to_register_page(self):
        self.assertContains(self.client.get("/"), 'href="/inscrire-mon-salon/"')


class BookingTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        from datetime import timedelta

        from django.utils import timezone

        cls.owner = get_user_model().objects.create_user("gerant-bk")
        cls.salon = Salon.objects.create(
            owner=cls.owner, name="Salon Résa", slug="salon-resa", phone="+228 90 00 00 00",
            address="1 rue X", city="Lomé", latitude=6.13, longitude=1.22, workstation_count=2,
        )
        for weekday in range(7):
            OpeningHours.objects.create(salon=cls.salon, weekday=weekday, start_time=time(9), end_time=time(12))
        cls.service = Service.objects.create(salon=cls.salon, name="Coupe", price=2500, duration_minutes=30)
        cls.koffi = Professional.objects.create(salon=cls.salon, display_name="Koffi")
        cls.yao = Professional.objects.create(salon=cls.salon, display_name="Yao")
        cls.day = timezone.localdate() + timedelta(days=1)

    def url(self, **params):
        from urllib.parse import urlencode

        return f"/salons/salon-resa/reserver/?{urlencode(params)}"

    def book(self, start="09:00", phone="+228 90 11 22 33", pro="any", client=None, email=""):
        return (client or self.client).post(self.url(), {
            "service": self.service.pk, "pro": pro, "date": self.day.isoformat(), "time": start,
            "client_name": "Ama", "client_phone": phone, "client_email": email,
        })

    def test_salon_owner_cannot_book(self):
        self.client.force_login(self.owner)
        self.assertRedirects(self.book(), "/mes-salons/")
        self.assertFalse(Booking.objects.exists())
        self.assertNotContains(self.client.get("/"), "data-can-book")

    def test_visitor_sees_booking_buttons(self):
        self.assertContains(self.client.get("/"), "data-can-book")

    def test_slots_every_15_minutes_within_opening_hours(self):
        from .booking import available_times

        times = available_times(self.salon, self.service, self.day)
        self.assertEqual(list(times)[0], 9 * 60)
        self.assertEqual(list(times)[-1], 11 * 60 + 30)
        self.assertEqual(len(times), 11)
        self.assertEqual({p.display_name for p in times[9 * 60]}, {"Koffi", "Yao"})

    def test_booking_blocks_the_pro_and_the_workstations(self):
        from .booking import available_times, create_booking

        create_booking(salon=self.salon, service=self.service, professional=self.koffi, day=self.day,
                       start=time(9), client_name="A", client_phone="90000001")
        times = available_times(self.salon, self.service, self.day)
        self.assertEqual([p.display_name for p in times[9 * 60]], ["Yao"])
        self.assertNotIn(9 * 60, available_times(self.salon, self.service, self.day, professional=self.koffi))

        create_booking(salon=self.salon, service=self.service, professional=None, day=self.day,
                       start=time(9), client_name="B", client_phone="90000002")
        times = available_times(self.salon, self.service, self.day)
        for minute in (9 * 60, 9 * 60 + 15):
            self.assertNotIn(minute, times)
        self.assertIn(9 * 60 + 30, times)

    def test_minimum_notice_today(self):
        from datetime import datetime

        from django.utils import timezone

        from .booking import available_times

        now = timezone.make_aware(datetime.combine(self.day, time(10, 5)))
        times = available_times(self.salon, self.service, self.day, now=now)
        self.assertEqual(list(times)[0], 10 * 60 + 45)

    def test_closed_salon_has_no_slots(self):
        from .booking import available_times

        self.salon.is_accepting_bookings = False
        self.salon.save()
        self.assertEqual(available_times(self.salon, self.service, self.day), {})

    def test_booking_page_steps(self):
        self.assertContains(self.client.get(self.url()), "Coupe")
        page = self.client.get(self.url(service=self.service.pk))
        self.assertContains(page, "Peu importe")
        page = self.client.get(self.url(service=self.service.pk, pro="any", date=self.day.isoformat()))
        self.assertContains(page, "09:00")
        page = self.client.get(self.url(service=self.service.pk, pro="any", date=self.day.isoformat(), time="09:00"))
        self.assertContains(page, "Confirmer la réservation")

    def test_book_without_account_and_get_a_code(self):
        from .models import Booking

        response = self.book()
        booking = Booking.objects.get()
        self.assertRedirects(response, f"/reservation/{booking.code}/?new=1")
        self.assertEqual(len(booking.code), 6)
        self.assertEqual((booking.start_time, booking.end_time), (time(9), time(9, 30)))
        self.assertEqual(booking.service_name, "Coupe")
        self.assertIsNotNone(booking.professional)

        page = self.client.get(f"/reservation/{booking.code}/?new=1")
        self.assertContains(page, "C'est réservé")
        self.assertContains(page, booking.code)
        self.assertContains(page, 'aria-label="QR code de la réservation"')
        lookup = self.client.get(f"/reservation/?code={booking.code}")
        self.assertContains(lookup, f'value="{booking.code}"')

    def test_code_alone_does_not_give_access(self):
        from django.test import Client

        from .models import Booking

        self.book()
        code = Booking.objects.get().code
        stranger = Client()
        self.assertRedirects(stranger.get(f"/reservation/{code}/"), f"/reservation/?code={code}")
        bad = stranger.post("/reservation/", {"code": code, "phone": "90 99 99 99"})
        self.assertContains(bad, "Aucune réservation ne correspond")
        ok = stranger.post("/reservation/", {"code": code.lower(), "phone": "90112233"})
        self.assertRedirects(ok, f"/reservation/{code}/")
        self.assertContains(stranger.get(f"/reservation/{code}/"), code)

    def test_cancel_frees_the_slot(self):
        from .booking import available_times
        from .models import Booking

        self.book(pro=self.koffi.pk)
        booking = Booking.objects.get()
        self.client.post(f"/reservation/{booking.code}/annuler/")
        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.CANCELLED_BY_CLIENT)
        self.assertIn(9 * 60, available_times(self.salon, self.service, self.day, professional=self.koffi))

    def test_slot_taken_meanwhile_is_refused(self):
        from .models import Booking

        self.book(pro=self.koffi.pk, phone="90000001")
        response = self.book(pro=self.koffi.pk, phone="90000002")
        self.assertContains(response, "plus disponible")
        self.assertEqual(Booking.objects.count(), 1)

    def test_limit_of_upcoming_bookings_per_phone(self):
        from .models import Booking

        for start in ("09:00", "10:00", "11:00"):
            self.book(start=start)
        response = self.book(start="11:30")
        self.assertContains(response, "déjà 3 réservations")
        self.assertEqual(Booking.objects.count(), 3)

    def test_invalid_phone_is_rejected(self):
        response = self.book(phone="123")
        self.assertContains(response, "Numéro de téléphone incomplet")

    def test_owner_sees_bookings(self):
        self.book()
        self.client.force_login(self.owner)
        self.assertContains(self.client.get("/mes-salons/"), "Ama")

    def test_move_booking_keeps_code_and_frees_old_slot(self):
        from .booking import available_times
        from .models import Booking

        self.book(pro=self.koffi.pk)
        booking = Booking.objects.get()
        move_url = f"/reservation/{booking.code}/deplacer/"
        self.assertContains(self.client.get(f"/reservation/{booking.code}/"), "Changer de jour ou d'heure")
        page = self.client.get(f"{move_url}?date={self.day.isoformat()}")
        self.assertContains(page, "09:30")
        self.assertContains(page, "09:15")

        response = self.client.post(move_url, {"date": self.day.isoformat(), "time": "10:15"})
        self.assertRedirects(response, f"/reservation/{booking.code}/")
        booking.refresh_from_db()
        self.assertEqual((booking.start_time, booking.end_time), (time(10, 15), time(10, 45)))
        self.assertEqual(booking.professional, self.koffi)
        self.assertEqual(booking.status, Booking.Status.CONFIRMED)
        koffi_times = available_times(self.salon, self.service, self.day, professional=self.koffi)
        self.assertIn(9 * 60, koffi_times)
        self.assertNotIn(10 * 60 + 15, koffi_times)

    def test_move_to_taken_slot_is_refused(self):
        from .models import Booking

        self.book(start="09:00", pro=self.koffi.pk, phone="90000001")
        mine = Booking.objects.get()
        other = self.book(start="10:00", pro=self.koffi.pk, phone="90000002", client=Client())
        self.assertEqual(other.status_code, 302)
        response = self.client.post(f"/reservation/{mine.code}/deplacer/",
                                    {"date": self.day.isoformat(), "time": "10:00"})
        self.assertContains(response, "plus disponible")
        mine.refresh_from_db()
        self.assertEqual(mine.start_time, time(9))

    def test_move_with_any_pro(self):
        from .models import Booking

        self.book(start="09:00", pro=self.koffi.pk, phone="90000001")
        mine = Booking.objects.get()
        self.book(start="10:00", pro=self.koffi.pk, phone="90000002", client=Client())
        self.client.post(f"/reservation/{mine.code}/deplacer/",
                         {"pro": "any", "date": self.day.isoformat(), "time": "10:00"})
        mine.refresh_from_db()
        self.assertEqual((mine.start_time, mine.professional), (time(10), self.yao))

    def test_cannot_move_without_access_or_after_cancel(self):
        from .models import Booking

        self.book()
        booking = Booking.objects.get()
        stranger = Client()
        self.assertRedirects(stranger.get(f"/reservation/{booking.code}/deplacer/"),
                             f"/reservation/?code={booking.code}")
        self.client.post(f"/reservation/{booking.code}/annuler/")
        response = self.client.get(f"/reservation/{booking.code}/deplacer/")
        self.assertRedirects(response, f"/reservation/{booking.code}/", fetch_redirect_response=False)

    def at(self, hour, minute=0):
        from datetime import datetime

        from django.utils import timezone

        return timezone.make_aware(datetime.combine(self.day, time(hour, minute)))

    def test_late_window(self):
        from .booking import can_report_late

        self.book(start="10:00")
        booking = Booking.objects.get()
        self.assertFalse(can_report_late(booking, now=self.at(6, 59)))
        self.assertTrue(can_report_late(booking, now=self.at(7)))
        self.assertTrue(can_report_late(booking, now=self.at(10, 30)))
        self.assertFalse(can_report_late(booking, now=self.at(10, 31)))
        booking.status = Booking.Status.CANCELLED_BY_CLIENT
        self.assertFalse(can_report_late(booking, now=self.at(9)))

    def test_report_late_shows_to_manager_and_emails_owner(self):
        from unittest import mock

        from django.core import mail

        self.owner.email = "gerant@example.com"
        self.owner.save()
        self.book(start="10:00")
        booking = Booking.objects.get()
        detail = f"/reservation/{booking.code}/"
        with mock.patch("barbershopApp.booking.local_now", return_value=self.at(9, 40)):
            self.assertContains(self.client.get(detail), "Vous allez être en retard")
            response = self.client.post(f"{detail}retard/", {"minutes": "10"})
            self.assertRedirects(response, detail, fetch_redirect_response=False)
            self.assertContains(self.client.get(detail), "Retard annoncé : environ 10 min")
            self.client.post(f"{detail}retard/", {"minutes": "45"})
        booking.refresh_from_db()
        self.assertEqual(booking.late_minutes, 10)
        late_mails = [m for m in mail.outbox if m.subject.startswith("Retard")]
        self.assertEqual(len(late_mails), 1)
        self.assertEqual(late_mails[0].to, ["gerant@example.com"])
        self.assertIn("~10 min", late_mails[0].subject)

        self.client.force_login(self.owner)
        page = self.client.get(f"/mes-salons/salon-resa/?date={self.day.isoformat()}")
        self.assertContains(page, "Retard annoncé : ~10 min")

    def test_late_refused_outside_window(self):
        self.book(start="10:00")
        booking = Booking.objects.get()
        self.assertNotContains(self.client.get(f"/reservation/{booking.code}/"), "Vous allez être en retard")
        self.client.post(f"/reservation/{booking.code}/retard/", {"minutes": "10"})
        booking.refresh_from_db()
        self.assertIsNone(booking.late_minutes)

    # --- Notifications par e-mail -----------------------------------------------------

    def mails_to(self, address):
        from django.core import mail

        return [m for m in mail.outbox if m.to == [address]]

    def test_booking_lifecycle_emails_client_and_owner(self):
        from django.core import mail

        self.owner.email = "gerant@example.com"
        self.owner.save()
        self.book(start="09:00", pro=self.koffi.pk, email="ama@example.com")
        booking = Booking.objects.get()
        client_mail = self.mails_to("ama@example.com")[0]
        self.assertIn("Réservation confirmée : Salon Résa", client_mail.subject)
        self.assertIn(booking.code, client_mail.body)
        self.assertIn(f"/reservation/?code={booking.code}", client_mail.body)
        self.assertNotIn("&#x27;", client_mail.body)
        self.assertIn("Nouvelle réservation : Ama", self.mails_to("gerant@example.com")[0].subject)

        mail.outbox.clear()
        self.client.post(f"/reservation/{booking.code}/deplacer/", {"date": self.day.isoformat(), "time": "10:00"})
        self.assertIn("Avant :", self.mails_to("ama@example.com")[0].body)
        self.assertIn("déplacé", self.mails_to("gerant@example.com")[0].subject)

        mail.outbox.clear()
        self.client.post(f"/reservation/{booking.code}/annuler/")
        self.assertIn("annulée", self.mails_to("ama@example.com")[0].subject)
        self.assertIn("Annulation", self.mails_to("gerant@example.com")[0].subject)

    def test_salon_cancellation_emails_client(self):
        self.book(start="10:00", email="ama@example.com")
        booking = Booking.objects.get()
        self.client.force_login(self.owner)
        response = self.client.post(f"/mes-salons/salon-resa/rdv/{booking.code}/cancel/", follow=True)
        self.assertContains(response, "prévenu par e-mail")
        self.assertIn("annulé par Salon Résa", self.mails_to("ama@example.com")[-1].subject)

    def test_no_email_no_crash(self):
        from django.core import mail

        self.book()
        self.assertEqual(mail.outbox, [])

    def test_reminders_sent_once_for_tomorrow(self):
        from datetime import timedelta

        from django.core import mail

        from .notifications import send_reminders

        self.book(start="09:00", email="ama@example.com")
        self.book(start="10:00", phone="90000002")
        mail.outbox.clear()
        evening_before = self.at(17) - timedelta(days=1)
        self.assertEqual(send_reminders(now=evening_before), 1)
        self.assertIn("Rappel : rendez-vous demain à 09:00", mail.outbox[0].subject)
        self.assertEqual(send_reminders(now=evening_before), 0)
        self.assertEqual(send_reminders(now=self.at(17)), 0)

    def test_reminder_endpoint_requires_token(self):
        from django.test import override_settings

        self.assertEqual(self.client.post("/taches/rappels/").status_code, 403)
        with override_settings(CRON_TOKEN="secret-test"):
            self.assertEqual(self.client.post("/taches/rappels/", HTTP_X_CRON_TOKEN="faux").status_code, 403)
            response = self.client.post("/taches/rappels/", HTTP_X_CRON_TOKEN="secret-test")
        self.assertEqual(response.json(), {"sent": 0})
        self.assertEqual(self.client.get("/taches/rappels/").status_code, 405)

    # --- Comptes clients ------------------------------------------------------------

    def signup(self, client=None, email="ama@example.com", next_url=""):
        return (client or self.client).post(f"/creer-un-compte/{'?next=' + next_url if next_url else ''}", {
            "first_name": "Ama", "last_name": "Mensah", "email": email, "phone": "+228 90 11 22 33",
            "password1": "coiffure-2026!", "password2": "coiffure-2026!", "next": next_url,
        })

    def test_signup_attaches_bookings_made_before(self):
        self.book()
        booking = Booking.objects.get()
        response = self.signup()
        self.assertRedirects(response, "/mes-reservations/")
        booking.refresh_from_db()
        self.assertEqual(booking.customer.email, "ama@example.com")
        self.assertEqual(booking.customer.customer.phone, "+228 90 11 22 33")
        page = self.client.get("/mes-reservations/")
        self.assertContains(page, "Salon Résa")
        self.assertContains(page, booking.code)

    def test_logged_in_customer_books_with_prefilled_form_and_sees_it_anywhere(self):
        self.signup(client=Client())
        user = get_user_model().objects.get(email="ama@example.com")
        self.client.force_login(user)
        page = self.client.get(self.url(service=self.service.pk, pro="any", date=self.day.isoformat(), time="09:00"))
        self.assertContains(page, 'value="+228 90 11 22 33"')
        self.assertContains(page, 'value="Ama Mensah"')
        self.book()
        booking = Booking.objects.get()
        self.assertEqual(booking.customer, user)

        other_browser = Client()
        other_browser.force_login(user)
        self.assertContains(other_browser.get(f"/reservation/{booking.code}/"), booking.code)
        self.assertContains(other_browser.get("/mes-reservations/"), booking.code)

    def test_customer_cannot_see_someone_elses_booking(self):
        self.book()
        code = Booking.objects.get().code
        intruder = Client()
        self.signup(client=intruder, email="autre@example.com")
        self.assertRedirects(intruder.get(f"/reservation/{code}/"), f"/reservation/?code={code}")
        intruder.post(f"/reservation/{code}/annuler/")
        self.assertEqual(Booking.objects.get().status, Booking.Status.CONFIRMED)

    def test_login_redirects_customer_to_bookings_and_owner_to_salons(self):
        self.signup(client=Client())
        response = self.client.post("/connexion/", {"username": "AMA@example.com", "password": "coiffure-2026!"})
        self.assertRedirects(response, "/mon-compte/", target_status_code=302)
        self.assertRedirects(self.client.get("/mon-compte/"), "/mes-reservations/")
        self.client.force_login(self.owner)
        self.assertRedirects(self.client.get("/mon-compte/"), "/mes-salons/")

    def test_login_attaches_bookings_and_lookup_adds_old_ones(self):
        self.signup(client=Client())
        self.book(start="09:00")
        first = Booking.objects.get()
        self.client.post("/connexion/", {"username": "ama@example.com", "password": "coiffure-2026!"})
        first.refresh_from_db()
        self.assertIsNotNone(first.customer)

        elsewhere = Client()
        self.book(start="10:00", client=elsewhere)
        second = Booking.objects.exclude(pk=first.pk).get()
        self.client.post("/reservation/", {"code": second.code, "phone": "90112233"})
        second.refresh_from_db()
        self.assertEqual(second.customer, first.customer)

    def test_signup_rejects_existing_email_and_unsafe_next(self):
        self.signup(client=Client())
        self.assertContains(self.signup(client=Client()), "Un compte existe déjà")
        response = self.signup(client=Client(), email="b@example.com", next_url="https://evil.example.com/")
        self.assertRedirects(response, "/mes-reservations/")


class AccountTests(TestCase):
    def setUp(self):
        User = get_user_model()
        User.objects.create_user("kokou", email="Kokou@Example.com", password="mot-de-passe-2026")
        User.objects.create_user("gerant@example.com", email="gerant@example.com", password="autre-passe-2026")

    def login(self, username, password):
        return self.client.post("/connexion/", {"username": username, "password": password})

    def test_login_with_username(self):
        self.assertRedirects(self.login("kokou", "mot-de-passe-2026"), "/mon-compte/", target_status_code=302)

    def test_login_with_email_any_case(self):
        self.assertRedirects(self.login("  kokou@EXAMPLE.com ", "mot-de-passe-2026"), "/mon-compte/", target_status_code=302)
        self.assertRedirects(Client().post("/connexion/", {"username": "Gerant@Example.com", "password": "autre-passe-2026"}),
                             "/mon-compte/", target_status_code=302)

    def test_wrong_password_shows_french_error(self):
        response = self.login("kokou", "mauvais")
        self.assertContains(response, "mot de passe incorrect")

    def test_change_password(self):
        self.client.post("/connexion/", {"username": "kokou", "password": "mot-de-passe-2026"})
        response = self.client.post("/mot-de-passe/", {
            "old_password": "mot-de-passe-2026", "new_password1": "nouveau-passe-2027", "new_password2": "nouveau-passe-2027",
        })
        self.assertRedirects(response, "/mon-compte/", target_status_code=302)
        self.assertTrue(get_user_model().objects.get(username="kokou").check_password("nouveau-passe-2027"))

    def test_password_reset_by_email(self):
        from django.core import mail
        response = self.client.post("/mot-de-passe-oublie/", {"email": "kokou@example.com"})
        self.assertRedirects(response, "/mot-de-passe-oublie/envoye/")
        self.assertEqual(len(mail.outbox), 1)
        link = next(line for line in mail.outbox[0].body.splitlines() if "/mot-de-passe-oublie/" in line).strip()
        path = link.split("://", 1)[1].split("/", 1)[1]
        form = self.client.get("/" + path, follow=True)
        response = self.client.post(form.redirect_chain[-1][0], {
            "new_password1": "tout-neuf-2027", "new_password2": "tout-neuf-2027",
        })
        self.assertRedirects(response, "/mon-compte/", target_status_code=302)
        self.assertTrue(get_user_model().objects.get(username="kokou").check_password("tout-neuf-2027"))

    def test_password_reset_disabled_without_smtp(self):
        from django.core import mail
        with self.settings(EMAIL_ENABLED=False):
            response = self.client.post("/mot-de-passe-oublie/", {"email": "kokou@example.com"})
        self.assertContains(response, "pas encore disponible")
        self.assertEqual(len(mail.outbox), 0)


class WeeklyScheduleTests(TestCase):
    def test_custom_hours_make_other_days_off(self):
        owner = get_user_model().objects.create_user("g-week")
        salon = Salon.objects.create(owner=owner, name="S", slug="s-week", phone="0", address="a", city="Lomé",
                                     latitude=6.13, longitude=1.22)
        for weekday in range(6):
            OpeningHours.objects.create(salon=salon, weekday=weekday, start_time=time(9), end_time=time(19))
        pro = Professional.objects.create(salon=salon, display_name="Koffi")
        WorkingHours.objects.create(professional=pro, weekday=0, start_time=time(10), end_time=time(16))
        self.assertEqual(pro.availability_for(MONDAY), [(time(10), time(16))])
        self.assertEqual(pro.availability_for(date(2026, 11, 24)), [])


class ManageSpaceTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.owner = User.objects.create_user("owner@example.com", password="pass-owner-2026")
        cls.other = User.objects.create_user("other@example.com", password="pass-other-2026")
        cls.salon = Salon.objects.create(
            owner=cls.owner, name="Salon Gérant", slug="salon-gerant", phone="+228 90 00 00 00",
            address="1 rue X", city="Lomé", latitude=6.13, longitude=1.22,
        )
        for weekday in range(7):
            OpeningHours.objects.create(salon=cls.salon, weekday=weekday, start_time=time(8), end_time=time(20))

    def setUp(self):
        self.client.force_login(self.owner)

    def base(self, path=""):
        return f"/mes-salons/salon-gerant/{path}"

    def test_only_owner_can_access(self):
        self.client.force_login(self.other)
        for path in ["", "prestations/", "equipe/", "horaires/", "fiche/"]:
            self.assertEqual(self.client.get(self.base(path)).status_code, 404, path)
        self.client.logout()
        self.assertEqual(self.client.get(self.base()).status_code, 302)

    def test_all_tabs_render_and_show_what_is_missing(self):
        for path in ["", "prestations/", "prestations/nouvelle/", "equipe/", "equipe/nouveau/", "horaires/", "fiche/"]:
            response = self.client.get(self.base(path))
            self.assertEqual(response.status_code, 200, path)
        self.assertContains(self.client.get(self.base()), "Ajoutez au moins une prestation")

    def test_add_edit_delete_service(self):
        response = self.client.post(self.base("prestations/nouvelle/"), {
            "name": "Coupe homme", "category": "haircut", "price": "3000", "duration_minutes": "30",
            "buffer_minutes": "10", "is_active": "on",
        })
        self.assertRedirects(response, self.base("prestations/"))
        service = self.salon.services.get()
        self.assertEqual((service.price, service.blocked_minutes), (3000, 40))

        response = self.client.post(self.base("prestations/nouvelle/"), {
            "name": "coupe HOMME", "category": "haircut", "price": "1", "duration_minutes": "30", "buffer_minutes": "0",
        })
        self.assertContains(response, "déjà une prestation avec ce nom")

        self.client.post(self.base(f"prestations/{service.pk}/"), {
            "name": "Coupe homme", "category": "haircut", "price": "3500", "duration_minutes": "30", "buffer_minutes": "0",
        })
        service.refresh_from_db()
        self.assertEqual((service.price, service.is_active), (3500, False))

        self.client.post(self.base(f"prestations/{service.pk}/supprimer/"))
        self.assertFalse(self.salon.services.exists())

    def test_cannot_touch_another_salons_service(self):
        other_salon = Salon.objects.create(owner=self.other, name="Autre", slug="autre", phone="0", address="a",
                                           city="Lomé", latitude=6.1, longitude=1.2)
        service = Service.objects.create(salon=other_salon, name="X", price=1, duration_minutes=10)
        self.assertEqual(self.client.post(self.base(f"prestations/{service.pk}/supprimer/")).status_code, 404)
        self.assertTrue(Service.objects.filter(pk=service.pk).exists())

    def test_add_pro_with_custom_hours(self):
        service = Service.objects.create(salon=self.salon, name="Coupe", price=2000, duration_minutes=30)
        response = self.client.post(self.base("equipe/nouveau/"), {
            "display_name": "Yao", "years_of_experience": "4", "services": [service.pk],
            "is_active": "on", "is_accepting_bookings": "on", "custom_hours": "on",
            "day0_open": "on", "day0_start": "10:00", "day0_end": "16:00",
        })
        self.assertRedirects(response, self.base("equipe/"))
        pro = self.salon.professionals.get()
        self.assertEqual(list(pro.services.all()), [service])
        self.assertEqual(list(pro.working_hours.values_list("weekday", "start_time", "end_time")),
                         [(0, time(10), time(16))])

        self.client.post(self.base(f"equipe/{pro.pk}/"), {
            "display_name": "Yao", "years_of_experience": "4", "is_active": "on", "is_accepting_bookings": "on",
        })
        self.assertFalse(pro.working_hours.exists())
        self.assertEqual(pro.availability_for(MONDAY), [(time(8), time(20))])

    def test_update_opening_hours(self):
        response = self.client.post(self.base("horaires/"), {
            "day0_open": "on", "day0_start": "09:00", "day0_end": "18:00",
            "day5_open": "on", "day5_start": "08:00", "day5_end": "14:00",
        })
        self.assertRedirects(response, self.base("horaires/"))
        self.assertEqual(list(self.salon.opening_hours.values_list("weekday", "start_time", "end_time")),
                         [(0, time(9), time(18)), (5, time(8), time(14))])

    def test_salon_closure_for_all_pros_warns_about_existing_bookings(self):
        from datetime import timedelta

        from django.utils import timezone

        service = Service.objects.create(salon=self.salon, name="Coupe", price=2000, duration_minutes=30)
        koffi = Professional.objects.create(salon=self.salon, display_name="Koffi")
        yao = Professional.objects.create(salon=self.salon, display_name="Yao")
        day = timezone.localdate() + timedelta(days=2)
        Booking.objects.create(salon=self.salon, professional=koffi, service=service, service_name="Coupe", price=2000,
                               duration_minutes=30, date=day, start_time=time(10), end_time=time(10, 30),
                               client_name="Ama", client_phone="90112233")
        response = self.client.post(self.base("absences/"), {
            "who": "all", "kind": "closed", "date_from": day.isoformat(), "date_to": (day + timedelta(days=1)).isoformat(),
            "all_day": "on", "reason": "Congés",
        }, follow=True)
        self.assertContains(response, "1 rendez-vous déjà pris")
        self.assertEqual(AvailabilityOverride.objects.filter(reason="Congés").count(), 4)
        self.assertEqual(yao.availability_for(day), [])

    def test_booking_actions(self):
        from datetime import timedelta

        from django.utils import timezone

        service = Service.objects.create(salon=self.salon, name="Coupe", price=2000, duration_minutes=30)
        pro = Professional.objects.create(salon=self.salon, display_name="Koffi")

        def make(day):
            return Booking.objects.create(salon=self.salon, professional=pro, service=service, service_name="Coupe",
                                          price=2000, duration_minutes=30, date=day, start_time=time(10),
                                          end_time=time(10, 30), client_name="Ama", client_phone="90112233")

        future = make(timezone.localdate() + timedelta(days=3))
        past = make(timezone.localdate() - timedelta(days=1))

        self.client.post(self.base(f"rdv/{future.code}/completed/"))
        future.refresh_from_db()
        self.assertEqual(future.status, Booking.Status.CONFIRMED)
        response = self.client.post(self.base(f"rdv/{future.code}/cancel/"))
        self.assertRedirects(response, self.base(f"?date={future.date.isoformat()}"))
        future.refresh_from_db()
        self.assertEqual(future.status, Booking.Status.CANCELLED_BY_SALON)

        self.client.post(self.base(f"rdv/{past.code}/cancel/"))
        past.refresh_from_db()
        self.assertEqual(past.status, Booking.Status.CONFIRMED)
        self.client.post(self.base(f"rdv/{past.code}/no_show/"))
        past.refresh_from_db()
        self.assertEqual(past.status, Booking.Status.NO_SHOW)
        self.client.post(self.base(f"rdv/{past.code}/reset/"))
        past.refresh_from_db()
        self.assertEqual(past.status, Booking.Status.CONFIRMED)

        page = self.client.get(self.base(f"?date={past.date.isoformat()}"))
        self.assertContains(page, "Ama")
        self.assertContains(page, "Venu")

    def test_edit_salon_info_and_suspend_bookings(self):
        response = self.client.post(self.base("fiche/"), {
            "name": "Salon Gérant", "phone": "+228 90 00 00 01", "address": "2 rue Y", "city": "Lomé",
            "latitude": "6.140000", "longitude": "1.230000", "workstation_count": "3",
        })
        self.assertRedirects(response, self.base("fiche/"))
        self.salon.refresh_from_db()
        self.assertEqual((self.salon.address, self.salon.workstation_count, self.salon.is_accepting_bookings),
                         ("2 rue Y", 3, False))
        self.assertEqual(self.salon.slug, "salon-gerant")
