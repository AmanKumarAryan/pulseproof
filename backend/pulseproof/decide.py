"""
Final decision = measurement vote (deterministic, from the models) + agent vote (the debate).

The agents are good at context (impossible scenarios, captions, watermarks) but they
over-trust "it looks natural". Measurements can't be argued away, so they vote on
their own. Weights reflect how reliable each signal is on the newest generators;
asymmetric where a model is good at catching fakes but weak at clearing them.
Provisional until fitted on the labelled set.
"""

from __future__ import annotations

MODEL_SHARE = 0.6   # measurement vote's share of the final score
THRESHOLD = 0.25


def _v(source: str, verdict: str, weight: float, reason: str) -> dict:
    return {"source": source, "verdict": verdict, "weight": round(weight, 2), "reason": reason}


def measurement_votes(bio: dict, phys: dict, reasoner: dict, prov: dict, vis: dict, tmp: dict) -> list[dict]:
    votes = []
    if prov.get("ai_marker"):
        votes.append(_v("Provenance", "FAKE", 1.0, "AI generator marker embedded in the file"))
    if vis.get("available"):
        if vis.get("verdict") == "likely_ai":
            votes.append(_v("Pixel artifacts", "FAKE", 0.7, f"AI score {vis.get('p_fake', 0):.0%}"))
        elif vis.get("verdict") == "likely_real":
            votes.append(_v("Pixel artifacts", "REAL", 0.2, "no artifacts (weak: misses the newest generators)"))
    if tmp.get("available"):
        if tmp.get("verdict") == "likely_ai":
            votes.append(_v("Temporal straightness", "FAKE", 0.6, f"path bends {tmp.get('curvature')}°"))
        elif tmp.get("verdict") == "likely_real":
            votes.append(_v("Temporal straightness", "REAL", 0.4, f"path is straight ({tmp.get('curvature')}°)"))
    sus, usable = phys.get("suspicious", 0), phys.get("usable", 0)
    if sus >= 2:
        votes.append(_v("Measured physics", "FAKE", min(0.75, 0.25 * sus), f"{sus} of {usable} checks failed"))
    elif sus == 0 and usable >= 3:
        votes.append(_v("Measured physics", "REAL", 0.3, f"all {usable} checks normal"))
    q_ok = bio.get("quality", {}).get("ok")
    if bio.get("verdict") == "no_pulse" and q_ok:
        votes.append(_v("Biology", "FAKE", 0.6, "no consistent heartbeat in a good-quality face"))
    elif bio.get("verdict") == "real_pulse":
        votes.append(_v("Biology", "REAL", 0.3, f"consistent heartbeat ~{bio.get('heart_rate_bpm')} bpm (weak: can be imitated)"))
    if reasoner.get("available"):
        if reasoner.get("overall") == "likely_ai":
            votes.append(_v("Video reasoner", "FAKE", 0.5, "Gemini found physics violations"))
        elif reasoner.get("overall") == "likely_real":
            votes.append(_v("Video reasoner", "REAL", 0.15, "Gemini saw nothing wrong (weak: LLMs miss most modern fakes)"))
    return votes


def score(votes: list[dict]) -> float:
    w = sum(v["weight"] for v in votes)
    return sum(v["weight"] * (1 if v["verdict"] == "REAL" else -1) for v in votes) / w if w else 0.0


def combine(model_votes: list[dict], agent_result: dict) -> dict:
    ms = score(model_votes)
    ag = agent_result.get("score", 0.0)
    share = MODEL_SHARE if model_votes else 0.0
    final = share * ms + (1 - share) * ag
    verdict = "REAL" if final >= THRESHOLD else "FAKE" if final <= -THRESHOLD else "INCONCLUSIVE"
    return {"verdict": verdict, "score": round(final, 3), "confidence": round(min(1.0, abs(final)) * 100),
            "measurement": {"score": round(ms, 3), "share": share, "votes": model_votes},
            "panel": {"score": round(ag, 3), "share": round(1 - share, 2), "verdict": agent_result.get("verdict"),
                      "votes": agent_result.get("votes", [])}}
