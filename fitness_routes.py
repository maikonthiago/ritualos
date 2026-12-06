"""Authenticated RitualOS Fitness routes and companion-device sync API."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import time
from base64 import urlsafe_b64encode
from datetime import date, datetime, timedelta
from urllib.parse import urlencode

import requests
from cryptography.fernet import Fernet, InvalidToken
from flask import current_app, flash, jsonify, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required

from fitness_service import FitnessService
from models import FitnessActivity, FitnessDevice, FitnessOAuthConnection, FitnessPairingCode, FitnessPlanFeedback, FitnessTrainingPlan, db

ALLOWED_SOURCES = {"manual", "apple_health", "health_connect", "garmin", "amazfit", "xiaomi", "watch"}
MANUAL_IMPORT_SOURCES = ALLOWED_SOURCES
NUMERIC_LIMITS = {
    "duration_minutes": (0, 1440), "distance_km": (0, 1000), "avg_hr": (25, 250), "max_hr": (25, 260),
    "resting_hr": (25, 180), "baseline_resting_hr": (25, 180), "hrv_ms": (0, 1000),
    "baseline_hrv_ms": (0, 1000), "sleep_hours": (0, 24), "steps": (0, 200000), "calories": (0, 20000),
    "training_load": (0, 10000), "recovery_score": (0, 100), "stress_score": (0, 100),
    "vo2max": (0, 100), "rpe": (0, 10),
}


def _clean_activity(raw, source, device_name, user_id):
    if not isinstance(raw, dict):
        raise ValueError("Cada atividade deve ser um objeto JSON.")
    try:
        activity_date = date.fromisoformat(str(raw.get("date") or raw.get("activity_date"))[:10])
    except (TypeError, ValueError):
        raise ValueError("A data da atividade deve estar no formato AAAA-MM-DD.")
    if activity_date > date.today() + timedelta(days=1) or activity_date < date.today() - timedelta(days=3650):
        raise ValueError("Data fora do intervalo permitido.")
    data = {"user_id": user_id, "activity_date": activity_date, "source": source,
            "device_name": (str(device_name or raw.get("device_name") or "")[:120] or None),
            "activity_type": str(raw.get("activity_type") or raw.get("type") or "wellness")[:40].lower()}
    for field, (low, high) in NUMERIC_LIMITS.items():
        value = raw.get(field)
        if value in (None, ""):
            data[field] = None
            continue
        try:
            value = float(value)
        except (TypeError, ValueError):
            raise ValueError(f"Valor inválido para {field}.")
        if not low <= value <= high:
            raise ValueError(f"Valor fora do intervalo permitido para {field}.")
        data[field] = int(value) if field in {"avg_hr", "max_hr", "resting_hr", "baseline_resting_hr", "steps", "recovery_score", "stress_score", "rpe"} else value
    ext = raw.get("external_id") or raw.get("id")
    if ext:
        external_id = hashlib.sha256(str(ext)[:512].encode()).hexdigest()
    else:
        stable = {k: v for k, v in raw.items() if k not in {"external_id", "id"}}
        external_id = hashlib.sha256(json.dumps(stable, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:64]
    data["external_id"] = external_id
    data["raw_data"] = None
    return data


def _strava_configured():
    return bool(os.getenv("STRAVA_CLIENT_ID") and os.getenv("STRAVA_CLIENT_SECRET"))


def _strava_redirect_uri():
    return os.getenv("STRAVA_REDIRECT_URI") or "https://ritualos.com.br/api/fitness/strava/callback"


def _token_cipher():
    secret = current_app.secret_key
    if isinstance(secret, str):
        secret = secret.encode("utf-8")
    if not secret:
        raise RuntimeError("A chave de sessão do RitualOS não está configurada.")
    key = urlsafe_b64encode(hashlib.sha256(b"ritualos:strava:oauth:v1:" + secret).digest())
    return Fernet(key)


def _encrypt_token(value):
    return _token_cipher().encrypt(str(value).encode("utf-8")).decode("ascii")


def _decrypt_token(value):
    try:
        return _token_cipher().decrypt(value.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError, TypeError):
        raise RuntimeError("Não foi possível decifrar as credenciais Strava.")


def _strava_access_token(connection):
    if connection.expires_at and connection.expires_at > datetime.utcnow() + timedelta(minutes=10):
        return _decrypt_token(connection.access_token_encrypted)
    response = requests.post("https://www.strava.com/api/v3/oauth/token", data={
        "client_id": os.environ["STRAVA_CLIENT_ID"],
        "client_secret": os.environ["STRAVA_CLIENT_SECRET"],
        "grant_type": "refresh_token",
        "refresh_token": _decrypt_token(connection.refresh_token_encrypted),
    }, timeout=15)
    response.raise_for_status()
    data = response.json()
    connection.access_token_encrypted = _encrypt_token(data["access_token"])
    if data.get("refresh_token"):
        connection.refresh_token_encrypted = _encrypt_token(data["refresh_token"])
    connection.expires_at = datetime.utcfromtimestamp(int(data["expires_at"]))
    db.session.commit()
    return data["access_token"]


def _store_batch(user_id, source, device_name, entries):
    if not isinstance(entries, list) or not entries or len(entries) > 100:
        raise ValueError("Envie entre 1 e 100 atividades por lote.")
    created = updated = 0
    for raw in entries:
        values = _clean_activity(raw, source, device_name, user_id)
        row = FitnessActivity.query.filter_by(user_id=user_id, source=source, external_id=values["external_id"]).first()
        if row:
            for key, value in values.items():
                if key not in {"user_id", "source", "external_id"}:
                    setattr(row, key, value)
            updated += 1
        else:
            db.session.add(FitnessActivity(**values))
            created += 1
    db.session.commit()
    return {"created": created, "updated": updated}


def register_fitness_routes(app, limiter, csrf):
    @app.route('/fitness')
    @login_required
    def fitness_dashboard():
        return render_template('fitness_dashboard.html', user=current_user)

    @app.route('/api/fitness/dashboard', methods=['GET'])
    @login_required
    def fitness_dashboard_api():
        payload = FitnessService.dashboard_data(current_user.id)
        payload["plan"] = FitnessService.current_plan(current_user.id)
        connection = FitnessOAuthConnection.query.filter_by(user_id=current_user.id, provider="strava").first()
        payload["strava"] = {
            "configured": _strava_configured(),
            "connected": connection is not None,
            "last_sync_at": connection.last_sync_at.isoformat() if connection and connection.last_sync_at else None,
        }
        devices = FitnessDevice.query.filter_by(user_id=current_user.id, is_active=True).order_by(FitnessDevice.created_at.desc()).all()
        payload["devices"] = [{"id": d.id, "name": d.device_name, "platform": d.platform, "last_sync_at": d.last_sync_at.isoformat() if d.last_sync_at else None} for d in devices]
        return jsonify(payload)

    @app.route('/api/fitness/import', methods=['POST'])
    @login_required
    @limiter.limit('20 per minute')
    def fitness_import():
        data = request.get_json(silent=True) or {}
        source = str(data.get('source') or 'manual').lower()
        if source not in MANUAL_IMPORT_SOURCES:
            return jsonify({"error": "Fonte de dados não suportada."}), 400
        try:
            result = _store_batch(current_user.id, source, data.get('device_name'), data.get('activities'))
        except ValueError as exc:
            db.session.rollback()
            return jsonify({"error": str(exc)}), 400
        except Exception:
            db.session.rollback()
            app.logger.exception("Fitness import failed")
            return jsonify({"error": "Não foi possível importar os dados."}), 500
        return jsonify({"status": "ok", **result, "dashboard": FitnessService.dashboard_data(current_user.id)})

    @app.route('/api/fitness/strava/connect', methods=['GET'])
    @login_required
    def strava_connect():
        if not _strava_configured():
            flash("A conexão Strava ainda não foi configurada pelo administrador.", "warning")
            return redirect(url_for('fitness_dashboard'))
        state = secrets.token_urlsafe(32)
        session['strava_oauth_state'] = state
        session['strava_oauth_created_at'] = time.time()
        private_scope = request.args.get('private') == '1'
        scope = 'activity:read_all' if private_scope else 'activity:read'
        params = {
            'client_id': os.environ['STRAVA_CLIENT_ID'],
            'redirect_uri': _strava_redirect_uri(),
            'response_type': 'code',
            'approval_prompt': 'auto',
            'scope': scope,
            'state': state,
        }
        return redirect('https://www.strava.com/oauth/authorize?' + urlencode(params))

    @app.route('/api/fitness/strava/callback', methods=['GET'])
    @csrf.exempt
    @login_required
    def strava_oauth_callback():
        expected = session.pop('strava_oauth_state', '')
        created_at = session.pop('strava_oauth_created_at', 0)
        returned = request.args.get('state', '')
        if not expected or not returned or not hmac.compare_digest(expected, returned) or time.time() - float(created_at or 0) > 600:
            flash("A autorização Strava expirou ou não pôde ser validada. Tente novamente.", "danger")
            return redirect(url_for('fitness_dashboard'))
        if request.args.get('error'):
            flash("A conexão Strava foi cancelada. Nenhum dado foi importado.", "info")
            return redirect(url_for('fitness_dashboard'))
        code = request.args.get('code')
        if not code or not _strava_configured():
            flash("A resposta OAuth Strava está incompleta.", "danger")
            return redirect(url_for('fitness_dashboard'))
        try:
            response = requests.post('https://www.strava.com/api/v3/oauth/token', data={
                'client_id': os.environ['STRAVA_CLIENT_ID'],
                'client_secret': os.environ['STRAVA_CLIENT_SECRET'],
                'code': code,
                'grant_type': 'authorization_code',
            }, timeout=15)
            response.raise_for_status()
            data = response.json()
            scopes = str(data.get('scope') or '').replace(',', ' ').split()
            if not ({'activity:read', 'activity:read_all'} & set(scopes)):
                flash("A autorização não concedeu leitura de atividades; reconecte e aceite esse escopo.", "danger")
                return redirect(url_for('fitness_dashboard'))
            connection = FitnessOAuthConnection.query.filter_by(user_id=current_user.id, provider='strava').first()
            if not connection:
                connection = FitnessOAuthConnection(user_id=current_user.id, provider='strava')
                db.session.add(connection)
            connection.access_token_encrypted = _encrypt_token(data['access_token'])
            connection.refresh_token_encrypted = _encrypt_token(data['refresh_token'])
            connection.expires_at = datetime.utcfromtimestamp(int(data['expires_at']))
            connection.granted_scopes = ' '.join(scopes)
            connection.connected_at = datetime.utcnow()
            db.session.commit()
            flash("Strava conectado. As atividades ficam separadas e não alimentam o agente de treino.", "success")
        except Exception as exc:
            db.session.rollback()
            current_app.logger.warning("Strava OAuth callback failed for user %s (%s)", current_user.id, type(exc).__name__)
            flash("Não foi possível concluir a conexão Strava. Confira a configuração e tente novamente.", "danger")
        return redirect(url_for('fitness_dashboard'))

    @app.route('/api/fitness/strava/sync', methods=['POST'])
    @login_required
    @limiter.limit('5 per hour')
    def strava_sync():
        connection = FitnessOAuthConnection.query.filter_by(user_id=current_user.id, provider='strava').first()
        if not connection:
            return jsonify({"error": "Conecte sua conta Strava primeiro."}), 404
        if not _strava_configured():
            return jsonify({"error": "O administrador ainda não configurou o app Strava."}), 503
        try:
            access_token = _strava_access_token(connection)
            now = datetime.utcnow()
            since = connection.last_sync_at - timedelta(days=2) if connection.last_sync_at else now - timedelta(days=30)
            after = int(since.timestamp())
            response = requests.get(
                'https://www.strava.com/api/v3/athlete/activities',
                headers={'Authorization': f'Bearer {access_token}'},
                params={'after': after, 'per_page': 100, 'page': 1},
                timeout=20,
            )
            response.raise_for_status()
            batch = response.json()
            if not isinstance(batch, list):
                raise ValueError("Resposta Strava inválida")
            activities = []
            for item in batch:
                if not isinstance(item, dict) or not item.get('id'):
                    continue
                try:
                    activity_date_raw = item.get('start_date_local') or item.get('start_date')
                    activity_date = datetime.fromisoformat(str(activity_date_raw).replace('Z', '+00:00')).date()
                    avg_hr = item.get('average_heartrate')
                    max_hr = item.get('max_heartrate')
                    raw = {
                        'id': str(item['id']),
                        'date': activity_date.isoformat(),
                        'activity_type': str(item.get('sport_type') or item.get('type') or 'activity').lower()[:40],
                        'duration_minutes': round(float(item.get('moving_time') or item.get('elapsed_time') or 0) / 60, 1),
                        'distance_km': round(float(item.get('distance') or 0) / 1000, 3),
                        'avg_hr': avg_hr if avg_hr and 25 <= float(avg_hr) <= 250 else None,
                        'max_hr': max_hr if max_hr and 25 <= float(max_hr) <= 260 else None,
                        'calories': item.get('calories'),
                    }
                    values = _clean_activity(raw, 'strava', 'Strava', current_user.id)
                except (TypeError, ValueError, OverflowError):
                    continue
                activities.append({
                    'date': values['activity_date'].isoformat(),
                    'activity_type': values['activity_type'],
                    'duration_minutes': values['duration_minutes'],
                    'distance_km': values['distance_km'],
                    'avg_hr': values['avg_hr'],
                    'max_hr': values['max_hr'],
                    'view_url': f"https://www.strava.com/activities/{int(item['id'])}",
                })
            connection.last_sync_at = now
            db.session.commit()
            FitnessService.purge_expired_strava_data()
            result = jsonify({"status": "ok", "count": len(activities), "activities": activities,
                              "message": "Atividades recebidas ao vivo para exibição isolada. Não são persistidas nem usadas em métricas ou planos."})
            result.headers['Cache-Control'] = 'no-store, no-cache, max-age=0'
            result.headers['Pragma'] = 'no-cache'
            return result
        except requests.HTTPError as exc:
            db.session.rollback()
            status = exc.response.status_code if exc.response is not None else 0
            if status == 401:
                FitnessActivity.query.filter_by(user_id=current_user.id, source='strava').delete(synchronize_session=False)
                db.session.delete(connection)
                db.session.commit()
                return jsonify({"error": "A autorização Strava foi revogada ou expirou. Os dados locais foram apagados; conecte novamente."}), 401
            current_app.logger.warning("Strava sync HTTP error for user %s (status %s)", current_user.id, status)
            return jsonify({"error": "Não foi possível sincronizar com a Strava agora."}), 502
        except Exception as exc:
            db.session.rollback()
            current_app.logger.warning("Strava sync failed for user %s (%s)", current_user.id, type(exc).__name__)
            return jsonify({"error": "Não foi possível sincronizar atividades Strava."}), 502

    @app.route('/api/fitness/strava/disconnect', methods=['POST'])
    @login_required
    @limiter.limit('10 per hour')
    def strava_disconnect():
        connection = FitnessOAuthConnection.query.filter_by(user_id=current_user.id, provider='strava').first()
        if not connection:
            FitnessActivity.query.filter_by(user_id=current_user.id, source='strava').delete(synchronize_session=False)
            db.session.commit()
            return jsonify({"status": "ok", "message": "Dados Strava locais apagados."})
        remote_revoked = False
        if _strava_configured():
            try:
                token = _strava_access_token(connection)
                response = requests.post('https://www.strava.com/oauth/deauthorize', data={'access_token': token}, timeout=10)
                remote_revoked = response.ok
            except Exception:
                current_app.logger.warning("Strava remote revocation failed for user %s", current_user.id)
        FitnessActivity.query.filter_by(user_id=current_user.id, source='strava').delete(synchronize_session=False)
        db.session.delete(connection)
        db.session.commit()
        message = "Conexão removida e cache local apagado."
        if remote_revoked:
            message += " A autorização Strava também foi revogada."
        else:
            message += " Não foi possível confirmar a revogação remota; remova RitualOS em Strava → Configurações → Aplicativos conectados."
        return jsonify({"status": "ok", "remote_revoked": remote_revoked, "message": message})

    @app.route('/api/fitness/plan', methods=['POST'])
    @login_required
    @limiter.limit('5 per hour')
    def fitness_generate_plan():
        data = request.get_json(silent=True) or {}
        goal = str(data.get('goal') or 'condicionamento geral').strip()
        if not goal or len(goal) > 240:
            return jsonify({"error": "Informe um objetivo de até 240 caracteres."}), 400
        try:
            plan = FitnessService.generate_plan(current_user.id, goal, force=bool(data.get('force', False)))
        except Exception:
            db.session.rollback()
            app.logger.exception("Fitness plan generation failed")
            return jsonify({"error": "Não foi possível gerar o plano."}), 500
        saved_plan = FitnessService.current_plan(current_user.id) or plan
        return jsonify({"status": "ok", "plan": saved_plan, "today": date.today().isoformat(),
                        "local_ai": plan.get("generation_mode") == "local_ollama"})

    @app.route('/api/fitness/plan/feedback', methods=['POST'])
    @login_required
    @limiter.limit('30 per hour')
    def fitness_plan_feedback():
        data = request.get_json(silent=True) or {}
        try:
            plan_id = int(data.get('plan_id'))
            session_date = date.fromisoformat(str(data.get('session_date') or ''))
        except (TypeError, ValueError):
            return jsonify({"error": "Plano ou data da sessão inválidos."}), 400
        if not 1 <= plan_id <= 2**63 - 1:
            return jsonify({"error": "Plano ou data da sessão inválidos."}), 400
        response_value = str(data.get('response') or '')
        if response_value not in FitnessService.FEEDBACK_LABELS:
            return jsonify({"error": "Escolha uma opção de feedback válida."}), 400
        if session_date > date.today():
            return jsonify({"error": "O feedback fica disponível na data da sessão ou depois dela."}), 400
        plan_row = FitnessTrainingPlan.query.filter_by(id=plan_id, user_id=current_user.id).first()
        if not plan_row:
            return jsonify({"error": "Plano não encontrado para esta conta."}), 404
        try:
            plan_data = json.loads(plan_row.plan_data)
        except (TypeError, ValueError):
            return jsonify({"error": "O plano não pode ser validado para receber feedback."}), 409
        if not isinstance(plan_data, dict) or not isinstance(plan_data.get('days'), list):
            return jsonify({"error": "O plano não pode ser validado para receber feedback."}), 409
        planned_day = next((day for day in plan_data['days']
                            if isinstance(day, dict) and day.get('date') == session_date.isoformat()), None)
        if not planned_day:
            return jsonify({"error": "A data não pertence a uma sessão deste plano."}), 400
        if planned_day.get('session_role') == 'rest':
            return jsonify({"error": "Dia de descanso não recebe feedback de sessão."}), 400
        row = FitnessPlanFeedback.query.filter_by(
            user_id=current_user.id, plan_id=plan_id, session_date=session_date,
        ).first()
        if row:
            row.response = response_value
            row.created_at = datetime.utcnow()
        else:
            db.session.add(FitnessPlanFeedback(
                user_id=current_user.id, plan_id=plan_id,
                session_date=session_date, response=response_value,
            ))
        db.session.commit()
        return jsonify({
            "status": "ok", "session_date": session_date.isoformat(),
            "response": response_value, "label": FitnessService.FEEDBACK_LABELS[response_value],
            "message": "Feedback salvo. Ele só será considerado na próxima geração de plano.",
        })

    @app.route('/api/fitness/pairing', methods=['POST'])
    @login_required
    @limiter.limit('5 per minute')
    def fitness_pairing_code():
        FitnessPairingCode.query.filter_by(user_id=current_user.id).delete()
        code = f"{secrets.randbelow(1_000_000):06d}"
        db.session.add(FitnessPairingCode(user_id=current_user.id, code=code, expires_at=datetime.utcnow() + timedelta(minutes=5)))
        db.session.commit()
        return jsonify({"status": "ok", "code": code, "expires_in": 300})

    @app.route('/api/fitness/devices/<int:device_id>/revoke', methods=['POST'])
    @login_required
    @limiter.limit('10 per minute')
    def fitness_revoke_device(device_id):
        device = FitnessDevice.query.filter_by(id=device_id, user_id=current_user.id, is_active=True).first()
        if not device:
            return jsonify({"error": "Dispositivo não encontrado."}), 404
        device.is_active = False
        device.token_hash = hashlib.sha256(secrets.token_bytes(32)).hexdigest()
        db.session.commit()
        return jsonify({"status": "ok", "message": "Dispositivo revogado."})

    @app.route('/api/fitness/pairing/confirm', methods=['POST'])
    @csrf.exempt
    @limiter.limit('10 per minute')
    def fitness_pairing_confirm():
        data = request.get_json(silent=True) or {}
        code = str(data.get('code') or '')
        raw_device_id = str(data.get('device_id') or '')[:200]
        if len(raw_device_id) < 6 or len(code) != 6:
            return jsonify({"error": "Código ou identificador de dispositivo inválido."}), 400
        device_id = hashlib.sha256(raw_device_id.encode()).hexdigest()
        pairing = FitnessPairingCode.query.filter_by(code=code).first()
        if not pairing or pairing.expires_at < datetime.utcnow():
            return jsonify({"error": "Código expirado ou inválido."}), 400
        existing = FitnessDevice.query.filter_by(device_id=device_id).first()
        if existing and existing.user_id != pairing.user_id:
            return jsonify({"error": "Este identificador de dispositivo já está associado a outra conta."}), 409
        token = secrets.token_urlsafe(32)
        platform = str(data.get('platform') or 'watch').lower()[:40]
        if platform not in ALLOWED_SOURCES or platform == 'manual':
            platform = 'watch'
        if existing:
            device = existing
            device.token_hash = hashlib.sha256(token.encode()).hexdigest()
            device.device_name = str(data.get('device_name') or 'Wearable')[:120]
            device.platform = platform
            device.is_active = True
        else:
            device = FitnessDevice(
                user_id=pairing.user_id, device_id=device_id,
                device_name=str(data.get('device_name') or 'Wearable')[:120],
                platform=platform,
                token_hash=hashlib.sha256(token.encode()).hexdigest(),
            )
            db.session.add(device)
        db.session.delete(pairing)
        db.session.commit()
        return jsonify({"status": "ok", "watch_token": token, "message": "Guarde o token no dispositivo; ele não será mostrado novamente."}), 201

    @app.route('/api/fitness/sync', methods=['POST'])
    @csrf.exempt
    @limiter.limit('60 per minute')
    def fitness_device_sync():
        supplied = request.headers.get('X-RitualOS-Watch-Key', '')
        if not supplied:
            return jsonify({"error": "Dispositivo não autorizado."}), 401
        token_hash = hashlib.sha256(supplied.encode()).hexdigest()
        device = FitnessDevice.query.filter_by(token_hash=token_hash, is_active=True).first()
        if not device:
            return jsonify({"error": "Dispositivo não autorizado."}), 401
        data = request.get_json(silent=True) or {}
        try:
            result = _store_batch(device.user_id, device.platform if device.platform in ALLOWED_SOURCES else 'watch', device.device_name, data.get('activities'))
            device.last_sync_at = datetime.utcnow()
            db.session.commit()
        except ValueError as exc:
            db.session.rollback()
            return jsonify({"error": str(exc)}), 400
        except Exception:
            db.session.rollback()
            app.logger.exception("Wearable sync failed")
            return jsonify({"error": "Não foi possível sincronizar as atividades."}), 500
        return jsonify({"status": "ok", **result})
