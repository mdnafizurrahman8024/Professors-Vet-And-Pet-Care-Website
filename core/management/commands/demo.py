from django.core.management.base import BaseCommand, CommandError

from core import demo


class Command(BaseCommand):
    help = 'Puts sample content in every section, or removes exactly that content again.'

    def add_arguments(self, parser):
        parser.add_argument('action', choices=['add', 'remove', 'count'])

    def handle(self, *args, action, **options):
        if action == 'count':
            self.stdout.write(f'Demo records: {demo.count()}')
        elif action == 'add':
            try:
                self.stdout.write(f'Added {demo.add()} demo records.')
            except demo.DemoError as error:
                raise CommandError(str(error))
        else:
            removed, kept = demo.remove()
            self.stdout.write(f'Removed {removed} demo records. Kept {kept} that were changed into real ones.')
