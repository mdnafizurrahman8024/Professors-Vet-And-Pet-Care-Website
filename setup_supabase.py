"""Connects this website to Supabase. Run it yourself: python setup_supabase.py

The Session pooler link can be given after the command, because it does not contain the password.

It asks for the keys (typed hidden), checks them, saves them in .env on this computer,
creates the tables and photo storage, and sets the admin password. Nothing is printed or uploaded.
"""
import getpass
import pathlib
import re
import shutil
import subprocess
import sys
import uuid
from urllib.parse import quote, urlsplit

HERE = pathlib.Path(__file__).resolve().parent
ENV = HERE / '.env'


def stop(message):
    sys.exit(f'\nSTOPPED: {message}\nNothing in .env was changed.')


def read_link(text, password):
    """Turn the copied Session pooler link and the password into settings."""
    text = text.strip().strip('"\'')
    parts = urlsplit(re.sub(r':\[?YOUR-[A-Z-]*PASSWORD\]?@', '@', text))
    match = re.fullmatch(r'postgres\.([a-z0-9]{15,30})', (parts.username or ''))
    host = parts.hostname or ''
    region = re.fullmatch(r'aws-\d+-([a-z0-9-]+)\.pooler\.supabase\.com', host)
    if not match or not region:
        raise ValueError('This is not a Session pooler link. In Supabase press Connect, choose "Session pooler" '
                         'and copy the link that starts with postgresql://postgres.')
    password = password or parts.password or ''
    if not password:
        raise ValueError('The database password is empty.')
    return {
        'DATABASE_URL': f'postgresql://{parts.username}:{quote(password, safe="")}@{host}:5432/postgres?sslmode=require',
        'SUPABASE_URL': f'https://{match[1]}.supabase.co',
        'SUPABASE_S3_REGION': region[1],
    }


def update_env(text, values):
    """Replace or add settings and leave every other line alone."""
    lines = text.splitlines()
    for key, value in values.items():
        lines = [line for line in lines if not re.match(rf'\s*{key}\s*=', line)]
        lines.append(f'{key}={value}')
    return '\n'.join(lines) + '\n'


def make_buckets(url):
    import psycopg
    with psycopg.connect(url, connect_timeout=15) as db, db.cursor() as cursor:
        # "media" is public (product photos). "private" holds prescriptions and payment screenshots.
        for name, public in (('media', True), ('private', False)):
            cursor.execute(
                'INSERT INTO storage.buckets (id, name, public) VALUES (%s, %s, %s) '
                'ON CONFLICT (id) DO UPDATE SET public = EXCLUDED.public', (name, name, public))


def check_storage(values):
    import boto3
    import urllib.error
    import urllib.request
    from botocore.config import Config
    s3 = boto3.client(
        's3', endpoint_url=f"{values['SUPABASE_URL']}/storage/v1/s3", region_name=values['SUPABASE_S3_REGION'],
        aws_access_key_id=values['SUPABASE_S3_ACCESS_KEY'], aws_secret_access_key=values['SUPABASE_S3_SECRET_KEY'],
        config=Config(signature_version='s3v4', s3={'addressing_style': 'path'}))
    key = f'setup-check-{uuid.uuid4().hex}.txt'
    readable = {}
    for bucket in ('media', 'private'):
        s3.put_object(Bucket=bucket, Key=key, Body=b'ok', ContentType='text/plain')
        try:
            with urllib.request.urlopen(f"{values['SUPABASE_URL']}/storage/v1/object/public/{bucket}/{key}", timeout=15):
                readable[bucket] = True
        except urllib.error.HTTPError:
            readable[bucket] = False
        s3.delete_object(Bucket=bucket, Key=key)
    if readable != {'media': True, 'private': False}:
        raise RuntimeError('The buckets have the wrong privacy. "media" must be public and "private" must not be.')


def main():
    import run_server
    run_server.ensure_dependencies()
    link = sys.argv[1] if len(sys.argv) > 1 else ''
    if not link:
        print('Supabase > your project > Connect > Session pooler. Copy the link and paste it here.')
        link = input('Link: ')
    password = getpass.getpass('Database password (hidden while you type or paste): ')
    try:
        values = read_link(link, password)
    except ValueError as error:
        stop(error)
    print('Checking the database...')
    try:
        make_buckets(values['DATABASE_URL'])
    except Exception as error:
        stop(f'Supabase refused the connection ({type(error).__name__}). Check the password and the link.')
    print('Database: OK\n\nSupabase > Storage > S3 (Settings/Configuration) > New access key.')
    values['SUPABASE_S3_ACCESS_KEY'] = getpass.getpass('Access key ID (hidden): ').strip()
    values['SUPABASE_S3_SECRET_KEY'] = getpass.getpass('Secret access key (hidden): ').strip()
    print('Checking photo storage...')
    try:
        check_storage(values)
    except Exception as error:
        stop(f'Photo storage did not work ({error if isinstance(error, RuntimeError) else type(error).__name__}). '
             'Check both keys and that S3 is switched on.')
    print('Photo storage: OK')

    old = ENV.read_text(encoding='utf-8') if ENV.exists() else ''
    if old:
        shutil.copy2(ENV, HERE / '.env.backup')
    ENV.write_text(update_env(old, values), encoding='utf-8')
    print('Saved in .env (the old one is .env.backup). Creating the tables...')
    for command in ('migrate', 'set_admin', 'seed_data'):
        if subprocess.run([sys.executable, 'manage.py', command], cwd=HERE).returncode:
            sys.exit(f'\n"{command}" did not finish. Fix the message above, then run: python manage.py {command}')
    print('\nDONE. The website and the app now use Supabase.')


if __name__ == '__main__':
    main()
