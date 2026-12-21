from django.urls import include, path
from oauth2_provider import urls as oauth2_urls
from django.contrib import admin
import debug_toolbar
from .views import Custom500View


urlpatterns = [
    # django
    path('admin/', admin.site.urls),

    # django-debug-toolbar
    path('__debug__/', include(debug_toolbar.urls)),

    # django-oauth-toolkit
    # without the pages to register and manage applications: only admins add them in the django admin
    path('o/', include((
        oauth2_urls.metadata_urlpatterns + oauth2_urls.base_urlpatterns + oauth2_urls.oidc_urlpatterns,
        'oauth2_provider',
    ), namespace='oauth2_provider')),

    # juntagrico-mfa
    path('', include('juntagrico_mfa.urls')),

    # juntagrico
    path('', include('juntagrico.urls')),
    path('impersonate/', include('impersonate.urls')),

    # juntagrico-billing
    path('', include('juntagrico_billing.urls')),

    # juntagrico-postgres
    path('', include('juntagrico_pg.urls')),

    # juntagrico-webdav
    path('', include('juntagrico_webdav.urls')),

    # juntagrico-contribution
    path('jcr/', include('juntagrico_contribution.urls')),

    # ortoloco custom error page
    path('500', Custom500View.as_view()),
]
