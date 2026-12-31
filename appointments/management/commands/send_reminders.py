from django.core.management.base import BaseCommand

from appointments.reminders import send_reminders


class Command(BaseCommand):
    help = "Sends today's reminders. The website does this by itself once a day; use this with a timer if you have one."

    def handle(self, *args, **options):
        self.stdout.write(f'{send_reminders()} reminders sent')
