"""
Interfaces used by other systems: changes here break them without notice in my.ortoloco.

- cloud.ortoloco.ch (Nextcloud) and the WordPress instances log in with my.ortoloco and read /o/userinfo/
  (tests in test_login_clients.py)
- the signup form on www.ortoloco.ch reads and posts /signup/external
"""
import datetime
import json

from django.urls import reverse

from juntagrico.entity.member import Member

from ortoloco.tests import OrtolocoTestCase


class ExternalSignupTests(OrtolocoTestCase):
    """
    The form on www.ortoloco.ch gets depots and subscription types as json and posts the signup,
    which continues in the signup process of my.ortoloco.
    """
    url = '/signup/external'

    def signup_data(self, subscription_type, **kwargs):
        return {
            'first_name': 'Erika',
            'family_name': 'Muster',
            'street': 'Bahnhofstrasse',
            'house_number': '42',
            'postal_code': '8953',
            'city': 'Dietikon',
            'phone': '078 123 45 67',
            'email': 'erika.muster@example.org',
            'comment': 'Ich freue mich',
            'by_laws_accepted': 'True',
            f'subscription_{subscription_type.pk}': 1,
            'depot_id': 14,  # GZ Buchegg
            'start_date': (datetime.date.today() + datetime.timedelta(days=14)).isoformat(),
            'shares': 4,
            'membership': 'True',
        } | kwargs

    def test_details(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        details = json.loads(response.content)
        depot = next(depot for depot in details['depots'] if depot['id'] == 14)
        self.assertEqual(
            set(depot), {'id', 'name', 'visible', 'weekday', 'description', 'location'}
        )
        trial = next(sub for sub in details['subscriptions'] if sub['id'] == self.trial_type.pk)
        self.assertLessEqual(
            {'id', 'name', 'shares', 'required_assignments', 'required_core_assignments', 'price', 'trial_days',
             'description', 'is_extra', 'trial'},
            set(trial),
        )
        self.assertTrue(trial['trial'])

    def test_details_ortoloco_subscriptions(self):
        # the form on www.ortoloco.ch uses the ids of the visible subscription types
        details = json.loads(self.client.get(self.url).content)
        ids = {sub['id'] for sub in details['subscriptions']}
        self.assertLessEqual({*range(6, 18), *range(19, 24), *range(30, 34)}, ids)
        self.assertNotIn(18, ids)  # Gemüseabo: still in use, but not orderable
        trial = next(sub for sub in details['subscriptions'] if sub['id'] == 33)
        self.assertTrue(trial['trial'])

    def assert_continues_signup(self, response):
        # the visitor continues in the signup process of my.ortoloco
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.url.startswith('/'), response.url)
        self.assertNotIn(response.url, (reverse('signup') + '?mod', reverse('cs-subscription') + '?mod'))
        self.assertEqual(self.client.get(response.url).status_code, 200)

    def test_signup(self):
        response = self.client.post(self.url, self.signup_data(self.sub_type))
        self.assert_continues_signup(response)
        self.assertFalse(Member.objects.filter(email='erika.muster@example.org').exists())  # created on confirmation

    def test_trial_signup_without_shares(self):
        response = self.client.post(self.url, self.signup_data(self.ortoloco_trial_type, shares=0, membership=''))
        self.assert_continues_signup(response)

    def test_existing_email(self):
        # existing members are sent back to the member form
        response = self.client.post(self.url, self.signup_data(self.sub_type, email=self.member.email))
        self.assertRedirects(response, reverse('signup') + '?mod', fetch_redirect_response=False)
