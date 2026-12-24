"""
Three agents debate the evidence and vote.

- Dr. Pulse (physiologist) argues from the biology model.
- Newton (physicist) watches the video itself (Gemini) and argues from the physics evidence.
- Sherlock (forensic skeptic) checks provenance and attacks the weakest argument.

Protocol: independent round 1 -> early stop if unanimous and confident ->
rebuttal round(s) -> confidence-weighted vote. Every claim must cite an evidence ID.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from dataclasses import dataclass

from . import config
from .llm import LLMError, gemini, nvidia, parse_json

VERDICTS = ("REAL", "FAKE", "UNSURE")


@dataclass
class Agent:
    id: str
    name: str
    role: str
    focus: str
    provider: str  # "gemini" | "nvidia"
    model: str
    sees_video: bool = False


def roster() -> list[Agent]:
    has_gemini = bool(config.GEMINI_API_KEY())
    return [
        Agent("pulse", "Dr. Pulse", "Physiologist",
              "You are a cardiovascular physiologist and rPPG expert. You trust biological signals: a live human face shows a heartbeat "
              "that is spatially consistent (same rate, same phase) across skin and absent from the background. You know compression, "
              "small faces and poor light can hide a real pulse, so you never call a video fake only because the pulse is weak; "
              "you look at phase coherence, agreement and background leakage, and the quality gate.",
              "nvidia", config.DR_PULSE_MODEL),
        Agent("newton", "Newton", "Physicist",
              "You are a physicist and VFX expert. You judge whether the video obeys physics and anatomy: rigid skull motion, blinking, "
              "temporal smoothness, lighting, shadows, reflections, hands, teeth, hair, object permanence. "
              + ("You can WATCH THE VIDEO yourself (attached). Report what you see, with timestamps, and cite it as your own observation (id V)."
                 if has_gemini else "You cannot see the video in this run; rely on the measured physics checks."),
              "gemini" if has_gemini else "nvidia", config.GEMINI_MODEL if has_gemini else config.SHERLOCK_MODEL, has_gemini),
        Agent("sherlock", "Sherlock", "Forensic skeptic",
              "You are a skeptical digital-forensics investigator. You check file provenance (metadata, content credentials, re-encoding) "
              "and you stress-test the other experts: point out when evidence is weak, confounded by compression, or over-interpreted. "
              "You prefer UNSURE over a confident wrong answer, but you commit when the evidence lines up.",
              "nvidia", config.SHERLOCK_MODEL),
    ]


def evidence_table(bio: dict, phys: dict, reasoner: dict, prov: dict) -> tuple[str, set[str]]:
    rows: list[tuple[str, str]] = []
    q = bio.get("quality", {})
    rows.append(("B1", f"Biology verdict: {bio.get('verdict')} (p_real={bio.get('p_real')}, heart rate {bio.get('heart_rate_bpm')} bpm). {bio.get('summary')}"))
    rows.append(("B2", f"Biology quality gate: {'passed' if q.get('ok') else 'FAILED: ' + '; '.join(q.get('reasons', []))} "
                       f"(face {q.get('face_px')} px, brightness {q.get('brightness')}, blockiness {q.get('blockiness')}, {q.get('duration_s')} s)"))
    for i, (k, f) in enumerate(bio.get("features", {}).items(), start=3):
        rows.append((f"B{i}", f"{f['label']}: {f['value']} ({f['help']}); pushes score {'toward REAL' if f['contribution'] > 0 else 'toward FAKE'} by {abs(f['contribution']):.2f}"))
    for i, c in enumerate(phys.get("checks", []), start=1):
        rows.append((f"P{i}", f"{c['label']} [{c['status']}]: {c['detail']} (normal: {c['normal']})"))
    if reasoner.get("available"):
        rows.append(("G1", f"Video reasoner overall: {reasoner.get('overall')} (confidence {reasoner.get('confidence')}). {reasoner.get('summary')}"))
        for i, v in enumerate(reasoner.get("violations", []), start=2):
            rows.append((f"G{i}", f"Video reasoner saw at {v.get('t')}: [{v.get('severity')}] {v.get('category')}: {v.get('what')}"))
        if reasoner.get("natural_signs"):
            rows.append((f"G{len(reasoner.get('violations', [])) + 2}", "Video reasoner natural signs: " + "; ".join(reasoner["natural_signs"])))
    else:
        rows.append(("G1", f"Video reasoner unavailable: {reasoner.get('summary')}"))
    rows.append(("M1", f"Provenance: {prov.get('summary')} Encoder={prov.get('encoder')}, software={prov.get('software')}, "
                       f"codec={prov.get('codec')}, {prov.get('resolution')}, audio={'yes' if prov.get('has_audio') else 'no'}"))
    for i, f in enumerate(prov.get("findings", []), start=2):
        rows.append((f"M{i}", f"Provenance finding: {f}"))
    ids = {r[0] for r in rows} | {"V"}
    return "\n".join(f"{i} | {t}" for i, t in rows), ids


OUTPUT_SPEC = """Reply with JSON only:
{"verdict":"REAL|FAKE|UNSURE","confidence":0-100,
 "argument":"2-4 plain sentences addressed to the other experts",
 "evidence":[{"id":"evidence ID from the table (or V for your own video observation)","point":"one short sentence"}]}
Rules: cite 1-3 evidence IDs that exist in the table. No claims without a citation. Keep it under 150 words."""


def _prompt(agent: Agent, table: str, transcript: list[dict], round_no: int) -> str:
    parts = [f"You are {agent.name}, the {agent.role} on a 3-expert panel deciding whether a video of a person is a REAL recording or AI-generated/deepfaked (FAKE).",
             agent.focus, "", "EVIDENCE TABLE (from automated models):", table, ""]
    if round_no == 1:
        parts.append("ROUND 1: give your independent opinion.")
    else:
        parts.append(f"ROUND {round_no}: here is what the panel said so far:")
        for m in transcript:
            if m.get("agent") != agent.id and m.get("verdict"):
                parts.append(f"- {m['name']} ({m['verdict']}, {m['confidence']}%): {m['argument']} [cites {', '.join(e['id'] for e in m.get('evidence', []))}]")
        parts.append("Respond to the strongest argument you disagree with, and either keep or change your vote. Say explicitly if you changed your mind and why.")
    parts += ["", OUTPUT_SPEC]
    return "\n".join(parts)


async def _speak(agent: Agent, table: str, ids: set[str], transcript: list[dict], round_no: int, video: bytes | None) -> dict:
    prompt = _prompt(agent, table, transcript, round_no)
    last_err: Exception | None = None
    for attempt in range(2):  # reasoning models sometimes spend the whole budget thinking; retry once
        if agent.provider == "gemini":
            reply = await gemini(prompt, video=video if agent.sees_video else None, fps=2, max_tokens=1500,
                                 thinking_budget=512, timeout=config.AGENT_TIMEOUT)
        else:
            reply = await nvidia(agent.model, f"You are {agent.name}, {agent.role}. Think briefly, then output JSON only.",
                                 prompt, max_tokens=3000 + 1500 * attempt, timeout=config.AGENT_TIMEOUT)
        try:
            data = parse_json(reply.text)
            break
        except (LLMError, json.JSONDecodeError) as e:
            last_err = e
    else:
        raise LLMError(f"no valid answer after 2 tries ({last_err})")
    verdict = str(data.get("verdict", "UNSURE")).upper()
    verdict = verdict if verdict in VERDICTS else "UNSURE"
    try:
        conf = int(max(0, min(100, float(data.get("confidence", 50)))))
    except (TypeError, ValueError):
        conf = 50
    evidence, dropped = [], []
    for e in data.get("evidence", [])[:4]:
        if not isinstance(e, dict):
            continue
        eid = str(e.get("id", "")).strip().upper()
        (evidence if eid in ids else dropped).append({"id": eid, "point": str(e.get("point", ""))[:240]})
    return {"agent": agent.id, "name": agent.name, "role": agent.role, "model": reply.model, "round": round_no,
            "verdict": verdict, "confidence": conf, "argument": str(data.get("argument", ""))[:900],
            "evidence": evidence, "dropped_citations": dropped, "thinking": reply.thinking[:3000], "ms": reply.ms,
            "sees_video": agent.sees_video}


def tally(messages: list[dict]) -> dict:
    """Confidence-weighted vote over each agent's latest message. Uncited votes count half."""
    latest: dict[str, dict] = {}
    for m in messages:
        if m.get("verdict"):
            latest[m["agent"]] = m
    sign = {"REAL": 1, "FAKE": -1, "UNSURE": 0}
    num = den = 0.0
    votes = []
    for m in latest.values():
        w = m["confidence"] / 100 * (1.0 if m["evidence"] else 0.5)
        num += w * sign[m["verdict"]]
        den += w if m["verdict"] != "UNSURE" else w * 0.5
        votes.append({"agent": m["agent"], "name": m["name"], "verdict": m["verdict"], "confidence": m["confidence"], "weight": round(w, 2)})
    score = num / den if den else 0.0
    verdict = "REAL" if score >= 0.3 else "FAKE" if score <= -0.3 else "INCONCLUSIVE"
    return {"verdict": verdict, "score": round(score, 3), "confidence": round(abs(score) * 100), "votes": votes}


async def debate(bio: dict, phys: dict, reasoner: dict, prov: dict, video: bytes | None,
                 emit: Callable[[dict], None]) -> dict:
    agents = roster()
    table, ids = evidence_table(bio, phys, reasoner, prov)
    emit({"type": "panel", "agents": [{"id": a.id, "name": a.name, "role": a.role, "model": a.model, "sees_video": a.sees_video} for a in agents],
          "evidence_table": table, "max_rounds": config.DEBATE_ROUNDS})
    transcript: list[dict] = []

    async def one(a: Agent, rnd: int) -> dict:
        emit({"type": "agent_thinking", "agent": a.id, "round": rnd})
        try:
            m = await asyncio.wait_for(_speak(a, table, ids, transcript, rnd, video), timeout=config.AGENT_TIMEOUT + 10)
        except Exception as e:  # one agent failing must not stop the panel
            m = {"agent": a.id, "name": a.name, "role": a.role, "model": a.model, "round": rnd, "verdict": None,
                 "error": str(e)[:300] or type(e).__name__}
        emit({"type": "agent_message", **m})
        return m

    for rnd in range(1, config.DEBATE_ROUNDS + 1):
        emit({"type": "round", "round": rnd})
        msgs = await asyncio.gather(*(one(a, rnd) for a in agents))
        transcript.extend(msgs)
        spoken = [m for m in msgs if m.get("verdict")]
        if rnd == 1 and len(spoken) == len(agents) and len({m["verdict"] for m in spoken}) == 1 \
                and spoken[0]["verdict"] != "UNSURE" and min(m["confidence"] for m in spoken) >= 80:
            emit({"type": "early_stop", "reason": f"All three agree ({spoken[0]['verdict']}) with confidence ≥ 80; no debate needed."})
            break
        if not spoken:
            break
    result = tally(transcript)
    return {**result, "rounds": max((m["round"] for m in transcript), default=0)}

