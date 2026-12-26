from pulseproof import decide


def v(src, verdict, w):
    return {"source": src, "verdict": verdict, "weight": w, "reason": ""}


def test_strong_measurements_overrule_convinced_agents():
    # dog video: 3 physics checks failed, Gemini saw nothing; agents unsure/real
    r = decide.combine([v("Measured physics", "FAKE", 0.75), v("Video reasoner", "REAL", 0.15)], {"score": 0.4, "votes": []})
    assert r["verdict"] == "FAKE" and r["overruled"]


def test_weak_fake_evidence_does_not_overrule():
    r = decide.combine([v("Biology", "FAKE", 0.45), v("Pixel artifacts", "REAL", 0.2)], {"score": 1.0, "votes": []})
    assert r["verdict"] != "FAKE"


def test_real_needs_positive_support():
    r = decide.combine([v("Pixel artifacts", "REAL", 0.2), v("Video reasoner", "REAL", 0.15)], {"score": 1.0, "votes": []})
    assert r["verdict"] == "INCONCLUSIVE"
    r = decide.combine([v("Measured physics", "REAL", 0.3), v("Pixel artifacts", "REAL", 0.2)], {"score": 1.0, "votes": []})
    assert r["verdict"] == "REAL"
