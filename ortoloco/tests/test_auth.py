from axes.models import AccessAttempt, AccessLog
from django.conf import settings
from django.contrib.auth import authenticate
from django.contrib.auth.models import User
from django.test import RequestFactory, TestCase

from ortoloco.tests import OrtolocoTestCase


class AuthenticationTests(TestCase):
    def test_authenticate_without_credentials_and_users_without_member(self):
        # OAuth2TokenMiddleware calls authenticate without credentials. With several users without member
        # juntagrico < 2.1.1 raised MultipleObjectsReturned (production error 2026-11)
        User.objects.create_user('orphan_1')
        User.objects.create_user('orphan_2')
        # axes needs a request
        self.assertIsNone(authenticate(request=RequestFactory().get('/o/userinfo/')))


class LoginLockoutTests(OrtolocoTestCase):
    """
    django-axes: AXES_FAILURE_LIMIT failed logins lock the combination of user and ip address
    (AXES_LOCKOUT_PARAMETERS), not the whole ip.
    """
    password = 'lockout-test-password'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.victim = cls.create_member('victim@example.org')
        cls.neighbour = cls.create_member('neighbour@example.org')
        for member in (cls.victim, cls.neighbour):
            member.confirmed = True  # ENFORCE_MAIL_CONFIRMATION
            member.save()
            member.user.set_password(cls.password)
            member.user.save()

    def login(self, member, password, ip='203.0.113.7', username=None, forwarded_for=None):
        self.client.logout()
        headers = {'HTTP_X_FORWARDED_FOR': forwarded_for} if forwarded_for else {}
        self.client.post(
            '/accounts/login/', {'username': username or member.email, 'password': password}, REMOTE_ADDR=ip, **headers,
        )
        return '_auth_user_id' in self.client.session

    def lock_out_victim(self):
        for _ in range(settings.AXES_FAILURE_LIMIT):
            self.assertFalse(self.login(self.victim, 'wrong'))

    def test_account_locked_after_failures(self):
        self.lock_out_victim()
        # correct password from the same ip is rejected
        self.assertFalse(self.login(self.victim, self.password))

    def test_other_users_on_same_ip_can_log_in(self):
        self.lock_out_victim()
        self.assertTrue(self.login(self.neighbour, self.password))

    def test_only_failures_recorded(self):
        self.assertTrue(self.login(self.neighbour, self.password))
        self.assertFalse(AccessLog.objects.exists())  # no log of successful logins
        self.assertFalse(self.login(self.victim, 'wrong'))
        self.assertTrue(AccessAttempt.objects.filter(username=self.victim.email).exists())

    def test_same_user_on_other_ip_can_log_in(self):
        self.lock_out_victim()
        self.assertTrue(self.login(self.victim, self.password, ip='198.51.100.23'))

    def test_other_spelling_of_email_is_locked_too(self):
        # the login accepts the email in any case: every spelling must not get its own failure limit
        self.lock_out_victim()
        for username in (self.victim.email.upper(), f' {self.victim.email.title()} '):
            with self.subTest(username=username):
                self.assertFalse(self.login(self.victim, self.password, username=username))

    def test_forged_forwarded_for_is_locked_too(self):
        # behind nginx: the client can add entries to X-Forwarded-For, only the last one comes from nginx
        nginx = '10.0.0.2'
        for _ in range(settings.AXES_FAILURE_LIMIT):
            self.assertFalse(self.login(self.victim, 'wrong', ip=nginx, forwarded_for='203.0.113.7'))
        forged = '198.51.100.1, 203.0.113.7'
        self.assertFalse(self.login(self.victim, self.password, ip=nginx, forwarded_for=forged))
        # a really different address can still log in
        self.assertTrue(self.login(self.victim, self.password, ip=nginx, forwarded_for='198.51.100.23'))


class SecuritySettingsTests(OrtolocoTestCase):
    def test_no_application_registration_by_members(self):
        # members could register applications with the password grant (password checks at /o/token/)
        # or ask other members for their data on a consent page of my.ortoloco
        self.client.force_login(self.member.user)
        for url in ('/o/applications/', '/o/applications/register/', '/o/authorized_tokens/', '/o/register/'):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 404)

    def test_no_framing(self):
        self.assertEqual(self.client.get('/accounts/login/')['X-Frame-Options'], 'DENY')

    def test_cookies_only_over_https(self):
        self.assertTrue(settings.SESSION_COOKIE_SECURE)
        self.assertTrue(settings.CSRF_COOKIE_SECURE)
