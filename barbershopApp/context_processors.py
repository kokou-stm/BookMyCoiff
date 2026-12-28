from django.db.models import Q

from .models import Message


def chat_unread_count(request):
    if not request.user.is_authenticated:
        return {"chat_unread_count": 0}
    count = Message.objects.filter(
        conversation__messages__read_at__isnull=True,
    ).filter(
        Q(conversation__customer=request.user) | Q(conversation__salon__owner=request.user),
    ).exclude(sender=request.user).distinct().count()
    return {"chat_unread_count": count}
