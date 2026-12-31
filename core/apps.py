from django.apps import AppConfig
from django.db.models.signals import post_migrate


def lock_supabase_tables(using, **kwargs):
    """
    Supabase serves every table in the public schema through its own web API.
    Turning on row level security (with no policies) blocks that door completely.
    Django connects as the table owner, so the website and app keep working.
    """
    from django.db import connections
    connection = connections[using]
    if connection.vendor != 'postgresql':
        return
    with connection.cursor() as cursor:
        cursor.execute("""
            SELECT c.relname FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public' AND c.relkind = 'r' AND NOT c.relrowsecurity
              AND pg_get_userbyid(c.relowner) = current_user
        """)
        known = set(connection.introspection.django_table_names()) | {'django_migrations'}
        for (table,) in cursor.fetchall():
            if table in known:
                cursor.execute(f'ALTER TABLE public.{connection.ops.quote_name(table)} ENABLE ROW LEVEL SECURITY')


class CoreConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'core'

    def ready(self):
        post_migrate.connect(lock_supabase_tables, dispatch_uid='lock-supabase-tables')
