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
REAL_SUPPORT_MIN = 0.4
FAKE_SUPPORT_MIN = 0.7  # e.g. 3+ failed physics checks (0.75), pixel artifacts (0.7), AI marker (1.0)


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
    if tmp.get("available") and tmp.get("votes", False):  # experimental: confounded by compression + low motion
        if tmp.get("verdict") == "likely_ai":
            votes.append(_v("Temporal straightness", "FAKE", 0.6, f"path bends {tmp.get('curvature')}°"))
        elif tmp.get("verdict") == "likely_real":
            votes.append(_v("Temporal straightness", "REAL", 0.4, f"path is straight ({tmp.get('curvature')}°)"))
    sus, usable = phys.get("suspicious", 0), phys.get("usable", 0)
    sev = phys.get("severity", sus)  # a strong failure (e.g. skull warping in 2x the normal frames) counts as two
    if sev >= 2:
        votes.append(_v("Measured physics", "FAKE", min(0.75, 0.25 * sev),
                        f"{sus} of {usable} checks failed" + (" (one strongly)" if sev > sus else "")))
    elif sus == 0 and usable >= 3:
        votes.append(_v("Measured physics", "REAL", 0.3, f"all {usable} checks normal"))
    q_ok = bio.get("quality", {}).get("ok")
    if bio.get("verdict") == "no_pulse" and q_ok:
        # 0.45: on its own this can't turn a video red; compressed real faces sometimes lose the pulse.
        votes.append(_v("Biology", "FAKE", 0.45, "no consistent heartbeat in a good-quality face"))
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
    # "Nothing suspicious found" isn't proof of real: the newest AI video passes the pixel model and
    # fools LLM viewers. REAL needs positive support from measurements (heartbeat, physics checks all
    # normal, ...), not just the agents' impression plus weak "no artifacts" votes.
    real_support = sum(v["weight"] for v in model_votes if v["verdict"] == "REAL")
    gated = verdict == "REAL" and real_support < REAL_SUPPORT_MIN
    if gated:
        verdict = "INCONCLUSIVE"
    # The mirror rule: strong measured evidence of FAKE (several failed physics checks, high pixel-artifact score,
    # an AI marker) can't be talked away by agents who find the video convincing. Agents can still move a REAL
    # verdict, but they can't overrule measurements that clearly say FAKE.
    fake_support = sum(v["weight"] for v in model_votes if v["verdict"] == "FAKE")
    overruled = verdict != "FAKE" and fake_support >= FAKE_SUPPORT_MIN and ms <= -0.5
    if overruled:
        verdict = "FAKE"
        final = min(final, -THRESHOLD)
    return {"verdict": verdict, "score": round(final, 3), "confidence": round(min(1.0, abs(final)) * 100),
            "p_ai": round((1 - max(-1.0, min(1.0, final))) / 2 * 100),
            "measurement": {"score": round(ms, 3), "share": share, "votes": model_votes,
                            "real_support": round(real_support, 2)},
            "gated": gated or overruled,
            "gate_reason": "No measurement positively supports REAL (only 'nothing found' signals), so it can't be called real." if gated
            else "Measurements clearly say FAKE; the agents found it convincing, but impressions can't overrule measurements." if overruled else None,
            "overruled": overruled,
            "panel": {"score": round(ag, 3), "share": round(1 - share, 2), "verdict": agent_result.get("verdict"),
                      "votes": agent_result.get("votes", [])}}


def standalone(votes: list[dict]) -> dict:
    """Verdict from measurements only (extension / no-debate mode). Red needs strong evidence, green needs real support."""
    sc = score(votes)
    fake_w = sum(v["weight"] for v in votes if v["verdict"] == "FAKE")
    real_w = sum(v["weight"] for v in votes if v["verdict"] == "REAL")
    if any(v["source"] == "Provenance" for v in votes) or (sc <= -0.25 and fake_w >= 0.6):
        verdict = "FAKE"
    elif sc <= -0.25:
        verdict = "POSSIBLY_AI"
    elif sc >= 0.25 and real_w >= 0.4:
        verdict = "REAL"
    else:
        verdict = "UNSURE"
    return {"verdict": verdict, "score": round(sc, 3), "p_ai": round((1 - sc) / 2 * 100),
            "measurement": {"score": round(sc, 3), "share": 1.0, "votes": votes}}
