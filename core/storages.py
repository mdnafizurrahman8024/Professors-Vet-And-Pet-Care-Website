"""Private files (prescriptions, payment screenshots) never get a public URL."""
from django.core.files.storage import storages


def private_storage():
    return storages['private']
