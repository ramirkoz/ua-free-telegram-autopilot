from __future__ import annotations

import threading
from datetime import datetime, timezone

from .loghub import event
from .storage import now_iso


_PUBLISH_LOCK = threading.RLock()
_INSTALLED = False


def _latest_human_action(store, article_id: int) -> str:
    try:
        with store.connect() as con:
            row = con.execute(
                "SELECT action FROM editorial_actions WHERE article_id=? ORDER BY id DESC LIMIT 1",
                (int(article_id),),
            ).fetchone()
        return str(row[0] or "").strip().casefold() if row else ""
    except Exception:
        return ""


def _human_approved(store, article_id: int) -> bool:
    return _latest_human_action(store, article_id) in {"approve", "edit", "publish_now", "publish_attempt"}


def _enforce_terminal_human_rejects(store) -> int:
    """Re-assert explicit human rejects after any automatic recovery pass."""
    try:
        with store.connect() as con:
            rows = con.execute(
                """SELECT a.id
                   FROM articles a
                   JOIN editorial_actions ea ON ea.article_id=a.id
                   WHERE ea.id=(SELECT MAX(ea2.id) FROM editorial_actions ea2 WHERE ea2.article_id=a.id)
                     AND ea.action='reject'
                     AND (a.stage<>'ARCHIVED' OR a.decision<>'REJECT' OR a.blocked_by<>'NONE')"""
            ).fetchall()
            ids = [int(row[0]) for row in rows]
            if not ids:
                return 0
            marks = ",".join("?" for _ in ids)
            con.execute(
                f"""UPDATE articles SET stage='ARCHIVED',decision='REJECT',blocked_by='NONE',
                    last_error_code='',last_error_detail='',next_retry_at='',
                    status_detail=CASE WHEN status_detail='' THEN 'Відхилено редактором вручну' ELSE status_detail END
                    WHERE id IN ({marks})""",
                tuple(ids),
            )
            con.execute(
                f"""UPDATE jobs SET state='DONE',lease_owner='',lease_until='',error_code='HUMAN_REJECT',
                    error_detail='Explicit human reject is terminal',updated_at=? WHERE article_id IN ({marks})""",
                (now_iso(), *ids),
            )
        event("editorial", "RC102 terminal human rejects reasserted", count=len(ids))
        return len(ids)
    except Exception as exc:
        event("editorial", "RC102 terminal reject reassert failed", level=40, detail=str(exc)[:700])
        return 0


def _install_publisher_contract() -> None:
    from .publisher import Publisher

    original_can_publish_now = Publisher.can_publish_now
    original_publish_one = Publisher.publish_one

    def can_publish_now(self, channel_id: int, *, force: bool = False):
        if force or bool(getattr(self, "_rc102_force_publish", False)):
            channel = self.store.get_channel(channel_id)
            if channel is None:
                return False, "CHANNEL_MISSING"
            if not channel.enabled:
                return False, "CHANNEL_DISABLED"
            return True, "OK"
        return original_can_publish_now(self, channel_id)

    def publish_one(self, article_id: int, heartbeat=None, *, force: bool = False):
        approved = _human_approved(self.store, int(article_id))
        with _PUBLISH_LOCK:
            previous_force = bool(getattr(self, "_rc102_force_publish", False))
            previous_approval = bool(getattr(self, "_rc102_human_approved", False))
            try:
                self._rc102_force_publish = bool(force)
                # An operator may waive soft style/fit QA, never source and
                # delivery safety. Avoid global module monkeypatching: it
                # could also disable QA in a concurrent automated publisher.
                self._rc102_human_approved = bool(approved)
                if approved:
                    event("editorial", "HUMAN_APPROVE_OVERRIDE",
                          channel_id=int((self.store.get_article(article_id) or {"channel_id": 0})["channel_id"]),
                          article_id=int(article_id), source_safety="mandatory")
                result = original_publish_one(self, int(article_id), heartbeat=heartbeat)
            finally:
                self._rc102_human_approved = previous_approval
                self._rc102_force_publish = previous_force
        if approved:
            row = self.store.get_article(int(article_id))
            channel_id = int(row["channel_id"] if row is not None else 0)
            if result == "PUBLISHED":
                event("editorial", "HUMAN_PUBLISH_SUCCESS", channel_id=channel_id, article_id=int(article_id), result=result)
            else:
                event("editorial", "HUMAN_PUBLISH_BLOCKED", level=30, channel_id=channel_id, article_id=int(article_id), result=str(result))
        return result

    Publisher.can_publish_now = can_publish_now
    Publisher.publish_one = publish_one


def _install_ui_contract() -> None:
    import threading as _threading
    from tkinter import messagebox
    from .ui import MainWindow

    def editorial_publish_now(self):
        article_id = self._selected_editorial_article()
        if article_id is None:
            return
        try:
            self.review.approve(article_id)
        except Exception as exc:
            messagebox.showerror("Редакторська черга", str(exc), parent=self)
            return
        self.status.set(f"Публікую #{article_id} вручну…")

        def work():
            try:
                result = self.runtime.publisher.publish_one(article_id, force=True)
                self.review.record_publish_now(article_id, result)
                msg = f"Матеріал #{article_id}: {result}"
            except Exception as exc:
                msg = f"Помилка ручної публікації #{article_id}: {exc}"
            self.after(0, lambda: (
                self.status.set(msg), self.refresh_editorial_review(), self.refresh_history(), self.refresh_learning()
            ))

        _threading.Thread(target=work, daemon=True, name=f"V2-Editorial-Publish-{article_id}").start()

    original_reject = MainWindow.editorial_reject

    def editorial_reject(self):
        article_id = self._selected_editorial_article()
        original_reject(self)
        if article_id is not None:
            try:
                row = self.store.get_article(int(article_id))
                if row is not None and str(row["stage"]) == "ARCHIVED" and str(row["decision"]) == "REJECT":
                    self.editorial_tree.delete(str(article_id))
            except Exception:
                pass

    MainWindow.editorial_publish_now = editorial_publish_now
    MainWindow.editorial_reject = editorial_reject


def _install_recovery_contract() -> None:
    from .hardened_storage import HardenedV2Store
    from .ready_backlog import ReadyBacklogStore

    original_hardened_maintenance = HardenedV2Store.run_startup_maintenance
    original_recover_nonrequired = ReadyBacklogStore._recover_nonrequired_media_backlog

    def hardened_maintenance(self):
        stats = original_hardened_maintenance(self)
        stats["terminal_human_rejects_reasserted"] = _enforce_terminal_human_rejects(self)
        try:
            stats["human_approvals_reconciled"] = dict(self.reconcile_human_approved_unpublished())
        except Exception as exc:
            stats["human_approvals_reconciled"] = {"error": str(exc)[:700]}
        return stats

    def recover_nonrequired(self):
        changed = original_recover_nonrequired(self)
        _enforce_terminal_human_rejects(self)
        try:
            self.reconcile_human_approved_unpublished()
        except Exception as exc:
            event("editorial", "RC107 approval reconciliation failed after media recovery", level=40, detail=str(exc)[:700])
        return changed

    HardenedV2Store.run_startup_maintenance = hardened_maintenance
    ReadyBacklogStore._recover_nonrequired_media_backlog = recover_nonrequired


def _install_supervisor_contract() -> None:
    from .ready_backlog import ReadyBacklogSupervisor
    from .supervisor import Incident

    original_build_snapshot = ReadyBacklogSupervisor.build_snapshot
    original_evaluate = ReadyBacklogSupervisor.evaluate

    def build_snapshot(self):
        # Preserve ready_blockers, ready_publishable and ready_permanent_blocked from the canonical snapshot.
        snapshot = original_build_snapshot(self)
        stats_all = dict(snapshot.get("channel_stats") or {})
        with self.store.connect() as con:
            for channel_id, raw in list(stats_all.items()):
                stats = dict(raw or {})
                approval = self.store.human_approved_summary(int(channel_id))
                stats["human_approved_pending"] = int(approval.get("total_unpublished") or 0)
                stats["human_approved_oldest_at"] = str(approval.get("oldest_at") or "")
                stats["human_approved_total_unpublished"] = int(approval.get("total_unpublished") or 0)
                stats["human_approved_ready"] = int(approval.get("ready") or 0)
                stats["human_approved_media_blocked"] = int(approval.get("media_blocked") or 0)
                stats["human_approved_quality_blocked"] = int(approval.get("quality_blocked") or 0)
                stats["human_approved_unknown_delivery"] = int(approval.get("unknown_delivery") or 0)
                stats["human_approved_other_blocked"] = int(approval.get("other_blocked") or 0)
                stats_all[str(channel_id)] = stats
        snapshot["channel_stats"] = stats_all
        return snapshot

    def evaluate(self, snapshot, cfg=None):
        incidents = list(original_evaluate(self, snapshot, cfg))
        now = datetime.now(timezone.utc).timestamp()
        for cid, stats in dict(snapshot.get("channel_stats") or {}).items():
            pending = int(stats.get("human_approved_pending") or 0)
            oldest = self._parse_iso(str(stats.get("human_approved_oldest_at") or ""))
            age = max(0.0, now - oldest) if oldest is not None else 0.0
            if pending > 0 and age >= 300.0:
                name = str(stats.get("name") or cid)
                incidents.append(Incident(
                    "WARNING",
                    f"APPROVED_NOT_PUBLISHED_{cid}",
                    f"Погоджений редактором матеріал у «{name}» не опубліковано",
                    f"human_approved_pending={pending}; oldest_age={int(age)//60} хв; ready={stats.get('human_approved_ready',0)}; media={stats.get('human_approved_media_blocked',0)}; quality={stats.get('human_approved_quality_blocked',0)}; unknown_delivery={stats.get('human_approved_unknown_delivery',0)}.",
                ))
        return incidents

    ReadyBacklogSupervisor.build_snapshot = build_snapshot
    ReadyBacklogSupervisor.evaluate = evaluate


def _install_ai_efficiency_contract() -> None:
    from . import editorial as ed
    from .domain import Decision
    from .commercial_reader_256 import COMMERCIAL_READER_RULE_256, commercial_reader_veto_256
    from .commercial_topic_balance_258 import commercial_topic_advisory_258
    from .editorial_human_calibration_236 import calibrated_editorial_role
    from .editorial_feedback_2310 import calibrated_feedback_2310

    # v2.3.21 P0: the old RC102 monkeypatch silently replaced the complete
    # modern calibrated selector (2.3.20 human feedback/second opinion) in LIVE.
    # Keep the combined fallback for uncalibrated channels only; use the real
    # current source-grounded selector for operator-calibrated channels.
    modern_editorial_select = ed.EditorialEngine._select_editorial

    def combined_select(self, channel, article):
        from .virality_2369 import applies
        if applies(channel) or calibrated_editorial_role(channel):
            return modern_editorial_select(self, channel, article)
        p = channel.policy
        learning = self.learning.topic_assessment(channel.id, article)
        if learning.hard_suppress:
            reason = (
                f"LEARNING_ADMIN_DISLIKE: very close recent editor-disliked story #{learning.matched_article_id}; "
                f"similarity={learning.matched_similarity:.2f}"
            )
            event("learning", "topic hard suppress", channel_id=channel.id, article_id=int(ed._v(article, "id", 0) or 0), detail=reason)
            return ed.EditorialOutcome(Decision.REJECT, reason=reason, fit_score=0)
        topic_memory = self.learning.topic_memory_block(channel.id, article)
        commercial = ed._is_commercial_editorial(channel)
        calibrated_role = calibrated_editorial_role(channel)
        commercial_rule = COMMERCIAL_READER_RULE_256 if commercial and not calibrated_role else ""
        commercial_mix = (
            commercial_topic_advisory_258(self.store, channel.id, article)
            if commercial and not calibrated_role else ""
        )
        if calibrated_role:
            from .editorial_owner_235 import SCIENCE_GUIDANCE_235, CREATIVE_GUIDANCE_235
            owner_guidance = SCIENCE_GUIDANCE_235 if calibrated_role == "science" else CREATIVE_GUIDANCE_235
            prompt = f"""{owner_guidance}
Ти редактор Telegram-каналу. Визнач, чи це НОВА, конкретна,
цікава і перевірена інформація у тематиці каналу. Не вимагай надзвичайного
прориву, масового впливу, продажів або вірусного ефекту. Для CTRL+UA:
наука, космос, ШІ, кібербезпека, робототехніка, цікаві технології. Для
ПРОДАНО!: дизайн, незвичайний товар, продукт, креативна концепція,
винахідлива функція, упаковка чи маркетинг. Рутинні пресрелізи, реклама
без цікавої ідеї, дублі та непрофільні історії не потрібні. Оціни ТІЛЬКИ
реальні підтверджені факти з SOURCE, не вигадуй інтерес чи наслідки.
PURPOSE: {p.purpose}
AUDIENCE: {p.audience}
SELECTION: {p.selection_rules}
EXCLUSIONS: {p.rejection_rules}
EXTRA: {p.selector_extra_prompt}
{topic_memory}
{calibrated_feedback_2310(calibrated_role)}
SOURCE NAME: {ed._clean(ed._v(article, 'source_name', ''), 300)}
SOURCE TITLE: {ed._clean(ed._v(article, 'title', ''), 700)}
SOURCE:
{ed._source_pack(article, 3600)}
Поле decision — рівно "publish" або "reject". Відповідай ТІЛЬКИ JSON: {{"decision":"publish","fit_score":0,
"reason":"конкретна причина","angle":"кут новини"}}"""
        else:
            prompt = f"""Ти CHANNEL-FIT + EDITORIAL-VALUE SELECTOR Telegram-автопілота RC102. Зроби ОДНЕ рішення одним викликом.
PURPOSE: {p.purpose}\nAUDIENCE: {p.audience}\nSELECTION: {p.selection_rules}\nEXCLUSIONS: {p.rejection_rules}\nEXTRA: {p.selector_extra_prompt}
{topic_memory}
{commercial_rule}
{commercial_mix}
SOURCE NAME: {ed._clean(ed._v(article, 'source_name', ''), 300)}\nSOURCE TITLE: {ed._clean(ed._v(article, 'title', ''), 700)}\nSOURCE:\n{ed._source_pack(article, 3600)}
Оціни channel fit і value одночасно. Усі оцінки 0..100. Навіть для reject поверни всі поля.
Поверни ТІЛЬКИ JSON: {{"decision":"publish" або "reject","fit_score":0,"reason":"коротко","angle":"кут","topic_tags":["..."],"novelty":0,"consequence_or_insight":0,"mechanism":0,"reader_payoff":0,"retellability":0,"concrete_stakes":0,"why_now":0,"curiosity_only":false,"commercial_mechanism":0,"consumer_behavior":0,"creative_execution":0,"measurable_result":0,"strategic_transferability":0,"general_interest":0,"culture_signal":0,"surprise_or_conflict":0,"consumer_relevance":0,"story_class":"other","shareable_to_friend":false,"share_hook_quote":"","product_only":false}}"""

        required = (() if calibrated_role else (
            ("commercial_mechanism", "consumer_behavior", "creative_execution", "measurable_result", "strategic_transferability", "why_now", "general_interest", "retellability", "culture_signal", "surprise_or_conflict", "consumer_relevance")
            if commercial else
            ("novelty", "consequence_or_insight", "mechanism", "reader_payoff", "retellability", "concrete_stakes", "why_now")
        ))

        def parse(raw: str):
            obj = ed._parse_json(raw)
            decision = str(obj.get("decision") or "").casefold()
            if decision not in {"publish", "reject"}:
                raise ValueError("invalid decision")
            if decision == "publish":
                missing = [key for key in required if key not in obj]
                if missing:
                    raise ValueError("missing combined editorial metrics: " + ",".join(missing))
                for key in required:
                    obj[key] = max(0, min(100, int(float(obj.get(key, 0) or 0))))
            return obj

        result = self.gateway.run(
            prompt,
            validator=parse,
            max_output_tokens=170 if calibrated_role else 260,
            timeout_seconds=25,
            allowed_providers=("gemini", "nvidia", "groq", "cloudflare"),
            purpose="editorial_selector",
        )
        fit = parse(result.text)
        raw_score = max(0, min(100, int(fit.get("fit_score", 0) or 0)))
        if commercial and fit["decision"] == "publish" and raw_score < 60:
            event("editorial", "normalized contradictory sold fit score", level=30, channel_id=channel.id, article_id=int(ed._v(article, "id", 0) or 0), raw_fit=raw_score, normalized_fit=60)
            raw_score = 60
        score = max(0, min(100, raw_score + int(learning.fit_adjustment)))
        if fit["decision"] == "reject":
            return ed.EditorialOutcome(Decision.REJECT, reason=ed._clean(fit.get("reason"), 600), fit_score=score, provider=result.provider, model=result.model)

        if calibrated_role:
            # This is the actually installed RC102 runtime selector override,
            # not the dormant fallback in editorial.py. Human-labelled
            # channels must not be vetoed again by broad-value scoring.
            return ed.EditorialOutcome(
                Decision.PUBLISH,
                reason=f"HUMAN_EDITORIAL_236_PASS role={calibrated_role}; fit={score}",
                angle=ed._clean(fit.get("angle"), 500), fit_score=score,
                provider=result.provider, model=result.model,
            )

        if commercial:
            value = dict(fit)
            value["reason"] = ed._clean(fit.get("reason"), 420)
            allowed, code, value_score = self._sold_value_allowed(value, score, ed._editorial_thresholds(channel))
            # 2.2.56 is a reader-interest proof gate, never a source/domain ban.
            if allowed:
                reader_veto = commercial_reader_veto_256(article, value)
                if reader_veto:
                    event("editorial", "sold broad audience catalog rejected",
                          channel_id=channel.id, article_id=int(ed._v(article, "id", 0) or 0),
                          story_class=str(value.get("story_class", "")),
                          source_quote=str(value.get("share_hook_quote", ""))[:180],
                          reason=reader_veto)
                    allowed, code = False, reader_veto.split(":")[0]
            profile = "commercial"
            prefix = "SOLD_VALUE"
        else:
            value_keys = ("novelty", "consequence_or_insight", "mechanism", "reader_payoff", "retellability", "concrete_stakes", "why_now")
            value = {key: max(0, min(100, int(float(fit.get(key, 0) or 0)))) for key in value_keys}
            value["curiosity_only"] = bool(fit.get("curiosity_only", False))
            value["reason"] = ed._clean(fit.get("reason"), 420)
            allowed, code, value_score = self._value_allowed(value, score, ed._editorial_thresholds(channel))
            profile = "standard"
            prefix = "EDITORIAL_VALUE"
        event("ai", "RC102 fit/value combined", channel_id=channel.id, article_id=int(ed._v(article, "id", 0) or 0), profile=profile)
        if not allowed:
            return ed.EditorialOutcome(Decision.REJECT, reason=f"{prefix}_REJECT score={value_score}; code={code}; " + ed._clean(value.get("reason"), 420), fit_score=score, editorial_value_score=value_score, provider=result.provider, model=result.model)
        return ed.EditorialOutcome(Decision.PUBLISH, reason=f"{prefix}_PASS score={value_score}; lane={code}; fit={score}; learning={learning.fit_adjustment:+d}", angle=ed._clean(fit.get("angle"), 500), fit_score=score, editorial_value_score=value_score, provider=result.provider, model=result.model)

    ed.EditorialEngine._select_editorial = combined_select


def install_runtime_contracts() -> None:
    global _INSTALLED
    if _INSTALLED:
        return
    _install_publisher_contract()
    _install_ui_contract()
    _install_recovery_contract()
    _install_supervisor_contract()
    _install_ai_efficiency_contract()
    _INSTALLED = True
