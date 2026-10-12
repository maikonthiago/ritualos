import os
import sys
import unittest
from datetime import date, timedelta

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
os.environ.setdefault('FLASK_ENV', 'testing')
os.environ.setdefault('DATABASE_URL', 'sqlite:////tmp/ritualos-fitness-tests.db')
os.environ.setdefault('TRAINING_AGENT_URL', 'https://example.invalid/api/generate')

from app import app, db  # noqa: E402
from fitness_service import FitnessService  # noqa: E402
from models import DailyLog, FitnessActivity, FitnessDevice, FitnessTrainingPlan, User  # noqa: E402


class FitnessModuleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.config.update(TESTING=True, WTF_CSRF_ENABLED=False, SQLALCHEMY_DATABASE_URI='sqlite://')

    def setUp(self):
        self.ctx = app.app_context()
        self.ctx.push()
        db.drop_all()
        db.create_all()
        self.user = User(username='fitness-test', email='fitness-test@example.test')
        self.user.set_password('test-only')
        db.session.add(self.user)
        db.session.commit()
        self.client = app.test_client()
        with self.client.session_transaction() as sess:
            sess['_user_id'] = str(self.user.id)
            sess['_fresh'] = True

    def tearDown(self):
        db.session.remove()
        self.ctx.pop()

    def test_import_is_idempotent_and_scoped_to_user(self):
        activity = {
            'external_id': 'private-provider-id', 'date': date.today().isoformat(), 'activity_type': 'run',
            'duration_minutes': 31, 'distance_km': 4.1, 'avg_hr': 144, 'sleep_hours': 7.5,
            'hrv_ms': 54, 'recovery_score': 78,
        }
        payload = {'source': 'garmin', 'device_name': 'Training watch', 'activities': [activity]}
        first = self.client.post('/api/fitness/import', json=payload)
        second = self.client.post('/api/fitness/import', json=payload)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json['created'], 1)
        self.assertEqual(second.json['created'], 0)
        self.assertEqual(second.json['updated'], 1)
        self.assertEqual(FitnessActivity.query.filter_by(user_id=self.user.id).count(), 1)
        row = FitnessActivity.query.filter_by(user_id=self.user.id).first()
        self.assertNotEqual(row.external_id, 'private-provider-id')
        self.assertEqual(row.raw_data, None)
        other = User(username='other-test', email='other@example.test')
        other.set_password('test-only')
        db.session.add(other)
        db.session.commit()
        self.assertEqual(FitnessService.dashboard_data(other.id)['recent_activities'], [])

    def test_plan_uses_local_fallback_when_configured_endpoint_is_remote(self):
        plan = FitnessService.generate_plan(self.user.id, 'Correr 5 km', force=True)
        self.assertEqual(plan['generation_mode'], 'deterministic_fallback')
        self.assertEqual(len(plan['days']), 7)
        roles = [day['session_role'] for day in plan['days']]
        self.assertEqual(roles.count('cardio'), 3)
        self.assertEqual(roles.count('strength'), 2)
        self.assertEqual(roles.count('recovery'), 1)
        self.assertEqual(roles.count('rest'), 1)
        self.assertEqual(FitnessTrainingPlan.query.filter_by(user_id=self.user.id, is_active=True).count(), 1)

    def test_dashboard_combines_existing_ritual_context_without_fabricating_readiness(self):
        dashboard = self.client.get('/fitness')
        self.assertEqual(dashboard.status_code, 200)
        api = self.client.get('/api/fitness/dashboard')
        self.assertIsNone(api.json['metrics']['recovery_score'])
        self.assertEqual(api.json['metrics']['status_label'], 'Dados insuficientes')
        db.session.add(DailyLog(user_id=self.user.id, date=date.today(), mood='hard'))
        db.session.commit()
        data = self.client.get('/api/fitness/dashboard').json
        self.assertEqual(data['ritual_context']['mood'], 'hard')
        plan = FitnessService.generate_plan(self.user.id, 'Condicionamento geral', force=True)
        self.assertEqual(plan['days'][0]['duration_minutes'], 25)

    def test_pairing_and_watch_sync_store_hashed_credentials(self):
        response = self.client.post('/api/fitness/pairing', json={})
        self.assertEqual(response.status_code, 200)
        confirm = self.client.post('/api/fitness/pairing/confirm', json={
            'code': response.json['code'], 'device_id': 'wearable-device-uuid-12345',
            'device_name': 'My watch', 'platform': 'garmin',
        })
        self.assertEqual(confirm.status_code, 201)
        token = confirm.json['watch_token']
        device = FitnessDevice.query.filter_by(user_id=self.user.id).one()
        self.assertNotEqual(device.token_hash, token)
        self.assertNotEqual(device.device_id, 'wearable-device-uuid-12345')
        sync = self.client.post('/api/fitness/sync', headers={'X-RitualOS-Watch-Key': token}, json={
            'activities': [{'id': 'act-1', 'date': date.today().isoformat(), 'activity_type': 'run', 'distance_km': 3}],
        })
        self.assertEqual(sync.status_code, 200)
        self.assertEqual(sync.json['created'], 1)
        self.assertIsNotNone(device.last_sync_at)

    def test_pairing_code_expiry_and_invalid_import_values(self):
        pairing = self.client.post('/api/fitness/pairing', json={})
        from models import FitnessPairingCode
        row = FitnessPairingCode.query.filter_by(code=pairing.json['code']).one()
        row.expires_at = datetime_expired()
        db.session.commit()
        confirm = self.client.post('/api/fitness/pairing/confirm', json={
            'code': pairing.json['code'], 'device_id': 'device-uuid-123456',
        })
        self.assertEqual(confirm.status_code, 400)
        invalid = self.client.post('/api/fitness/import', json={
            'source': 'manual', 'activities': [{'date': date.today().isoformat(), 'avg_hr': 999}],
        })
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(FitnessActivity.query.count(), 0)


def datetime_expired():
    from datetime import datetime
    return datetime.utcnow() - timedelta(minutes=1)


if __name__ == '__main__':
    unittest.main()
