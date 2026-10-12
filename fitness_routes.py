"""Authenticated RitualOS Fitness routes and companion-device sync API."""
from __future__ import annotations

import hashlib
import json
import secrets
from datetime import date, datetime, timedelta

from flask import jsonify, render_template, request
from flask_login import current_user, login_required

from fitness_service import FitnessService
from models import FitnessActivity, FitnessDevice, FitnessPairingCode, db

ALLOWED_SOURCES = {"manual", "apple_health", "health_connect", "garmin", "amazfit", "xiaomi", "strava", "watch"}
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
        devices = FitnessDevice.query.filter_by(user_id=current_user.id, is_active=True).order_by(FitnessDevice.created_at.desc()).all()
        payload["devices"] = [{"id": d.id, "name": d.device_name, "platform": d.platform, "last_sync_at": d.last_sync_at.isoformat() if d.last_sync_at else None} for d in devices]
        return jsonify(payload)

    @app.route('/api/fitness/import', methods=['POST'])
    @login_required
    @limiter.limit('20 per minute')
    def fitness_import():
        data = request.get_json(silent=True) or {}
        source = str(data.get('source') or 'manual').lower()
        if source not in ALLOWED_SOURCES:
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
        return jsonify({"status": "ok", "plan": plan, "local_ai": plan.get("generation_mode") == "local_ollama"})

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
