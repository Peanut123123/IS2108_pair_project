from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .models import Customer


VALID = {
    'nickname': 'Jia',
    'age': 21,
    'employment_status': 'student',
    'username': 'jia21',
    'password1': 'Burrito-Lover-2026',
    'password2': 'Burrito-Lover-2026',
}


class RegisterTests(TestCase):
    def test_register_creates_user_and_customer_and_logs_in(self):
        response = self.client.post(reverse('accounts:register'), VALID)
        self.assertRedirects(response, reverse('menu'))
        customer = Customer.objects.get(user__username='jia21')
        self.assertEqual((customer.nickname, customer.age, customer.employment_status), ('Jia', 21, 'student'))
        self.assertTrue(response.wsgi_request.user.is_authenticated)

    def test_all_three_details_are_required(self):
        for field in ('nickname', 'age', 'employment_status'):
            data = dict(VALID, username=f'user_{field}', **{field: ''})
            response = self.client.post(reverse('accounts:register'), data)
            self.assertEqual(response.status_code, 200)
            self.assertIn(field, response.context['form'].errors)
        self.assertEqual(User.objects.count(), 0)

    def test_age_out_of_range_is_rejected(self):
        response = self.client.post(reverse('accounts:register'), dict(VALID, age=8))
        self.assertIn('age', response.context['form'].errors)
        self.assertEqual(User.objects.count(), 0)


class PasswordRuleTests(TestCase):
    def test_password_needs_upper_lower_and_special(self):
        for weak in ('burrito-lover-26', 'BURRITO-LOVER-26', 'BurritoLover2026'):
            data = dict(VALID, password1=weak, password2=weak)
            response = self.client.post(reverse('accounts:register'), data)
            self.assertIn('password2', response.context['form'].errors, weak)
        self.assertEqual(User.objects.count(), 0)

    def test_password_needs_8_characters(self):
        data = dict(VALID, password1='Ab!1', password2='Ab!1')
        response = self.client.post(reverse('accounts:register'), data)
        self.assertIn('password2', response.context['form'].errors)

    def test_help_text_shows_only_the_two_rules(self):
        html = self.client.get(reverse('accounts:register')).content.decode()
        self.assertIn('at least 8 characters', html)
        self.assertIn('lowercase and uppercase letters, and a special character', html)
        self.assertIn('Letters, digits and special characters only.', html)
        for gone in ('too similar', 'commonly used', 'entirely numeric', '150 characters'):
            self.assertNotIn(gone, html)


class LoginLogoutProfileTests(TestCase):
    def setUp(self):
        self.client.post(reverse('accounts:register'), VALID)
        self.client.logout()

    def test_login_with_correct_password(self):
        response = self.client.post(reverse('accounts:login'),
                                    {'username': 'jia21', 'password': VALID['password1']})
        self.assertRedirects(response, reverse('menu'))

    def test_login_with_wrong_password_fails(self):
        response = self.client.post(reverse('accounts:login'),
                                    {'username': 'jia21', 'password': 'wrong'})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.wsgi_request.user.is_authenticated)

    def test_profile_needs_login(self):
        response = self.client.get(reverse('accounts:profile'))
        self.assertRedirects(response, f"{reverse('accounts:login')}?next={reverse('accounts:profile')}")

    def test_profile_shows_details_and_logout_works(self):
        self.client.login(username='jia21', password=VALID['password1'])
        response = self.client.get(reverse('accounts:profile'))
        self.assertContains(response, 'Jia')
        self.assertContains(response, 'Student')
        response = self.client.post(reverse('accounts:logout'))
        self.assertRedirects(response, reverse('menu'))
