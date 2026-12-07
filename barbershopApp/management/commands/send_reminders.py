from django.core.management.base import BaseCommand

from barbershopApp.notifications import send_reminders


class Command(BaseCommand):
    help = "Envoie le rappel par e-mail aux clients qui ont rendez-vous demain."

    def handle(self, *args, **options):
        self.stdout.write(f"{send_reminders()} rappel(s) envoyé(s).")
