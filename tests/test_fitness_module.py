import os
import sys
import unittest
from datetime import date, datetime, timedelta
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
os.environ.setdefault('FLASK_ENV', 'testing')
os.environ.setdefault('DATABASE_URL', 'sqlite:////tmp/ritualos-fitness-tests.db')
os.environ.setdefault('TRAINING_AGENT_URL', 'https://example.invalid/api/generate')

from app import app, db  # noqa: E402
from fitness_service import FitnessService  # noqa: E402
from models import DailyLog, FitnessActivity, FitnessDevice, FitnessOAuthConnection, FitnessPlanFeedback, FitnessTrainingPlan, User  # noqa: E402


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

    def test_single_hard_report_is_not_sent_to_local_model(self):
        original = FitnessService.generate_plan(self.user.id, 'Condicionamento geral', force=True)
        plan_id = FitnessService.current_plan(self.user.id)['plan_id']
        session = next(day for day in original['days']
                       if day['session_role'] != 'rest' and day['date'] <= date.today().isoformat())
        db.session.add(FitnessPlanFeedback(
            user_id=self.user.id, plan_id=plan_id,
            session_date=date.fromisoformat(session['date']), response='completed_hard',
        ))
        db.session.commit()
        with patch.object(FitnessService, '_call_local_model', return_value=None) as local_model:
            new_plan = FitnessService.generate_plan(self.user.id, 'Condicionamento geral', force=True)
        sent_context = local_model.call_args.args[0]
        self.assertEqual(sent_context['feedback']['hard_sessions'], 0)
        self.assertFalse(any('nova versão mais conservadora' in item for item in new_plan['adaptation']['basis']))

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

    def test_dashboard_exposes_metric_provenance_and_plan_basis_without_model_reasoning(self):
        db.session.add(FitnessActivity(
            user_id=self.user.id, activity_date=date.today(), source='garmin',
            external_id='garmin-sleep-hash', activity_type='wellness', sleep_hours=7.5,
            recovery_score=74, device_name='Relógio sintético',
        ))
        db.session.commit()
        dashboard = self.client.get('/api/fitness/dashboard').json
        self.assertEqual(dashboard['metrics']['provenance']['source'], 'garmin')
        self.assertEqual(dashboard['metrics']['provenance']['date'], date.today().isoformat())
        plan = FitnessService.generate_plan(self.user.id, 'Condicionamento geral', force=True)
        self.assertIn('Indicador de recuperação 74%', ' '.join(plan['adaptation']['basis']))
        self.assertNotIn('chain_of_thought', plan['adaptation'])
        self.assertIn('Revise o plano', plan['adaptation']['disclaimer'])

    def test_post_session_feedback_is_private_idempotent_and_only_guides_future_generation(self):
        owner_id = self.user.id
        FitnessService.generate_plan(self.user.id, 'Condicionamento geral', force=True)
        plan = FitnessService.current_plan(self.user.id)
        sessions = [day for day in plan['days'] if day['session_role'] != 'rest' and day['date'] <= date.today().isoformat()]
        self.assertGreaterEqual(len(sessions), 2)
        first, second = sessions[:2]
        for day in (first, second):
            response = self.client.post('/api/fitness/plan/feedback', json={
                'plan_id': plan['plan_id'], 'session_date': day['date'], 'response': 'completed_hard',
            })
            self.assertEqual(response.status_code, 200)
        update = self.client.post('/api/fitness/plan/feedback', json={
            'plan_id': plan['plan_id'], 'session_date': first['date'], 'response': 'completed_hard',
        })
        self.assertEqual(update.status_code, 200)
        self.assertEqual(FitnessPlanFeedback.query.filter_by(user_id=self.user.id, plan_id=plan['plan_id']).count(), 2)
        self.assertEqual(FitnessService.feedback_summary(self.user.id)['hard_sessions'], 2)

        second_user = User(username='feedback-other', email='feedback-other@example.test')
        second_user.set_password('test-only')
        db.session.add(second_user)
        db.session.commit()
        second_user_id = second_user.id
        other_client = app.test_client()
        with other_client.session_transaction() as sess:
            sess['_user_id'] = str(second_user_id)
            sess['_fresh'] = True
        # Do not reuse a cached Flask-Login identity from the setup app context.
        db.session.remove()
        self.ctx.pop()
        denied = other_client.post('/api/fitness/plan/feedback', json={
            'plan_id': plan['plan_id'], 'session_date': first['date'], 'response': 'completed_hard',
        })
        self.assertEqual(denied.status_code, 404)
        self.ctx = app.app_context()
        self.ctx.push()
        self.assertEqual(FitnessService.feedback_summary(second_user_id)['reported_sessions'], 0)

        # Saved feedback does not alter a plan retroactively; it affects a newly generated version only.
        current = FitnessService.current_plan(owner_id)
        self.assertNotIn('feedback', current['adaptation'])
        second_version = FitnessService.generate_plan(owner_id, 'Condicionamento geral', force=True)
        self.assertTrue(any('nova versão mais conservadora' in item for item in second_version['adaptation']['basis']))
        second_plan_id = FitnessService.current_plan(owner_id)['plan_id']
        duplicate_date = self.client.post('/api/fitness/plan/feedback', json={
            'plan_id': second_plan_id, 'session_date': first['date'], 'response': 'completed_hard',
        })
        self.assertEqual(duplicate_date.status_code, 200)
        self.assertEqual(FitnessService.feedback_summary(owner_id)['hard_sessions'], 2)
        next_plan = FitnessService.generate_plan(owner_id, 'Condicionamento geral', force=True)
        self.assertIn('nova versão mais conservadora', ' '.join(next_plan['adaptation']['basis']))

    def test_plan_feedback_retention_matches_the_adaptation_window(self):
        FitnessService.generate_plan(self.user.id, 'Condicionamento geral', force=True)
        plan_id = FitnessService.current_plan(self.user.id)['plan_id']
        db.session.add_all([
            FitnessPlanFeedback(user_id=self.user.id, plan_id=plan_id,
                                session_date=date.today() - timedelta(days=29), response='completed_hard'),
            FitnessPlanFeedback(user_id=self.user.id, plan_id=plan_id,
                                session_date=date.today() - timedelta(days=28), response='completed_as_planned'),
        ])
        db.session.commit()
        self.assertEqual(FitnessService.purge_expired_feedback(), 1)
        self.assertEqual(FitnessPlanFeedback.query.filter_by(user_id=self.user.id).count(), 1)

    def test_feedback_rejects_future_dates_rest_days_and_invalid_responses(self):
        FitnessService.generate_plan(self.user.id, 'Condicionamento geral', force=True)
        plan = FitnessService.current_plan(self.user.id)
        future = date.today() + timedelta(days=1)
        response = self.client.post('/api/fitness/plan/feedback', json={
            'plan_id': plan['plan_id'], 'session_date': future.isoformat(), 'response': 'completed_hard',
        })
        self.assertEqual(response.status_code, 400)
        rest = next(day for day in plan['days'] if day['session_role'] == 'rest')
        if rest['date'] <= date.today().isoformat():
            response = self.client.post('/api/fitness/plan/feedback', json={
                'plan_id': plan['plan_id'], 'session_date': rest['date'], 'response': 'skipped',
            })
            self.assertEqual(response.status_code, 400)
        invalid = self.client.post('/api/fitness/plan/feedback', json={
            'plan_id': plan['plan_id'], 'session_date': date.today().isoformat(), 'response': 'medical-diagnosis',
        })
        self.assertEqual(invalid.status_code, 400)
        oversized_id = self.client.post('/api/fitness/plan/feedback', json={
            'plan_id': 10**100, 'session_date': date.today().isoformat(), 'response': 'completed_hard',
        })
        self.assertEqual(oversized_id.status_code, 400)

    def test_strava_is_display_only_excluded_from_metrics_and_training_context(self):
        row = FitnessActivity(
            user_id=self.user.id, activity_date=date.today(), source='strava', external_id='hashed-strava-id',
            activity_type='run', duration_minutes=60, distance_km=12, avg_hr=155,
            recovery_score=99, sleep_hours=10, rpe=10,
            raw_data={'view_url': 'https://www.strava.com/activities/12345'}, created_at=datetime.utcnow(),
        )
        db.session.add(row)
        db.session.commit()
        dashboard = FitnessService.dashboard_data(self.user.id)
        self.assertEqual(dashboard['summary']['sessions_7d'], 0)
        self.assertEqual(dashboard['summary']['distance_km_7d'], 0)
        self.assertIsNone(dashboard['metrics']['recovery_score'])
        self.assertEqual(dashboard['strava_activities'], [])
        context = FitnessService.context(self.user.id)
        self.assertEqual(context['activities_28d'], [])

    def test_strava_live_sync_returns_no_store_data_without_persisting_activities(self):
        from fitness_routes import _encrypt_token
        connection = FitnessOAuthConnection(
            user_id=self.user.id, provider='strava',
            access_token_encrypted=_encrypt_token('access-token'),
            refresh_token_encrypted=_encrypt_token('refresh-token'),
            expires_at=datetime.utcnow() + timedelta(hours=2), granted_scopes='activity:read',
        )
        db.session.add(connection)
        db.session.commit()
        response = Mock()
        response.raise_for_status = Mock()
        response.json.return_value = [{
            'id': 12345,
            'start_date_local': f'{date.today().isoformat()}T08:00:00Z',
            'sport_type': 'Run', 'moving_time': 1800, 'distance': 5000,
            'average_heartrate': 145, 'max_heartrate': 162,
        }]
        with patch.dict(os.environ, {'STRAVA_CLIENT_ID': 'test-id', 'STRAVA_CLIENT_SECRET': 'test-secret'}), \
             patch('fitness_routes.requests.get', return_value=response):
            synced = self.client.post('/api/fitness/strava/sync', json={})
        self.assertEqual(synced.status_code, 200)
        self.assertEqual(synced.headers.get('Cache-Control'), 'no-store, no-cache, max-age=0')
        self.assertEqual(synced.json['count'], 1)
        self.assertEqual(synced.json['activities'][0]['distance_km'], 5.0)
        self.assertEqual(synced.json['activities'][0]['view_url'], 'https://www.strava.com/activities/12345')
        self.assertEqual(FitnessActivity.query.filter_by(source='strava').count(), 0)
        dashboard = self.client.get('/api/fitness/dashboard').json
        self.assertEqual(dashboard['summary']['sessions_7d'], 0)
        self.assertEqual(dashboard['strava_activities'], [])

    def test_strava_cache_expires_after_seven_days_and_manual_import_is_blocked(self):
        expired = FitnessActivity(
            user_id=self.user.id, activity_date=date.today() - timedelta(days=8), source='strava',
            external_id='expired-strava-id', activity_type='run', created_at=datetime.utcnow() - timedelta(days=8),
        )
        db.session.add(expired)
        db.session.commit()
        self.assertEqual(FitnessService.purge_expired_strava_data(), 1)
        self.assertEqual(FitnessActivity.query.filter_by(source='strava').count(), 0)
        response = self.client.post('/api/fitness/import', json={
            'source': 'strava', 'activities': [{'date': date.today().isoformat(), 'activity_type': 'run'}],
        })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(FitnessActivity.query.count(), 0)

    def test_strava_oauth_callback_binds_user_and_encrypts_tokens(self):
        credentials = {
            'STRAVA_CLIENT_ID': 'test-client-id',
            'STRAVA_CLIENT_SECRET': 'test-client-secret',
            'STRAVA_REDIRECT_URI': 'https://ritualos.com.br/api/fitness/strava/callback',
        }
        with patch.dict(os.environ, credentials):
            start = self.client.get('/api/fitness/strava/connect?private=1')
            self.assertEqual(start.status_code, 302)
            query = parse_qs(urlparse(start.location).query)
            self.assertEqual(query['scope'], ['activity:read_all'])
            self.assertEqual(query['redirect_uri'], [credentials['STRAVA_REDIRECT_URI']])
            state = query['state'][0]
            response = Mock()
            response.raise_for_status = Mock()
            response.json.return_value = {
                'access_token': 'access-token-never-store-plain',
                'refresh_token': 'refresh-token-never-store-plain',
                'expires_at': int((datetime.utcnow() + timedelta(hours=5)).timestamp()),
                'scope': 'activity:read_all',
            }
            with patch('fitness_routes.requests.post', return_value=response):
                callback = self.client.get('/api/fitness/strava/callback', query_string={'code': 'one-use-code', 'state': state})
            self.assertEqual(callback.status_code, 302)
            connection = FitnessOAuthConnection.query.filter_by(user_id=self.user.id, provider='strava').one()
            self.assertNotIn('access-token-never-store-plain', connection.access_token_encrypted)
            self.assertNotIn('refresh-token-never-store-plain', connection.refresh_token_encrypted)
            self.assertEqual(connection.granted_scopes, 'activity:read_all')

    def test_strava_disconnect_revokes_and_deletes_the_user_cache(self):
        from fitness_routes import _encrypt_token
        connection = FitnessOAuthConnection(
            user_id=self.user.id, provider='strava',
            access_token_encrypted=_encrypt_token('access-token'),
            refresh_token_encrypted=_encrypt_token('refresh-token'),
            expires_at=datetime.utcnow() + timedelta(hours=2), granted_scopes='activity:read',
        )
        row = FitnessActivity(
            user_id=self.user.id, activity_date=date.today(), source='strava',
            external_id='strava-activity-hash', activity_type='run', created_at=datetime.utcnow(),
        )
        db.session.add_all([connection, row])
        db.session.commit()
        remote = Mock(ok=True)
        with patch.dict(os.environ, {'STRAVA_CLIENT_ID': 'test-id', 'STRAVA_CLIENT_SECRET': 'test-secret'}), \
             patch('fitness_routes.requests.post', return_value=remote), \
             patch('fitness_routes._strava_access_token', return_value='access-token'):
            response = self.client.post('/api/fitness/strava/disconnect', json={})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json['remote_revoked'])
        self.assertIsNone(FitnessOAuthConnection.query.filter_by(user_id=self.user.id, provider='strava').first())
        self.assertEqual(FitnessActivity.query.filter_by(user_id=self.user.id, source='strava').count(), 0)

    def test_integrations_guide_is_admin_only_and_downloadable(self):
        denied = self.client.get('/admin/integrations')
        self.assertEqual(denied.status_code, 302)
        self.user.is_admin = True
        db.session.commit()
        page = self.client.get('/admin/integrations')
        self.assertEqual(page.status_code, 200)
        self.assertIn(b'Garmin', page.data)
        self.assertIn(b'COROS', page.data)
        guide = self.client.get('/admin/integrations/guide')
        self.assertEqual(guide.status_code, 200)
        self.assertIn(b'Strava', guide.data)
        guide.close()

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
