"""
Login of other services with my.ortoloco, replayed as the services do it. See docs/login-clients.md.

- Nextcloud (cloud.ortoloco.ch): OAuth2 with django-oauth-toolkit, profile and groups from /o/userinfo/
- WordPress instances: OpenID Connect with the plugin "OpenID Connect Generic Client" and django-oauth-toolkit (/o/)
"""
import base64
import hashlib
import json
from urllib.parse import parse_qs, urlparse

from django.conf import settings
from django.contrib.auth.models import Group, User
from django.test import Client as TestClient
from jwcrypto import jwk, jwt
from oauth2_provider.models import get_application_model

from ortoloco.tests import OrtolocoTestCase

HOST = 'my.ortoloco.ch'
SITE = f'https://{HOST}'


def query(url):
    return {key: values[0] for key, values in parse_qs(urlparse(url).query).items()}


class HttpsClient(TestClient):
    # requests via https like in production
    def generic(self, *args, **kwargs):
        kwargs['secure'] = True
        return super().generic(*args, **kwargs)


class LoginClientTestCase(OrtolocoTestCase):
    client_class = HttpsClient

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.member.user.groups.add(Group.objects.create(name='Betriebsgruppe'))

    def setUp(self):
        self.client.defaults['HTTP_HOST'] = HOST
        self.client.force_login(self.member.user)


class NextcloudLoginTests(LoginClientTestCase):
    """
    Nextcloud app "Social Login", custom OAuth2 provider "my.ortoloco".
    Application in the admin as in docs/login-clients.md.
    """
    redirect_uri = 'https://cloud.ortoloco.ch/apps/sociallogin/custom_oauth2/my.ortoloco'
    client_secret = 'nextcloud-test-secret'
    scope = 'openid profile email groups member_id'  # setting of Social Login

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        Application = get_application_model()
        cls.application = Application.objects.create(
            name='nextcloud',
            client_id='nextcloud-test-client',
            client_secret=cls.client_secret,
            hash_client_secret=True,
            user=cls.admin.user,
            redirect_uris=cls.redirect_uri,
            client_type=Application.CLIENT_CONFIDENTIAL,
            authorization_grant_type=Application.GRANT_AUTHORIZATION_CODE,
            skip_authorization=True,
            algorithm=Application.RS256_ALGORITHM,  # needed for the scope openid
        )
        # member id and user id must differ to notice a mix-up
        User.objects.create_user('without_member')
        cls.nextcloud_member = cls.create_member('nextcloud@example.org')
        cls.nextcloud_member.user.groups.add(Group.objects.get(name='Betriebsgruppe'))

    def setUp(self):
        super().setUp()
        self.assertNotEqual(self.nextcloud_member.pk, self.nextcloud_member.user.pk)
        self.client.force_login(self.nextcloud_member.user)

    def authorize(self):
        # without PKCE (code_challenge), like Social Login
        response = self.client.get('/o/authorize/', {
            'response_type': 'code', 'client_id': self.application.client_id,
            'redirect_uri': self.redirect_uri, 'state': 'nextcloud-state',
            **({'scope': self.scope} if self.scope else {}),
        })
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.url.startswith(self.redirect_uri), response.url)
        params = query(response.url)
        self.assertEqual(params['state'], 'nextcloud-state')
        return params['code']

    def get_token(self, code):
        self.client.logout()  # the token request comes from the Nextcloud server
        response = self.client.post('/o/token/', {
            'grant_type': 'authorization_code', 'code': code, 'redirect_uri': self.redirect_uri,
            'client_id': self.application.client_id, 'client_secret': self.client_secret,
        })
        self.assertEqual(response.status_code, 200, response.content)
        return json.loads(response.content)

    def get_userinfo(self, token):
        # profile url of Social Login
        response = self.client.get('/o/userinfo/', HTTP_AUTHORIZATION=f'Bearer {token["access_token"]}')
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_login(self):
        token = self.get_token(self.authorize())
        self.assertEqual(token['scope'], self.scope)
        userinfo = self.get_userinfo(token)
        member = self.nextcloud_member
        # Social Login (custom OAuth2) takes "id" before "sub": the accounts in Nextcloud are named after the member id
        self.assertEqual(userinfo['id'], member.pk)
        self.assertEqual(userinfo['sub'], str(member.user.pk))
        self.assertEqual(userinfo['email'], member.email)
        # display name claim
        self.assertEqual(userinfo['name'], f'{member.first_name} {member.last_name}')
        # groups claim
        self.assertEqual(userinfo['groups'], ['Betriebsgruppe'])

    def test_without_member_id_scope(self):
        # without the scope member_id there is no "id": Social Login would take "sub" and mix up the accounts
        self.scope = 'openid profile email groups'
        self.assertNotIn('id', self.get_userinfo(self.get_token(self.authorize())))

    def test_login_without_scope(self):
        self.scope = None
        token = self.get_token(self.authorize())
        self.assertEqual(token['scope'], 'openid')

    def test_pkce_not_required(self):
        # Social Login does not send a code_challenge: PKCE_REQUIRED (default True) must stay False
        self.assertIs(settings.OAUTH2_PROVIDER['PKCE_REQUIRED'], False)

    def test_wrong_secret(self):
        code = self.authorize()
        self.client.logout()
        response = self.client.post('/o/token/', {
            'grant_type': 'authorization_code', 'code': code, 'redirect_uri': self.redirect_uri,
            'client_id': self.application.client_id, 'client_secret': 'wrong',
        })
        self.assertEqual(response.status_code, 401)

    def test_token_is_no_login(self):
        # an access token must not log in on other pages: services could act as their users
        token = self.get_token(self.authorize())
        header = {'HTTP_AUTHORIZATION': f'Bearer {token["access_token"]}'}
        self.assertEqual(self.client.get('/my/profile', **header).status_code, 302)
        self.assertEqual(self.client.get('/admin/', **header).status_code, 302)
        self.client.post('/accounts/login/', {'username': 'x', 'password': 'x'}, **header)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_invalid_token(self):
        self.client.logout()
        self.assertEqual(self.client.get('/o/userinfo/', HTTP_AUTHORIZATION='Bearer invalid').status_code, 401)
        self.assertEqual(self.client.get('/o/userinfo/').status_code, 401)

    def test_unknown_redirect_uri(self):
        response = self.client.get('/o/authorize/', {
            'response_type': 'code', 'client_id': self.application.client_id,
            'redirect_uri': 'https://evil.example.org/', 'scope': self.scope,
        })
        self.assertNotEqual(response.status_code, 302)


class WordPressOpenIDConnectTests(LoginClientTestCase):
    """
    WordPress plugin "OpenID Connect Generic Client" (daggerhart-openid-connect-generic) with django-oauth-toolkit.
    Application in the admin as in docs/login-clients.md.
    """
    redirect_uri = 'https://wptest.ortoloco.ch/wp-admin/admin-ajax.php?action=openid-connect-authorize'
    client_id = 'wordpress-test-client'
    client_secret = 'wordpress-test-secret'
    post_logout_redirect_uri = 'https://wptest.ortoloco.ch/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        Application = get_application_model()
        application = Application(
            name='wptest', client_id=cls.client_id, client_secret=cls.client_secret, hash_client_secret=True,
            redirect_uris=cls.redirect_uri, post_logout_redirect_uris=cls.post_logout_redirect_uri,
            client_type=Application.CLIENT_CONFIDENTIAL,
            authorization_grant_type=Application.GRANT_AUTHORIZATION_CODE,
            skip_authorization=True, algorithm=Application.RS256_ALGORITHM,
        )
        application.full_clean()
        application.save()
        cls.member.confirmed = True  # email confirmed with the link in the confirmation mail
        cls.member.save()

    def login(self, scope='openid email profile', **params):
        response = self.client.get('/o/authorize/', {
            'response_type': 'code', 'client_id': self.client_id, 'redirect_uri': self.redirect_uri,
            'scope': scope, 'state': 'wp-state', **params,
        })
        # no consent page, directly back to WordPress
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response['Location'].startswith(self.redirect_uri), response['Location'])
        params = query(response['Location'])
        self.assertEqual(params['state'], 'wp-state')
        self.client.logout()  # the token request comes from the WordPress server
        response = self.token(params['code'])
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def token(self, code, secret=None):
        return self.client.post('/o/token/', {
            'grant_type': 'authorization_code', 'code': code, 'redirect_uri': self.redirect_uri,
            'client_id': self.client_id, 'client_secret': secret or self.client_secret,
        })

    def userinfo(self, tokens, url='/o/userinfo/'):
        response = self.client.get(url, HTTP_AUTHORIZATION=f'Bearer {tokens["access_token"]}')
        self.assertEqual(response.status_code, 200)
        return json.loads(response.content)

    def verified_id_token(self, tokens):
        # as WordPress: signature with the key from the jwks endpoint, issuer and audience
        keys = jwk.JWKSet.from_json(self.client.get('/o/.well-known/jwks.json').content.decode())
        id_token = jwt.JWT(
            jwt=tokens['id_token'], key=keys, algs=['RS256'], expected_type='JWS',
            check_claims={'iss': f'{SITE}/o', 'aud': self.client_id, 'exp': None},
        )
        self.assertEqual(id_token.token.jose_header['alg'], 'RS256')
        return json.loads(id_token.claims)

    def test_discovery(self):
        config = self.client.get('/o/.well-known/openid-configuration').json()
        self.assertEqual(config['issuer'], f'{SITE}/o')
        self.assertEqual(config['authorization_endpoint'], f'{SITE}/o/authorize/')
        self.assertEqual(config['token_endpoint'], f'{SITE}/o/token/')
        self.assertEqual(config['userinfo_endpoint'], f'{SITE}/o/userinfo/')
        self.assertEqual(config['jwks_uri'], f'{SITE}/o/.well-known/jwks.json')
        self.assertEqual(config['end_session_endpoint'], f'{SITE}/o/logout/')

    def test_login(self):
        id_token = self.verified_id_token(self.login(nonce='wp-nonce'))
        self.assertEqual(id_token['nonce'], 'wp-nonce')
        self.assertEqual(id_token['sub'], str(self.member.user.id))
        self.assertEqual(id_token['email'], self.member.email)
        # only with the scopes "groups" and "member_id"
        self.assertNotIn('groups', id_token)
        self.assertNotIn('id', id_token)

    def test_userinfo(self):
        # WordPress recognizes accounts by sub (user id) and fills in the user with these claims
        self.assertEqual(self.userinfo(self.login('openid email profile groups')), {
            'sub': str(self.member.user.id),
            'name': f'{self.member.first_name} {self.member.last_name}',
            'given_name': self.member.first_name,
            'family_name': self.member.last_name,
            'email': self.member.email,
            'email_verified': True,
            'groups': ['Betriebsgruppe'],
        })

    def test_email_verified(self):
        # the plugin links existing WordPress accounts by email only if email_verified is true ("Link Existing Users")
        self.assertIs(self.verified_id_token(self.login())['email_verified'], True)
        # a changed email is unconfirmed until the link in the confirmation mail is opened, the member stays logged in
        self.member.email = 'changed@example.org'
        self.member.save()
        self.member.refresh_from_db()
        self.assertFalse(self.member.confirmed)
        self.client.force_login(self.member.user)
        tokens = self.login()
        self.assertIs(self.verified_id_token(tokens)['email_verified'], False)
        self.assertIs(self.userinfo(tokens)['email_verified'], False)

    def test_groups_in_id_token(self):
        # Nextcloud Social Login reads the groups of OpenID Connect providers from the id token
        id_token = self.verified_id_token(self.login('openid email profile groups'))
        self.assertEqual(id_token['groups'], ['Betriebsgruppe'])

    def test_token_is_no_login(self):
        tokens = self.login()
        header = {'HTTP_AUTHORIZATION': f'Bearer {tokens["access_token"]}'}
        for url, code in (('/my/profile', 302), ('/admin/', 302)):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url, **header).status_code, code)

    def test_pkce(self):
        # plugin setting "Use PKCE": optional, checked when sent
        verifier = 'wordpress-pkce-verifier-' * 3
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
        for code_verifier, status in ((verifier, 200), ('wrong-verifier-' * 4, 400)):
            with self.subTest(status=status):
                self.client.force_login(self.member.user)
                response = self.client.get('/o/authorize/', {
                    'response_type': 'code', 'client_id': self.client_id, 'redirect_uri': self.redirect_uri,
                    'scope': 'openid', 'code_challenge': challenge, 'code_challenge_method': 'S256',
                })
                self.client.logout()
                response = self.client.post('/o/token/', {
                    'grant_type': 'authorization_code', 'code': query(response['Location'])['code'],
                    'redirect_uri': self.redirect_uri, 'client_id': self.client_id,
                    'client_secret': self.client_secret, 'code_verifier': code_verifier,
                })
                self.assertEqual(response.status_code, status)

    def test_wrong_secret(self):
        response = self.client.get('/o/authorize/', {
            'response_type': 'code', 'client_id': self.client_id, 'redirect_uri': self.redirect_uri, 'scope': 'openid',
        })
        self.client.logout()
        self.assertEqual(self.token(query(response['Location'])['code'], 'wrong').status_code, 401)

    def test_logout(self):
        tokens = self.login()
        self.client.force_login(self.member.user)
        response = self.client.get('/o/logout/', {
            'id_token_hint': tokens['id_token'], 'post_logout_redirect_uri': self.post_logout_redirect_uri,
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], self.post_logout_redirect_uri)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_logout_unknown_redirect(self):
        tokens = self.login()
        response = self.client.get('/o/logout/', {
            'id_token_hint': tokens['id_token'], 'post_logout_redirect_uri': 'https://evil.example.org/',
        })
        self.assertEqual(response.status_code, 400)

    def test_logout_page_needs_post(self):
        # /logout/ of juntagrico (django) only logs out with POST: a link or redirect to it fails with 405,
        # therefore WordPress must use /o/logout/ as end session endpoint
        self.assertEqual(self.client.get('/logout/').status_code, 405)
        self.assertIn('_auth_user_id', self.client.session)
