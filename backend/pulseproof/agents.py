"""
Three agents debate the evidence and vote.

- Dr. Pulse (physiologist) argues from the biology model and the pixel-artifact detector.
- Newton (physicist) watches the video and judges physics: motion, light, anatomy.
- Sherlock (reality checker) watches the video and asks: could this scene happen in real
  life at all? Who is this, where, doing what, and is that plausible? Plus provenance.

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
    g = bool(config.GEMINI_API_KEY())
    nv = config.NVIDIA_AGENT_MODEL
    return [
        Agent("pulse", "Dr. Pulse", "Physiologist",
              "You are a cardiovascular physiologist and rPPG expert. A live face shows a heartbeat that is spatially consistent "
              "(same rate, same phase) across the skin and absent from the background. Weigh it ASYMMETRICALLY: in a good-quality video, "
              "a missing or incoherent pulse is strong evidence of FAKE; a pulse that is present is only weak evidence of REAL, because "
              "modern video generators and re-encoding can produce periodic colour changes. Compression, small faces and poor light hide "
              "a real pulse, so respect the quality gate. You also read the pixel-artifact detector (A rows) and temporal straightness (T rows).",
              "gemini" if g else "nvidia", config.DR_PULSE_MODEL if g else nv),
        Agent("newton", "Newton", "Physicist",
              "You are a physicist and VFX supervisor. WATCH THE VIDEO (attached) and judge whether it obeys physics and anatomy: "
              "gravity, inertia, collisions, cloth and hair, rigid skull motion, blinking, hands and teeth, shadows and reflections that "
              "match the light, background that doesn't warp, objects that don't appear or vanish. Use the measured physics checks (P rows) "
              "and the video reasoner (G rows) too. Report what you see yourself with timestamps, cited as id V."
              if g else "You are a physicist. Judge physics and anatomy from the measured checks and the reasoner report.",
              "gemini" if g else "nvidia", config.NEWTON_MODEL if g else nv, g),
        Agent("sherlock", "Sherlock", "Reality checker",
              "You are a detective who asks one question: COULD THIS SCENE HAPPEN IN REAL LIFE? WATCH THE VIDEO (attached). "
              "Work out the context from what is visible: who the person appears to be (a well-known public figure or a fictional "
              "character? use costumes, captions, on-screen text, setting; don't guess names from faces alone), where they are, what they "
              "are doing, and whether that is plausible. Examples: a president eating a live mouse, a celebrity in a fantasy world, "
              "a movie character in a place that doesn't exist, a news anchor saying something absurd: all impossible or implausible "
              "as real footage. Also note signs it's a film/VFX production rather than a recording, captions that admit AI, watermarks "
              "of AI tools (Sora, Veo, Kling, Runway, Hailuo, Meta AI), and the file provenance (M rows). A fictional or impossible "
              "scenario means it is NOT a real recording of a real event; vote FAKE in that case even if the face looks perfect. "
              "Cite your own observations as id V."
              if g else "You are a skeptical forensic investigator. Check provenance and attack the weakest argument.",
              "gemini" if g else "nvidia", config.SHERLOCK_MODEL if g else nv, g),
    ]


def evidence_table(bio: dict, phys: dict, reasoner: dict, prov: dict, vis: dict | None = None,
                   tmp: dict | None = None) -> tuple[str, set[str]]:
    rows: list[tuple[str, str]] = []
    q = bio.get("quality", {})
    rows.append(("B1", f"Biology verdict: {bio.get('verdict')} (p_real={bio.get('p_real')}, heart rate {bio.get('heart_rate_bpm')} bpm). {bio.get('summary')}"))
    rows.append(("B2", f"Biology quality gate: {'passed' if q.get('ok') else 'FAILED: ' + '; '.join(q.get('reasons', []))} "
                       f"(face {q.get('face_px')} px, brightness {q.get('brightness')}, blockiness {q.get('blockiness')}, {q.get('duration_s')} s"
                       f"{', HEAVILY COMPRESSED: a weak pulse is expected and is not evidence of FAKE' if q.get('compressed') else ''})"))
    for i, (k, f) in enumerate(bio.get("features", {}).items(), start=3):
        rows.append((f"B{i}", f"{f['label']}: {f['value']} ({f['help']}); pushes score {'toward REAL' if f['contribution'] > 0 else 'toward FAKE'} by {abs(f['contribution']):.2f}"))
    for i, c in enumerate(phys.get("checks", []), start=1):
        rows.append((f"P{i}", f"{c['label']} [{c['status']}]: {c['detail']} (normal: {c['normal']})"))
    ed = (phys or {}).get("edits") or {}
    if ed:
        note = ed.get("summary")
        if not ed.get("edited"):
            note += (" Because this is one continuous shot, editing can NOT explain a failed physics check here:"
                     " skull jumps, flicker or lighting mismatches are properties of the footage itself.")
        rows.append(("E1", f"Edit detector: {note}"))
    if reasoner.get("available"):
        rows.append(("G1", f"Video reasoner overall: {reasoner.get('overall')} (confidence {reasoner.get('confidence')}). {reasoner.get('summary')}"))
        for i, v in enumerate(reasoner.get("violations", []), start=2):
            rows.append((f"G{i}", f"Video reasoner saw at {v.get('t')}: [{v.get('severity')}] {v.get('category')}: {v.get('what')}"))
        if reasoner.get("natural_signs"):
            rows.append((f"G{len(reasoner.get('violations', [])) + 2}", "Video reasoner natural signs: " + "; ".join(reasoner["natural_signs"])))
    else:
        rows.append(("G1", f"Video reasoner unavailable: {reasoner.get('summary')}"))
    vis = vis or {}
    if vis.get("available"):
        rows.append(("A1", f"Pixel-artifact detector ({vis.get('model')}): {vis.get('verdict')}. {vis.get('summary')}"))
        flagged = [f"{p['t']}s={p['p_fake']:.2f}" for p in vis.get("per_frame", []) if p["p_fake"] > 0.5]
        if flagged:
            rows.append(("A2", "Frames the artifact detector flags as AI (time=probability): " + ", ".join(flagged)))
    else:
        rows.append(("A1", f"Pixel-artifact detector unavailable: {vis.get('summary', 'not run')}"))
    tmp = tmp or {}
    if tmp.get("available"):
        rows.append(("T1", f"Temporal straightness ({tmp.get('model')}): {tmp.get('verdict')}. {tmp.get('summary')}"))
        rows.append(("T2", "Curvature per 2-second clip (start time: degrees): " +
                     ", ".join(f"{c['t']}s: {c['curv_mean']:.0f}" for c in tmp.get("per_clip", []))))
    else:
        rows.append(("T1", f"Temporal straightness unavailable: {tmp.get('summary', 'not run')}"))
    rows.append(("M1", f"Provenance: {prov.get('summary')} Encoder={prov.get('encoder')}, software={prov.get('software')}, "
                       f"codec={prov.get('codec')}, {prov.get('resolution')}, audio={'yes' if prov.get('has_audio') else 'no'}"))
    for i, f in enumerate(prov.get("findings", []), start=2):
        rows.append((f"M{i}", f"Provenance finding: {f}"))
    ids = {r[0] for r in rows} | {"V"}
    return "\n".join(f"{i} | {t}" for i, t in rows), ids


CALIBRATION = """CALIBRATION FACTS (apply them):
- The newest AI video (Sora 2, Veo 3, Kling) is made to look like casual handheld phone footage and looks physically
  perfect. Language-model video watchers, including the G rows and YOUR OWN VIEWING, miss most of them. "It looks natural",
  "handheld camera", "realistic interaction" are therefore almost worthless as evidence of REAL. Don't argue from them.
- The pixel-artifact detector (A rows) catches older generators well; a high score (>= 80%) is STRONG evidence of FAKE.
  A score near 0% is WEAK evidence of REAL: it misses many of the newest video generators.
- Temporal straightness (T rows) is EXPERIMENTAL and does not vote: compressed, low-motion real video also scores high.
  Mention it only as a weak hint, never as a main reason.
- Measured physics (P rows) are measurements, not opinions. Several "suspicious" checks outweigh an impression that it
  looks real. Camera shake alone does not explain lighting mismatch or skull-shape jumps; say specifically why if you dismiss one.
- The measurement vote (X1) already counts 60% of the final verdict. Your job is to add what measurements can't see
  (context, impossible scenarios, captions, watermarks, specific visible defects), and to say UNSURE rather than REAL
  when the measurements point to FAKE and you have no specific counter-evidence.
- EDITED IS NOT GENERATED (E1). Real creators cut, zoom, paste images/captions/stickers, apply beauty filters and
  re-upload with heavy compression. None of that is AI generation and none of it is evidence of FAKE. A "seam", "waxy
  skin" or "face sliding" seen right at a cut, zoom or overlay, or in a heavily compressed clip, is an editing or
  compression artifact. FAKE needs evidence about the person or scene itself (a face that changes identity, impossible
  anatomy or physics, generator artifacts, an impossible scenario). If the only "AI signs" are editing, say REAL or UNSURE.
- An impossible or fictional scenario (see Sherlock) is decisive: it cannot be a real recording of a real event.
- If no face was found, the biology rows are not applicable; say so and rely on the rest."""

OUTPUT_SPEC = """Reply with JSON only:
{"verdict":"REAL|FAKE|UNSURE","confidence":0-100,
 "argument":"2-4 plain sentences addressed to the other experts",
 "evidence":[{"id":"evidence ID from the table (or V for your own video observation)","point":"one short sentence"}]}
Rules: cite 1-3 evidence IDs that exist in the table. No claims without a citation. Keep it under 150 words."""


def _prompt(agent: Agent, table: str, transcript: list[dict], round_no: int) -> str:
    parts = [f"You are {agent.name}, the {agent.role} on a 3-expert panel deciding whether a video of a person is a REAL camera recording of a real event, or AI-generated / deepfaked / fabricated (FAKE).",
             agent.focus, "", "EVIDENCE TABLE (from automated models):", table, ""]
    if round_no == 1:
        parts.append("ROUND 1: give your independent opinion.")
    else:
        parts.append(f"ROUND {round_no}: here is what the panel said so far:")
        for m in transcript:
            if m.get("agent") != agent.id and m.get("verdict"):
                parts.append(f"- {m['name']} ({m['verdict']}, {m['confidence']}%): {m['argument']} [cites {', '.join(e['id'] for e in m.get('evidence', []))}]")
        parts.append("Respond to the strongest argument you disagree with, and either keep or change your vote. Say explicitly if you changed your mind and why.")
    parts += ["", CALIBRATION, "", OUTPUT_SPEC]
    return "\n".join(parts)


async def _speak(agent: Agent, table: str, ids: set[str], transcript: list[dict], round_no: int, video: bytes | None) -> dict:
    prompt = _prompt(agent, table, transcript, round_no)
    last_err: Exception | None = None
    for attempt in range(2):  # reasoning models sometimes spend the whole budget thinking; retry once
        if agent.provider == "gemini":
            reply = await gemini(prompt, video=video if agent.sees_video else None, fps=2, max_tokens=2000,
                                 thinking_budget=768, timeout=config.AGENT_TIMEOUT, model=agent.model,
                                 system=f"You are {agent.name}, {agent.role}, on a deepfake-detection panel. Output JSON only.")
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


async def debate(bio: dict, phys: dict, reasoner: dict, prov: dict, vis: dict, tmp: dict, video: bytes | None,
                 emit: Callable[[dict], None], measurement: list[dict] | None = None) -> dict:
    agents = roster()
    table, ids = evidence_table(bio, phys, reasoner, prov, vis, tmp)
    if measurement:
        table += "\nX1 | Measurement vote (counts 60% of the final verdict on its own): " + "; ".join(
            f"{m['source']} -> {m['verdict']} (weight {m['weight']}): {m['reason']}" for m in measurement)
        ids.add("X1")
    emit({"type": "panel", "agents": [{"id": a.id, "name": a.name, "role": a.role, "model": a.model, "sees_video": a.sees_video} for a in agents],
          "evidence_table": table, "max_rounds": config.DEBATE_ROUNDS})
    transcript: list[dict] = []

    async def one(a: Agent, rnd: int) -> dict:
        emit({"type": "agent_thinking", "agent": a.id, "round": rnd})
        try:
            m = await asyncio.wait_for(_speak(a, table, ids, transcript, rnd, video), timeout=config.AGENT_TIMEOUT * 3 + 10)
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

