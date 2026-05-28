"""User memory layer — trips, place interactions, and enriched context for chat agent."""

import json
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from ai_travel_agent.db.models import ChatMessage, ChatSession, User


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _uuid() -> str:
    return str(uuid.uuid4())


def _embed(text_content: str) -> list[float] | None:
    """Generate embedding via OpenAI ada-002. Returns None on failure."""
    try:
        import os
        from openai import OpenAI
        client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
        response = client.embeddings.create(
            model="text-embedding-ada-002",
            input=text_content,
        )
        return response.data[0].embedding
    except Exception:
        return None


def _group_resolved_by_category(positives: list[str], negatives: list[str]) -> dict[str, tuple[list, list]]:
    """Group resolved tags by vocabulary category for readable prompt injection."""
    from ai_travel_agent.api.preference_tags import PREFERENCE_TAGS
    result: dict[str, tuple[list, list]] = {}
    for cat, tags in PREFERENCE_TAGS.items():
        tag_set = set(tags)
        cat_likes = [t for t in positives if t in tag_set]
        cat_avoids = [t for t in negatives if t in tag_set]
        if cat_likes or cat_avoids:
            result[cat] = (cat_likes, cat_avoids)
    return result


class UserMemoryStore:
    """
    Bundles all user-scoped memory operations:
      - past trips (structured + semantic)
      - place interactions (HITL reactions)
      - session message loading
      - enriched context string for chat agent
    """

    # ── READ ────────────────────────────────────────────────────────────────

    def get_user_context(self, db: Session, user_id: str) -> dict:
        """
        Load all user memory into a structured dict.
        Used by chat agent to personalize responses.
        """
        user = db.query(User).filter_by(id=user_id).first()
        if not user:
            return {}

        preferences = dict(user.preferences_json or {})
        past_trips = self._get_recent_trips(db, user_id, limit=5)
        place_history = self._get_place_history(db, user_id, limit=50)

        from ai_travel_agent.db.user_repo import get_inferred_profile
        inferred_profile = get_inferred_profile(db, user_id=user_id)

        return {
            "name": user.name or "",
            "preferences": preferences,
            "past_trips": past_trips,
            "place_history": place_history,
            "inferred_profile": inferred_profile,
        }

    def format_context_for_prompt(self, context: dict) -> str | None:
        """Build enriched user profile string injected into chat system prompt."""
        if not context:
            return None

        lines = []
        name = context.get("name", "")
        if name:
            lines.append(f"User's name: {name}.")

        inferred = context.get("inferred_profile", {})
        resolved = inferred.get("resolved", {}) if inferred else {}

        if resolved.get("positives") or resolved.get("negatives"):
            # Use rich inferred profile
            by_cat = _group_resolved_by_category(resolved["positives"], resolved["negatives"])
            for cat, (likes, avoids) in by_cat.items():
                parts = []
                if likes:
                    parts.append(f"prefers {', '.join(likes)}")
                if avoids:
                    parts.append(f"avoids {', '.join(avoids)}")
                if parts:
                    lines.append(f"{cat.capitalize()}: {'; '.join(parts)}.")
            liked_ex = [f"{e['name']} ({e['destination']})" for e in resolved.get("exemplars_liked", [])[:2]]
            disliked_ex = [f"{e['name']} ({e['destination']})" for e in resolved.get("exemplars_disliked", [])[:2]]
            if liked_ex:
                lines.append(f"Style refs — enjoyed: {', '.join(liked_ex)}.")
            if disliked_ex:
                lines.append(f"Strongly dislikes: {', '.join(disliked_ex)}.")
        else:
            # Fallback to flat prefs
            prefs = context.get("preferences", {})
            if prefs.get("travel_style"):
                lines.append(f"Travel style: {prefs['travel_style']}.")
            if prefs.get("interests"):
                lines.append(f"Interests: {prefs['interests']}.")
            if prefs.get("preferred_accommodation"):
                lines.append(f"Prefers: {prefs['preferred_accommodation']} accommodation.")
            if prefs.get("typical_budget_per_day"):
                lines.append(f"Typical budget: {prefs['typical_budget_per_day']} per day.")
            if prefs.get("special_preferences"):
                lines.append(f"Special needs: {prefs['special_preferences']}.")
            place_history = context.get("place_history", {})
            if place_history.get("loved"):
                loved = ", ".join(place_history["loved"][:5])
                lines.append(f"Previously loved: {loved}.")
            if place_history.get("rejected"):
                rejected = ", ".join(place_history["rejected"][:5])
                lines.append(f"Previously rejected: {rejected}.")

        past_trips = context.get("past_trips", [])
        if past_trips:
            dests = ", ".join(t["destination"] for t in past_trips)
            lines.append(f"Previously planned trips to: {dests}.")

        return " ".join(lines) if lines else None

    def get_session_messages(self, db: Session, session_id: str) -> list[dict]:
        """Load all messages for a session, oldest first."""
        rows = (
            db.query(ChatMessage)
            .filter_by(session_id=session_id)
            .order_by(ChatMessage.created_at.asc())
            .all()
        )
        return [{"role": m.role, "content": m.content} for m in rows]

    def _get_recent_trips(self, db: Session, user_id: str, limit: int = 5) -> list[dict]:
        rows = db.execute(
            text("""
                SELECT id, destination, days, start_date, budget, created_at
                FROM trips
                WHERE user_id = :uid
                ORDER BY created_at DESC
                LIMIT :lim
            """),
            {"uid": user_id, "lim": limit},
        ).fetchall()
        return [
            {
                "trip_id": r[0],
                "destination": r[1],
                "days": r[2],
                "start_date": r[3],
                "budget": r[4],
                "created_at": str(r[5]),
            }
            for r in rows
        ]

    def _get_place_history(self, db: Session, user_id: str, limit: int = 50) -> dict:
        rows = db.execute(
            text("""
                SELECT place_name, reaction
                FROM place_interactions
                WHERE user_id = :uid
                ORDER BY created_at DESC
                LIMIT :lim
            """),
            {"uid": user_id, "lim": limit},
        ).fetchall()
        loved, interested, rejected = [], [], []
        for place_name, reaction in rows:
            if reaction == "must_have":
                loved.append(place_name)
            elif reaction == "interested":
                interested.append(place_name)
            elif reaction == "rejected":
                rejected.append(place_name)
        return {"loved": loved, "interested": interested, "rejected": rejected}

    # ── WRITE ───────────────────────────────────────────────────────────────

    def save_trip(
        self,
        db: Session,
        *,
        user_id: str,
        trip_id: str,
        destination: str,
        days: int,
        start_date: str | None,
        budget: str | None,
        itinerary_json: dict,
        itinerary_md: str,
        session_id: str | None = None,
    ) -> None:
        """Insert trip record and embed summary into pgvector (non-critical)."""
        db.execute(
            text("""
                INSERT INTO trips
                    (id, user_id, session_id, destination, days, start_date, budget,
                     itinerary_json, itinerary_md, created_at)
                VALUES
                    (:id, :uid, :sid, :dest, :days, :start_date, :budget,
                     CAST(:ij AS jsonb), :md, :now)
                ON CONFLICT (id) DO UPDATE SET
                    itinerary_json = EXCLUDED.itinerary_json,
                    itinerary_md   = EXCLUDED.itinerary_md
            """),
            {
                "id": trip_id,
                "uid": user_id,
                "sid": session_id,
                "dest": destination,
                "days": days,
                "start_date": start_date,
                "budget": budget,
                "ij": json.dumps(itinerary_json, ensure_ascii=False),
                "md": itinerary_md,
                "now": _now(),
            },
        )
        db.commit()

        # Embed trip summary for semantic recall — non-critical
        try:
            summary = (
                f"{days}-day trip to {destination}. "
                f"Budget: {budget}. "
                f"Start: {start_date}."
            )
            embedding = _embed(summary)
            if embedding:
                db.execute(
                    text("""
                        INSERT INTO trip_embeddings
                            (id, trip_id, user_id, text_chunk, embedding, created_at)
                        VALUES
                            (:id, :trip_id, :uid, :chunk, CAST(:emb AS vector), :now)
                    """),
                    {
                        "id": _uuid(),
                        "trip_id": trip_id,
                        "uid": user_id,
                        "chunk": summary,
                        "emb": str(embedding),
                        "now": _now(),
                    },
                )
                db.commit()
        except Exception:
            pass

    def save_place_interactions(
        self,
        db: Session,
        *,
        user_id: str,
        trip_id: str,
        destination: str,
        preference_packet: dict,
        discovery_result: dict | None = None,
    ) -> None:
        """
        Persist HITL card reactions from PreferencePacket.
        preference_packet keys: hotels, activities, attractions — each list of PreferenceEntry dicts.
        Each entry: {id, name, preference ('must_have'|'interested'|'rejected'), notes}
        discovery_result: full DiscoveryResult dict; used to attach HitlCard features as place_attributes.
        """
        # Build card lookup {card_id: card_dict} from discovery result
        card_lookup: dict[str, dict] = {}
        if discovery_result:
            for field in ("hotels", "activities", "attractions"):
                for card in (discovery_result.get(field) or []):
                    cid = str(card.get("id", ""))
                    if cid:
                        card_lookup[cid] = card

        type_map = {
            "hotels": "hotel",
            "activities": "attraction",
            "attractions": "attraction",
        }
        rows = []
        for field, place_type in type_map.items():
            entries = preference_packet.get(field) or []
            for entry in entries:
                name = entry.get("name") or entry.get("id", "")
                reaction = entry.get("preference")
                if not name or not reaction:
                    continue
                card = card_lookup.get(str(entry.get("id", ""))) or {}
                attrs = {
                    "description": card.get("description", ""),
                    "tags": card.get("tags", []),
                    "price": card.get("price"),
                    "rating": card.get("rating"),
                    "area": card.get("area"),
                } if card else None
                rows.append({
                    "id": _uuid(),
                    "uid": user_id,
                    "trip_id": trip_id,
                    "dest": destination,
                    "name": name,
                    "ptype": place_type,
                    "reaction": reaction,
                    "notes": entry.get("notes") or "",
                    "attrs": json.dumps(attrs, ensure_ascii=False) if attrs else None,
                    "now": _now(),
                })

        for row in rows:
            db.execute(
                text("""
                    INSERT INTO place_interactions
                        (id, user_id, trip_id, destination, place_name,
                         place_type, reaction, notes, place_attributes, created_at)
                    VALUES
                        (:id, :uid, :trip_id, :dest, :name,
                         :ptype, :reaction, :notes,
                         CAST(:attrs AS jsonb), :now)
                """),
                row,
            )
        if rows:
            db.commit()

    def refresh_inferred_preferences(self, db: Session, user_id: str, new_trip_interactions: list[dict] | None = None, special_requests: str = "") -> None:
        """
        Rebuild inferred_profile for user after a new trip completes.
        Uses delta-merge if prior behavioral exists; full extraction if first trip.
        """
        from ai_travel_agent.api.preferences import (
            extract_initial_behavioral,
            merge_behavioral,
            reconcile_profile,
        )
        from ai_travel_agent.db.user_repo import get_inferred_profile, upsert_inferred_profile

        current = get_inferred_profile(db, user_id=user_id)
        interactions = new_trip_interactions or []

        if not interactions:
            return

        current_behavioral = current.get("behavioral", {})
        if not current_behavioral:
            behavioral = extract_initial_behavioral(interactions)
        else:
            behavioral = merge_behavioral(current_behavioral, interactions, special_requests=special_requests)

        if not behavioral:
            return

        stated = current.get("stated", {})
        resolved = reconcile_profile(behavioral, stated)

        profile = {
            "behavioral": behavioral,
            "stated": stated,
            "resolved": resolved,
        }
        upsert_inferred_profile(db, user_id=user_id, profile=profile)
