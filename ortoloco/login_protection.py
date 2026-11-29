"""
Keys of the django-axes lockout (AXES_USERNAME_CALLABLE, AXES_CLIENT_IP_CALLABLE in settings.py).
"""


def lockout_username(request, credentials=None):
    """
    The login accepts the email in any case (juntagrico.util.auth.AuthenticateWithEmail, email__iexact):
    count all spellings of an email together, otherwise every spelling has its own failure limit.
    """
    data = credentials if credentials is not None else getattr(request, 'POST', {})
    return (data.get('username') or '').strip().lower()


def lockout_ip(request):
    """
    The address that nginx saw: the last entry of X-Forwarded-For, appended by nginx.
    Earlier entries come from the client and can be forged to get a new failure limit with every attempt.
    """
    forwarded = request.META.get('HTTP_X_FORWARDED_FOR', '')
    addresses = [address.strip() for address in forwarded.split(',') if address.strip()]
    return addresses[-1] if addresses else request.META.get('REMOTE_ADDR')
