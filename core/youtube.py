"""Turn any YouTube link an admin might paste into a playable video id."""
import re
from urllib.parse import parse_qs, urlparse

from django.core.exceptions import ValidationError

_ID = re.compile(r'^[A-Za-z0-9_-]{11}$')
_HOSTS = {'youtube.com', 'm.youtube.com', 'music.youtube.com', 'youtube-nocookie.com'}


def youtube_id(url):
    """Return the 11-character video id, or '' when the link is not a YouTube video."""
    if not url:
        return ''
    parsed = urlparse(url.strip() if '://' in url else f'https://{url.strip()}')
    host = (parsed.hostname or '').lower().removeprefix('www.')
    parts = [p for p in parsed.path.split('/') if p]
    candidate = ''
    if host == 'youtu.be' and parts:
        candidate = parts[0]
    elif host in _HOSTS:
        if parts and parts[0] in {'shorts', 'embed', 'live', 'v'} and len(parts) > 1:
            candidate = parts[1]
        else:
            candidate = parse_qs(parsed.query).get('v', [''])[0]
    return candidate if _ID.match(candidate) else ''


def embed_url(url):
    vid = youtube_id(url)
    return f'https://www.youtube-nocookie.com/embed/{vid}?rel=0&playsinline=1' if vid else ''


def thumbnail_url(url):
    vid = youtube_id(url)
    return f'https://i.ytimg.com/vi/{vid}/hqdefault.jpg' if vid else ''


def validate_youtube(url):
    if url and not youtube_id(url):
        raise ValidationError('Paste a YouTube video link, for example https://youtu.be/VIDEO_ID')
