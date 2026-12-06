"""Fitness and recovery domain service for RitualOS.

Uses locally hosted Ollama when configured; deterministic plans remain available
when the local model is offline. No external paid model is called here.
"""
from __future__ import annotations

import json
import ipaddress
import os
import re
from datetime import date, datetime, timedelta
from typing import Any
from urllib.parse import urlparse

import requests

from models import DailyLog, FitnessActivity, FitnessPlanFeedback, FitnessTrainingPlan, db


class FitnessPlanError(ValueError):
    pass


class FitnessService:
    QUALITY_TYPES = {"interval", "tempo", "fartlek"}
    RUN_TYPES = {"easy", "recovery", "interval", "tempo", "fartlek", "long_run"}
    FEEDBACK_LABELS = {
        "completed_easy": "Concluído — mais fácil que o esperado",
        "completed_as_planned": "Concluído — como planejado",
        "completed_hard": "Concluído — mais difícil que o esperado",
        "skipped": "Não realizado",
    }

    @classmethod
    def feedback_summary(cls, user_id: int, since: date | None = None) -> dict[str, int]:
        since = since or (date.today() - timedelta(days=28))
        rows = FitnessPlanFeedback.query.filter(
            FitnessPlanFeedback.user_id == user_id,
            FitnessPlanFeedback.session_date >= since,
            FitnessPlanFeedback.session_date <= date.today(),
        ).order_by(FitnessPlanFeedback.created_at.desc(), FitnessPlanFeedback.id.desc()).all()
        # A user may rate the same calendar session on multiple versions of a plan.
        # Count only the latest report for that date so duplicate plans cannot trip the threshold.
        latest_by_date = {}
        for row in rows:
            latest_by_date.setdefault(row.session_date, row.response)
        return {
            "reported_sessions": len(latest_by_date),
            "hard_sessions": sum(response == "completed_hard" for response in latest_by_date.values()),
            "easy_sessions": sum(response == "completed_easy" for response in latest_by_date.values()),
            "skipped_sessions": sum(response == "skipped" for response in latest_by_date.values()),
        }

    @staticmethod
    def purge_expired_feedback(keep_days: int = 28) -> int:
        """Delete categorical feedback outside the adaptation window."""
        cutoff = date.today() - timedelta(days=keep_days)
        deleted = FitnessPlanFeedback.query.filter(FitnessPlanFeedback.session_date < cutoff).delete(synchronize_session=False)
        db.session.commit()
        return deleted

    @classmethod
    def feedback_for_plan(cls, user_id: int, plan_id: int) -> dict[str, str]:
        rows = FitnessPlanFeedback.query.filter_by(user_id=user_id, plan_id=plan_id).all()
        return {row.session_date.isoformat(): row.response for row in rows}

    @classmethod
    def adaptation_summary(cls, context: dict[str, Any]) -> dict[str, Any]:
        """Explain factual inputs used, never expose hidden model reasoning."""
        today = date.today()
        week = [item for item in context.get("activities_28d", [])
                if date.fromisoformat(item["date"]) >= today - timedelta(days=6)]
        metrics = context.get("metrics") or {}
        rituals = context.get("ritual_context") or {}
        feedback = context.get("feedback") or {}
        reasons = []
        if week:
            reasons.append(f"{len(week)} atividades registradas nos últimos 7 dias, excluindo Strava.")
        else:
            reasons.append("Sem atividades não-Strava registradas nos últimos 7 dias.")
        provenance = metrics.get("provenance") or {}
        if metrics.get("recovery_score") is not None:
            origin = "informado pela fonte" if metrics.get("recovery_origin") == "provider" else "estimativa orientativa do RitualOS"
            when = provenance.get("date")
            source = provenance.get("source")
            detail = f" ({source}" if source else ""
            detail += f", {when}" if when else ""
            detail += ")" if detail else ""
            reasons.append(f"Indicador de recuperação {metrics['recovery_score']}% — {origin}{detail}.")
        else:
            reasons.append("Sem sinal recente suficiente para estimar recuperação.")
        if rituals.get("mood"):
            mood = "dia difícil" if rituals["mood"] == "hard" else "check-in normal"
            reasons.append(f"Check-in de hoje: {mood}.")
        if feedback.get("reported_sessions"):
            reasons.append(f"Feedback recente: {feedback['reported_sessions']} sessões; {feedback['hard_sessions']} relatadas como mais difíceis que o esperado.")
        if feedback.get("hard_sessions", 0) >= 2:
            reasons.append("Dois ou mais relatos difíceis orientam uma nova versão mais conservadora; o feedback não altera planos existentes.")
        confidence = "limitada" if len(week) < 3 or metrics.get("recovery_score") is None else "moderada"
        return {
            "basis": reasons,
            "confidence": confidence,
            "disclaimer": "São sinais e autorrelatos do seu histórico, não diagnóstico nem explicação interna da IA. Revise o plano antes de segui-lo.",
        }

    @staticmethod
    def activity_payload(activity: FitnessActivity) -> dict[str, Any]:
        payload = {
            "id": activity.id,
            "date": activity.activity_date.isoformat(),
            "activity_type": activity.activity_type,
            "duration_minutes": activity.duration_minutes,
            "distance_km": activity.distance_km,
            "avg_hr": activity.avg_hr,
            "max_hr": activity.max_hr,
            "rpe": activity.rpe,
            "source": activity.source,
            "device_name": activity.device_name,
        }
        return payload

    @staticmethod
    def purge_expired_strava_data() -> int:
        """Purge legacy Strava rows beyond the policy limit; live sync stores none."""
        cutoff = datetime.utcnow() - timedelta(days=7)
        deleted = FitnessActivity.query.filter(
            FitnessActivity.source == "strava",
            FitnessActivity.created_at < cutoff,
        ).delete(synchronize_session=False)
        if deleted:
            db.session.commit()
        return deleted

    @classmethod
    def dashboard_data(cls, user_id: int) -> dict[str, Any]:
        cls.purge_expired_strava_data()
        today = date.today()
        activities = FitnessActivity.query.filter(
            FitnessActivity.user_id == user_id,
            FitnessActivity.source != "strava",
            FitnessActivity.activity_date >= today - timedelta(days=27),
            FitnessActivity.activity_date <= today,
        ).order_by(FitnessActivity.activity_date.desc(), FitnessActivity.id.desc()).all()
        recent = [cls.activity_payload(a) for a in activities]
        last_7 = [a for a in activities if a.activity_date >= today - timedelta(days=6)]
        prior_7 = [a for a in activities if today - timedelta(days=13) <= a.activity_date < today - timedelta(days=6)]
        load_7 = sum((a.rpe or 5) * (a.duration_minutes or 0) for a in activities if a.activity_date >= today - timedelta(days=6))
        load_prior = sum((a.rpe or 5) * (a.duration_minutes or 0) for a in activities if today - timedelta(days=13) <= a.activity_date < today - timedelta(days=6))
        latest = FitnessActivity.query.filter(
            FitnessActivity.user_id == user_id,
            FitnessActivity.source != "strava",
        ).order_by(FitnessActivity.activity_date.desc(), FitnessActivity.id.desc()).first()
        metrics = latest.to_dict() if latest else {}
        recovery_was_reported = metrics.get("recovery_score") is not None
        daily_log = DailyLog.query.filter_by(user_id=user_id, date=today).first()
        ritual_context = {
            "mood": daily_log.mood if daily_log else None,
            "completed_micro_actions": len(daily_log.completed_actions) if daily_log else 0,
        }
        recovery = metrics.get("recovery_score")
        if recovery is None:
            recovery = cls.estimate_recovery(metrics, load_7, load_prior)
        metrics["recovery_origin"] = "provider" if recovery_was_reported else ("ritualos_estimate" if recovery is not None else None)
        metrics["provenance"] = ({
            "source": latest.source,
            "device_name": latest.device_name,
            "date": latest.activity_date.isoformat() if latest.activity_date else None,
            "received_at": latest.created_at.isoformat() if latest.created_at else None,
        } if latest else None)
        status = ("Dados insuficientes" if recovery is None else
                  "Pronto para construir" if recovery >= 70 else
                  "Priorize recuperação" if recovery < 45 else "Mantenha o equilíbrio")
        return {
            "today": today.isoformat(),
            "metrics": {**metrics, "recovery_score": recovery, "status_label": status,
                        "score_note": "Indicador orientativo RitualOS; não é diagnóstico nem equivale ao índice do fabricante."},
            "ritual_context": ritual_context,
            "summary": {
                "sessions_7d": len(last_7),
                "minutes_7d": sum(a.duration_minutes or 0 for a in last_7),
                "distance_km_7d": round(sum(a.distance_km or 0 for a in last_7), 1),
                "load_7d": round(load_7, 1),
                "load_previous_7d": round(load_prior, 1),
                "load_ratio": round(load_7 / load_prior, 2) if load_prior else None,
            },
            "recent_activities": recent[:12],
            # Strava activity bodies are returned only by the explicit live sync
            # endpoint and are never persisted in this dashboard response.
            "strava_activities": [],
            "sources": sorted({a["source"] for a in recent}),
        }

    @staticmethod
    def estimate_recovery(metrics: dict[str, Any], load_7: float, load_prior: float) -> int | None:
        """Transparent, bounded readiness proxy; it is not a medical measurement."""
        has_signal = any(metrics.get(key) is not None for key in ("sleep_hours", "hrv_ms", "resting_hr")) or load_7 > 0
        if not has_signal:
            return None
        score = 72
        sleep = metrics.get("sleep_hours")
        if sleep is not None:
            score += max(-18, min(12, round((float(sleep) - 7.5) * 8)))
        hrv = metrics.get("hrv_ms")
        baseline_hrv = metrics.get("baseline_hrv_ms")
        if hrv and baseline_hrv and float(baseline_hrv) > 0:
            score += max(-15, min(8, round((float(hrv) / float(baseline_hrv) - 1) * 40)))
        rhr = metrics.get("resting_hr")
        baseline_rhr = metrics.get("baseline_resting_hr")
        if rhr is not None and baseline_rhr is not None:
            score -= max(0, min(15, (float(rhr) - float(baseline_rhr)) * 2))
        if load_prior > 0 and load_7 / load_prior > 1.35:
            score -= min(15, round((load_7 / load_prior - 1.35) * 30))
        return int(max(20, min(95, score)))

    @classmethod
    def context(cls, user_id: int) -> dict[str, Any]:
        today = date.today()
        rows = FitnessActivity.query.filter(
            FitnessActivity.user_id == user_id,
            FitnessActivity.source != "strava",
            FitnessActivity.activity_date >= today - timedelta(days=27),
            FitnessActivity.activity_date <= today,
        ).order_by(FitnessActivity.activity_date.desc()).limit(30).all()
        dash = cls.dashboard_data(user_id)
        return {
            "today": today.isoformat(),
            "activities_28d": [cls.activity_payload(row) for row in rows],
            "summary": dash["summary"],
            "metrics": dash["metrics"],
            "ritual_context": dash["ritual_context"],
            "feedback": cls.feedback_summary(user_id),
            "objective": "condicionamento geral e consistência; solicitar objetivo específico ao usuário",
        }

    @classmethod
    def fallback_plan(cls, context: dict[str, Any], week_start: date) -> dict[str, Any]:
        metrics = context.get("metrics") or {}
        recovery = int(metrics.get("recovery_score") or 65)
        recent = context.get("activities_28d") or []
        sessions = len([a for a in recent if date.fromisoformat(a["date"]) >= date.today() - timedelta(days=7)])
        mood = (context.get("ritual_context") or {}).get("mood")
        feedback = context.get("feedback") or {}
        repeated_hard_feedback = feedback.get("hard_sessions", 0) >= 2
        conservative = recovery < 50 or sessions >= 6 or mood == "hard" or repeated_hard_feedback
        run_duration = 25 if conservative else 35
        strength_duration = 20 if conservative else 30
        days = [
            {"weekday": "Segunda", "type": "easy", "session_role": "cardio", "name": "Base confortável", "duration_minutes": run_duration, "intensity": "RPE 3–4/10", "details": "Movimento leve e contínuo; mantenha conversa confortável."},
            {"weekday": "Terça", "type": "strength", "session_role": "strength", "name": "Força geral A", "duration_minutes": strength_duration, "intensity": "RPE 5–6/10", "details": "Agachamento assistido, ponte de quadril, remada e core; 2–3 séries de 8–12 repetições, sem chegar à falha."},
            {"weekday": "Quarta", "type": "recovery", "session_role": "recovery", "name": "Recuperação ativa", "duration_minutes": 20, "intensity": "RPE 2–3/10", "details": "Caminhada fácil ou mobilidade escolhida pelo usuário."},
            {"weekday": "Quinta", "type": "interval" if not conservative else "easy", "session_role": "cardio", "name": "Ritmo controlado", "duration_minutes": 25 if not conservative else 20, "intensity": "RPE 6/10" if not conservative else "RPE 3–4/10", "details": "Se estiver bem: 4 blocos de 2 min moderados com 2 min fáceis; caso contrário, mantenha tudo leve."},
            {"weekday": "Sexta", "type": "rest", "session_role": "rest", "name": "Descanso", "duration_minutes": 0, "intensity": "Livre", "details": "Descanso; caminhada leve opcional."},
            {"weekday": "Sábado", "type": "long_run", "session_role": "cardio", "name": "Sessão contínua", "duration_minutes": 35 if not conservative else 25, "intensity": "RPE 3–4/10", "details": "Corrida/caminhada leve; não aumente simultaneamente duração e intensidade."},
            {"weekday": "Domingo", "type": "strength", "session_role": "strength", "name": "Força geral B", "duration_minutes": 20 if not conservative else 15, "intensity": "RPE 4–5/10", "details": "Movimentos controlados para quadril, panturrilha e tronco; 2 séries de 10 repetições, sem dor."},
        ]
        return {
            "title": "Plano RitualOS — semana equilibrada",
            "week_start": week_start.isoformat(),
            "goal": context.get("objective"),
            "phase": "base",
            "summary": "Plano conservador baseado nos dados disponíveis. Ajuste ao seu histórico e à orientação profissional.",
            "safety_notes": ["Interrompa se houver dor aguda, tontura ou mal-estar.", "Aumente carga ou duração gradualmente, sem compensar sessões perdidas.", "O plano é informativo e não substitui avaliação de profissional de saúde ou treinador."],
            "days": days,
            "generation_mode": "deterministic_fallback",
        }

    @classmethod
    def _call_local_model(cls, context: dict[str, Any], goal: str) -> dict[str, Any] | None:
        endpoint = os.getenv("TRAINING_AGENT_URL") or os.getenv("LOCAL_AI_URL") or "http://127.0.0.1:11434/api/generate"
        host = (urlparse(endpoint).hostname or "").lower()
        try:
            address = ipaddress.ip_address(host)
            is_local = address.is_loopback or address.is_private or address.is_link_local
        except ValueError:
            # Single-label names such as an Ollama service on a private Docker network.
            is_local = host == "localhost" or host.endswith(".localhost") or (bool(host) and "." not in host)
        if not is_local:
            return None
        model = os.getenv("TRAINING_AGENT_MODEL", "qwen2.5:1.5b")
        prompt = f"""Você é o agente de treino do RitualOS. Use SOMENTE o contexto fornecido. Não invente medições nem diagnostique.
Crie uma semana de 7 dias com exatamente 3 sessões cardio, 2 sessões de força, 1 bloco recovery e 1 dia rest. No máximo 2 sessões de qualidade. Mantenha datas relativas ao início da semana {context['week_start']}.
Objetivo declarado: {goal[:240]}. Contexto recente: {json.dumps(context, ensure_ascii=False)[:6000]}.
Responda APENAS JSON com: title, summary, phase (base|building|recovery), safety_notes (array), days (array com exatamente 7 objetos, cada um contendo weekday, type, session_role, name, duration_minutes, intensity, details). type deve ser easy|recovery|interval|tempo|fartlek|long_run|strength|rest e role cardio|strength|recovery|rest.
Regras: progresso conservador, RPE 1-10, força com séries/repetições ou dose explícita, aquecimento/desaquecimento quando aplicável; dor, doença, lesão ou sinais de alerta não devem ser tratados como diagnóstico. Não prescreva carga máxima nem treino até falha. Se o contexto trouxer dois ou mais relatos de sessão concluída como 'mais difícil que o esperado', mantenha recuperação e monte uma nova semana mais conservadora. Relatos são autorrelato. Não exponha raciocínio interno: o servidor apresenta separadamente os fatos de contexto usados."""
        try:
            response = requests.post(endpoint, json={
                "model": model, "prompt": prompt, "stream": False,
                "format": "json",
                "options": {"temperature": 0.15, "num_predict": 1400, "num_ctx": 8192},
            }, timeout=int(os.getenv("TRAINING_AGENT_TIMEOUT", "90")))
            response.raise_for_status()
            raw = response.json().get("response", "")
            plan = json.loads(raw)
            plan["generation_mode"] = "local_ollama"
            return plan
        except (requests.RequestException, ValueError, TypeError, json.JSONDecodeError):
            return None

    @classmethod
    def validate_plan(cls, plan: dict[str, Any], week_start: date) -> dict[str, Any]:
        if not isinstance(plan, dict) or not isinstance(plan.get("days"), list) or len(plan["days"]) != 7:
            raise FitnessPlanError("O plano precisa conter sete dias.")
        roles = {"cardio", "strength", "recovery", "rest"}
        types = cls.RUN_TYPES | {"strength", "rest"}
        normalized = []
        weekday_names = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"]
        for idx, day in enumerate(plan["days"]):
            if not isinstance(day, dict):
                raise FitnessPlanError("Sessão inválida.")
            role, kind = str(day.get("session_role", "")).lower(), str(day.get("type", "")).lower()
            if role not in roles or kind not in types:
                raise FitnessPlanError("Tipo de sessão desconhecido.")
            duration = int(float(day.get("duration_minutes") or 0))
            if duration < 0 or duration > 240:
                raise FitnessPlanError("Duração inválida.")
            normalized.append({
                "date": (week_start + timedelta(days=idx)).isoformat(),
                "weekday": weekday_names[idx],
                "type": kind, "session_role": role,
                "name": str(day.get("name") or "Sessão")[:100],
                "duration_minutes": duration,
                "intensity": str(day.get("intensity") or "RPE 3–5/10")[:100],
                "details": str(day.get("details") or "")[:1200],
            })
        if sum(d["session_role"] == "cardio" for d in normalized) > 5 or sum(d["session_role"] == "strength" for d in normalized) > 4:
            raise FitnessPlanError("Distribuição semanal excede limites seguros.")
        if (sum(d["session_role"] == "cardio" for d in normalized) != 3
                or sum(d["session_role"] == "strength" for d in normalized) != 2
                or sum(d["session_role"] == "rest" for d in normalized) != 1
                or sum(d["session_role"] == "recovery" for d in normalized) != 1):
            raise FitnessPlanError("O plano deve ter 3 sessões cardio, 2 de força, 1 recuperação e 1 descanso.")
        for day in normalized:
            if day["session_role"] == "strength" and day["type"] != "strength":
                raise FitnessPlanError("A sessão de força deve ser estruturada como força.")
            if day["session_role"] == "cardio" and day["type"] not in cls.RUN_TYPES:
                raise FitnessPlanError("A sessão cardio possui tipo incompatível.")
            if day["session_role"] == "rest" and day["type"] != "rest":
                raise FitnessPlanError("O dia de descanso não pode conter um treino.")
            if day["session_role"] == "recovery" and day["type"] != "recovery":
                raise FitnessPlanError("O bloco de recuperação deve ter tipo recovery.")
            if day["session_role"] == "strength" and not re.search(
                r"\b\d+(?:[.–-]\d+)?\s*(?:séries|series|sets|reps|repetições|repeticoes)\b",
                day["details"], re.IGNORECASE,
            ):
                raise FitnessPlanError("Toda sessão de força deve informar séries ou repetições.")
        if sum(d["type"] in cls.QUALITY_TYPES for d in normalized) > 2:
            raise FitnessPlanError("O plano contém mais de duas sessões de qualidade.")
        plan["title"] = str(plan.get("title") or "Plano semanal RitualOS")[:120]
        plan["summary"] = str(plan.get("summary") or "Plano adaptado ao histórico informado.")[:1200]
        plan["phase"] = str(plan.get("phase") or "base")[:40]
        notes = plan.get("safety_notes") if isinstance(plan.get("safety_notes"), list) else []
        plan["safety_notes"] = [str(note)[:400] for note in notes[:5]] + [
            "Interrompa se houver dor aguda, tontura ou mal-estar.",
            "Plano informativo; não substitui treinador ou profissional de saúde.",
        ]
        plan["week_start"] = week_start.isoformat()
        plan["days"] = normalized
        return plan

    @classmethod
    def generate_plan(cls, user_id: int, goal: str = "condicionamento geral", force: bool = False) -> dict[str, Any]:
        today = date.today()
        week_start = today - timedelta(days=today.weekday())
        active = FitnessTrainingPlan.query.filter_by(user_id=user_id, is_active=True).order_by(FitnessTrainingPlan.created_at.desc()).first()
        if not force and active and active.week_start == week_start:
            try:
                return json.loads(active.plan_data)
            except (TypeError, ValueError):
                pass
        context = cls.context(user_id)
        context["objective"] = goal[:240]
        context["week_start"] = week_start.isoformat()
        model_context = dict(context)
        feedback = context.get("feedback") or {}
        if feedback.get("hard_sessions", 0) < 2:
            # Keep sub-threshold feedback out of model input rather than relying on prompt compliance.
            model_context["feedback"] = {
                "reported_sessions": 0, "hard_sessions": 0,
                "easy_sessions": 0, "skipped_sessions": 0,
            }
        candidate = cls._call_local_model(model_context, goal)
        if candidate is None:
            candidate = cls.fallback_plan(context, week_start)
            candidate["goal"] = goal[:240]
        try:
            plan = cls.validate_plan(candidate, week_start)
        except (FitnessPlanError, TypeError, ValueError):
            plan = cls.validate_plan(cls.fallback_plan(context, week_start), week_start)
            plan["goal"] = goal[:240]
            plan["generation_mode"] = "deterministic_fallback"
        plan["adaptation"] = cls.adaptation_summary(context)
        FitnessTrainingPlan.query.filter_by(user_id=user_id, is_active=True).update({"is_active": False})
        db.session.add(FitnessTrainingPlan(
            user_id=user_id, week_start=week_start, plan_data=json.dumps(plan, ensure_ascii=False),
            generation_mode=plan.get("generation_mode", "deterministic_fallback"), is_active=True,
        ))
        db.session.commit()
        return plan

    @staticmethod
    def current_plan(user_id: int) -> dict[str, Any] | None:
        row = FitnessTrainingPlan.query.filter_by(user_id=user_id, is_active=True).order_by(FitnessTrainingPlan.created_at.desc()).first()
        if not row:
            return None
        try:
            plan = json.loads(row.plan_data)
            plan["plan_id"] = row.id
            plan["feedback"] = FitnessService.feedback_for_plan(user_id, row.id)
            return plan
        except (TypeError, ValueError):
            return None
