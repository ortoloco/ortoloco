"""
Two-factor authentication (juntagrico-mfa) with ortoloco's settings: voluntary, with an invitation on the start page.
The plugin has its own tests, these check that it works together with ortoloco's configuration.
"""
import os
import subprocess
import sys
from unittest import mock

from django.conf import settings
from django.contrib.auth.models import Group
from django.core.checks import run_checks
from django.urls import reverse
from django_otp.oath import totp
from django_otp.plugins.otp_totp.models import TOTPDevice
from django_otp_webauthn.models import WebAuthnCredential
from juntagrico_mfa.helpers import PasskeyHelper
from juntagrico_mfa.models import BackupCodeDevice, generate_code

from ortoloco.tests import OrtolocoTestCase

PASSWORD = 'Mfa-test-password-2026'
INVITATION = 'mfa-invitation'


class MfaTests(OrtolocoTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        member = cls.create_member('mfa@example.org')
        member.confirmed = True  # ENFORCE_MAIL_CONFIRMATION
        member.save()
        cls.user = member.user
        cls.user.set_password(PASSWORD)
        cls.user.save()

    def login(self, url='/accounts/login/', **data):
        return self.client.post(url, {'username': 'mfa@example.org', 'password': PASSWORD, **data})

    def create_app(self):
        return TOTPDevice.objects.create(user=self.user, name='App', confirmed=True)

    def create_passkey(self):
        return WebAuthnCredential.objects.create(
            user=self.user, name='Passkey', credential_id=b'credential', public_key=b'public-key', sign_count=0,
        )

    def verify(self, code, next_url='/'):
        return self.client.post(reverse('mfa-verify'), {'code': code, 'next': next_url})

    @staticmethod
    def code(app):
        return str(totp(app.bin_key)).zfill(6)

    def test_configuration(self):
        self.assertEqual(run_checks(tags=['security']), [])
        self.assertIn(settings.OTP_WEBAUTHN_RP_ID, settings.ALLOWED_HOSTS)

    def test_voluntary(self):
        # nobody must set up a method, not even superusers in a group
        self.user.is_staff = self.user.is_superuser = True
        self.user.save()
        self.user.groups.add(Group.objects.create(name='impersonators'))
        self.login()
        self.assertEqual(self.client.get('/').status_code, 200)

    def test_invitation(self):
        self.login()
        self.assertContains(self.client.get('/'), INVITATION)
        page = self.client.get(reverse('mfa'))
        for method in ('Passkey', 'Authenticator-App', 'Backup-Codes'):
            self.assertContains(page, method)

    def test_authenticator_app(self):
        app = self.create_app()
        self.login()
        self.assertRedirects(self.client.get('/'), '/mfa/verify/?next=%2F')
        self.verify(self.code(app))
        self.assertNotContains(self.client.get('/'), INVITATION)

    def test_backup_code(self):
        self.create_app()
        code = generate_code()
        BackupCodeDevice(user=self.user, name='Backup-Codes').set_codes([code])
        self.login()
        self.verify(code)
        self.assertEqual(self.client.get('/').status_code, 200)

    def test_passkey(self):
        passkey = self.create_passkey()
        self.client.post(reverse('otp_webauthn:credential-authentication-begin'))
        with mock.patch.object(PasskeyHelper, 'authenticate_complete', return_value=passkey):
            self.client.post(
                reverse('otp_webauthn:credential-authentication-complete'), '{}', content_type='application/json',
            )
        self.assertEqual(self.client.get('/').status_code, 200)

    def test_login_of_other_services(self):
        # Nextcloud and WordPress: the second factor comes before the authorization, then the login continues
        app = self.create_app()
        url = '/o/authorize/?response_type=code&client_id=nextcloud&state=a%26b'
        self.login(next=url)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)
        page = self.client.get(response['Location'])
        self.assertEqual(self.verify(self.code(app), page.context['next'])['Location'], url)

    def test_no_passkeys_outside_production(self):
        # the passkeys of the copied database don't work there: they must not lock anybody out
        for variables, passkey in (
            ({}, True), ({'JUNTAGRICO_STAGING': '1'}, False), ({'JUNTAGRICO_DEBUG': 'True'}, False),
        ):
            with self.subTest(variables=variables):
                environment = {k: v for k, v in os.environ.items() if k not in ('JUNTAGRICO_STAGING', 'JUNTAGRICO_DEBUG')}
                output = subprocess.run(  # noqa: S603
                    [sys.executable, '-c', 'from ortoloco.settings import JUNTAGRICO_MFA; print(JUNTAGRICO_MFA["passkey"])'],
                    env={**environment, **variables}, cwd=settings.BASE_DIR, capture_output=True, text=True, check=True,
                ).stdout
                self.assertEqual(output.strip(), str(passkey))
