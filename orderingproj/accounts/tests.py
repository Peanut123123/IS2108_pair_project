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

    def test_deactivated_account_is_told_so(self):
        User.objects.filter(username='jia21').update(is_active=False)
        response = self.client.post(reverse('accounts:login'),
                                    {'username': 'jia21', 'password': VALID['password1']})
        self.assertContains(response, 'This account has been deactivated')
        self.assertNotContains(response, 'Please enter a correct username')
        self.assertFalse(response.wsgi_request.user.is_authenticated)

    def test_deactivated_account_with_wrong_password_gets_generic_error(self):
        User.objects.filter(username='jia21').update(is_active=False)
        response = self.client.post(reverse('accounts:login'),
                                    {'username': 'jia21', 'password': 'wrong'})
        self.assertNotContains(response, 'deactivated')
        self.assertContains(response, 'Please enter a correct username')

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


class EditProfileTests(TestCase):
    def setUp(self):
        self.client.post(reverse('accounts:register'), VALID)  # stays logged in

    def edit(self, **changes):
        data = {'nickname': 'Jia', 'age': 21, 'employment_status': 'student', 'username': 'jia21'}
        data.update(changes)
        return self.client.post(reverse('accounts:edit_profile'), data)

    def test_edit_page_is_prefilled(self):
        response = self.client.get(reverse('accounts:edit_profile'))
        self.assertContains(response, 'value="Jia"')
        self.assertContains(response, 'value="jia21"')

    def test_can_update_every_detail(self):
        response = self.edit(nickname='JJ', age=30, employment_status='full_time', username='jj30')
        self.assertRedirects(response, reverse('accounts:profile'))
        user = User.objects.get(pk=self.client.session['_auth_user_id'])
        self.assertEqual(user.username, 'jj30')
        self.assertEqual(user.customer.nickname, 'JJ')
        self.assertEqual(user.customer.age, 30)
        self.assertEqual(user.customer.employment_status, 'full_time')

    def test_rejects_taken_username(self):
        User.objects.create_user('taken', password='Another-Pass-2026')
        response = self.edit(username='Taken')
        self.assertContains(response, 'already taken')
        self.assertEqual(User.objects.get(username='jia21').customer.nickname, 'Jia')

    def test_rejects_out_of_range_age(self):
        response = self.edit(age=8)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Customer.objects.get().age, 21)

    def test_requires_login(self):
        self.client.logout()
        response = self.client.get(reverse('accounts:edit_profile'))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse('accounts:login'), response.url)

    def test_staff_without_customer_is_sent_back(self):
        self.client.logout()
        User.objects.create_user('staff1', password='Staff-Pass-2026', is_staff=True)
        self.client.login(username='staff1', password='Staff-Pass-2026')
        response = self.client.get(reverse('accounts:edit_profile'))
        self.assertRedirects(response, reverse('accounts:profile'))

    def test_change_password_keeps_user_logged_in(self):
        response = self.client.post(reverse('accounts:change_password'), {
            'old_password': VALID['password1'],
            'new_password1': 'Kebab-Fan-2027!',
            'new_password2': 'Kebab-Fan-2027!',
        })
        self.assertRedirects(response, reverse('accounts:profile'))
        self.assertEqual(self.client.get(reverse('accounts:profile')).status_code, 200)
        self.assertTrue(User.objects.get(username='jia21').check_password('Kebab-Fan-2027!'))

    def test_change_password_needs_old_password(self):
        response = self.client.post(reverse('accounts:change_password'), {
            'old_password': 'wrong',
            'new_password1': 'Kebab-Fan-2027!',
            'new_password2': 'Kebab-Fan-2027!',
        })
        self.assertEqual(response.status_code, 200)
        self.assertTrue(User.objects.get(username='jia21').check_password(VALID['password1']))
