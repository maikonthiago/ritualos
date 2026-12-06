import re
import unittest
from datetime import timedelta
from urllib.parse import urlparse
from unittest.mock import patch

from flask_jwt_extended import create_access_token, decode_token

from app import app, db
from models import User


class PasswordResetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.config.update(TESTING=True, WTF_CSRF_ENABLED=False, SQLALCHEMY_DATABASE_URI='sqlite://')

    def setUp(self):
        self.ctx = app.app_context()
        self.ctx.push()
        db.drop_all()
        db.create_all()
        self.user = User(username='password-reset-test', email='qa-user@example.invalid', full_name='QA User')
        self.user.set_password('old-password')
        db.session.add(self.user)
        db.session.commit()
        self.user_id = self.user.id
        self.client = app.test_client()

    def tearDown(self):
        db.session.remove()
        self.ctx.pop()

    def test_request_and_reset_with_generated_token(self):
        self.assertEqual(self.client.get('/forgot-password').status_code, 200)
        with patch('app.send_email') as send_email:
            response = self.client.post(
                '/forgot-password', data={'email': self.user.email}, follow_redirects=True,
            )
        self.assertEqual(response.status_code, 200)
        send_email.assert_called_once()
        body = send_email.call_args.args[2]
        match = re.search(r'href="(https?://[^"]+)"', body)
        self.assertIsNotNone(match)
        reset_path = urlparse(match.group(1)).path
        token = reset_path.rsplit('/', 1)[-1]
        claims = decode_token(token)
        self.assertEqual(claims['sub'], str(self.user_id))
        self.assertEqual(claims['type'], 'reset')
        self.assertEqual(self.client.get(reset_path).status_code, 200)

        mismatch = self.client.post(reset_path, data={
            'password': 'new-password', 'confirm_password': 'different-password',
        })
        self.assertEqual(mismatch.status_code, 200)
        self.assertIn('As senhas não coincidem.', mismatch.get_data(as_text=True))
        db.session.expire_all()
        self.assertTrue(db.session.get(User, self.user_id).check_password('old-password'))

        updated = self.client.post(reset_path, data={
            'password': 'new-password', 'confirm_password': 'new-password',
        })
        self.assertEqual(updated.status_code, 302)
        db.session.expire_all()
        self.assertTrue(db.session.get(User, self.user_id).check_password('new-password'))

    def test_unknown_account_is_generic_and_does_not_send_email(self):
        with patch('app.send_email') as send_email:
            known = self.client.post('/forgot-password', data={
                'email': self.user.email,
            }, follow_redirects=True)
            unknown = self.client.post('/forgot-password', data={
                'email': 'missing-account@example.invalid',
            }, follow_redirects=True)
        self.assertEqual(known.status_code, 200)
        self.assertEqual(unknown.status_code, 200)
        self.assertEqual(send_email.call_count, 1)
        message = 'Se o email existir, enviamos um link para redefinir sua senha.'
        self.assertIn(message, known.get_data(as_text=True))
        self.assertIn(message, unknown.get_data(as_text=True))
        self.assertNotIn('simulado', known.get_data(as_text=True).lower())

    def test_expired_and_non_reset_tokens_are_rejected(self):
        expired = create_access_token(
            identity=str(self.user_id), expires_delta=timedelta(seconds=-5),
            additional_claims={'type': 'reset'},
        )
        wrong_type = create_access_token(
            identity=str(self.user_id), additional_claims={'type': 'access'},
        )
        expired_response = self.client.get('/reset-password/' + expired)
        wrong_type_response = self.client.get('/reset-password/' + wrong_type)
        self.assertEqual(expired_response.status_code, 302)
        self.assertIn('/forgot-password', expired_response.headers['Location'])
        self.assertEqual(wrong_type_response.status_code, 302)
        self.assertIn('/login', wrong_type_response.headers['Location'])

    def test_forms_include_csrf_and_reject_posts_without_it(self):
        previous_csrf_setting = app.config['WTF_CSRF_ENABLED']
        app.config['WTF_CSRF_ENABLED'] = True
        client = app.test_client()
        try:
            forgot_page = client.get('/forgot-password')
            forgot_token = re.search(
                r'name="csrf_token" value="([^"]+)"', forgot_page.get_data(as_text=True),
            )
            self.assertIsNotNone(forgot_token)
            self.assertEqual(client.post('/forgot-password', data={
                'email': 'missing-account@example.invalid',
            }).status_code, 400)
            with patch('app.send_email') as send_email:
                accepted = client.post('/forgot-password', data={
                    'email': 'missing-account@example.invalid',
                    'csrf_token': forgot_token.group(1),
                })
            self.assertEqual(accepted.status_code, 302)
            send_email.assert_not_called()

            token = create_access_token(
                identity=str(self.user_id), additional_claims={'type': 'reset'},
            )
            reset_path = '/reset-password/' + token
            reset_page = client.get(reset_path)
            reset_token = re.search(
                r'name="csrf_token" value="([^"]+)"', reset_page.get_data(as_text=True),
            )
            self.assertIsNotNone(reset_token)
            password_data = {'password': 'new-password', 'confirm_password': 'different-password'}
            self.assertEqual(client.post(reset_path, data=password_data).status_code, 400)
            password_data['csrf_token'] = reset_token.group(1)
            accepted_reset = client.post(reset_path, data=password_data)
            self.assertEqual(accepted_reset.status_code, 200)
            self.assertIn('As senhas não coincidem.', accepted_reset.get_data(as_text=True))
            db.session.expire_all()
            self.assertTrue(db.session.get(User, self.user_id).check_password('old-password'))
        finally:
            app.config['WTF_CSRF_ENABLED'] = previous_csrf_setting

    def test_login_accepts_email_for_an_isolated_test_user(self):
        response = self.client.post('/login', data={
            'username': self.user.email,
            'password': 'old-password',
        })
        self.assertEqual(response.status_code, 302)
        with self.client.session_transaction() as session:
            self.assertEqual(session['_user_id'], str(self.user_id))
        db.session.expire_all()
        self.assertTrue(db.session.get(User, self.user_id).check_password('old-password'))


if __name__ == '__main__':
    unittest.main()
