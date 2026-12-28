import math

from django.db.models import Avg, Count, Min, Q

from .models import Professional, Salon, Service


class SearchError(ValueError):
    pass


def haversine_km(lat1, lng1, lat2, lng2):
    lat1, lng1, lat2, lng2 = map(math.radians, map(float, (lat1, lng1, lat2, lng2)))
    a = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(a))


def _float(params, name):
    try:
        return float(params[name])
    except (TypeError, ValueError):
        raise SearchError({name: "Nombre attendu."})


def published_salons():
    return (
        Salon.objects.filter(is_published=True)
        .prefetch_related("photos")
        .annotate(
            min_price=Min("services__price", filter=Q(services__is_active=True)),
            customer_rating_average=Avg("bookings__review__salon_rating"),
            customer_review_count=Count("bookings__review__pk", distinct=True),
        )
        .order_by("name")
    )


def search_salons(params):
    qs = published_salons()

    if search := params.get("search", "").strip():
        qs = qs.filter(
            Q(name__icontains=search)
            | Q(id__in=Service.objects.filter(name__icontains=search, is_active=True).values("salon_id"))
            | Q(id__in=Professional.objects.filter(display_name__icontains=search, is_active=True).values("salon_id"))
        )
    if where := params.get("where", "").strip():
        qs = qs.filter(Q(city__icontains=where) | Q(address__icontains=where))
    if city := params.get("city", "").strip():
        qs = qs.filter(city__iexact=city)
    if params.get("home_service") == "true":
        qs = qs.filter(offers_home_service=True)
    if params.get("open") == "true":
        qs = qs.filter(is_accepting_bookings=True)
    if min_rating := params.get("min_rating"):
        try:
            qs = qs.filter(base_rating__gte=float(min_rating))
        except ValueError:
            raise SearchError({"min_rating": "Nombre attendu."})
    if category := params.get("service_category"):
        qs = qs.filter(
            id__in=Service.objects.filter(category=category, is_active=True).values("salon_id")
        )

    if not (params.get("lat") and params.get("lng")):
        return qs

    lat, lng = _float(params, "lat"), _float(params, "lng")
    radius = _float(params, "radius_km") if params.get("radius_km") else None
    salons = []
    for salon in qs:
        salon.distance_km = haversine_km(lat, lng, salon.latitude, salon.longitude)
        if radius is None or salon.distance_km <= radius:
            salons.append(salon)
    salons.sort(key=lambda s: s.distance_km)
    return salons
