"""Match a song to a voice: is it comfortable, and would another key be better?"""

MAX_SHIFT = 6
# The very ends of a tested range are possible, not comfortable. A song that
# lives there is tiring, so the ends count as a strain. High notes cost more.
TOP, BOTTOM = 0.18, 0.1


def judge(notes, move, low, high):
    """How the song sits in the voice after moving it by some semitones."""
    span = high - low
    total = above = below = high_strain = low_strain = distance = 0.0
    easy_low, easy_high = low + BOTTOM * span, high - TOP * span
    for note in notes:
        length = note["end"] - note["start"]
        pitch = note["midi"] + move
        total += length
        if pitch > high + 0.5:
            above += length
        elif pitch < low - 0.5:
            below += length
        elif pitch > easy_high + 0.5:
            high_strain += length
        elif pitch < easy_low - 0.5:
            low_strain += length
        distance += length * max(0.0, pitch - easy_high, easy_low - pitch)
    if not total:
        return None
    above, below = above / total, below / total
    high_strain, low_strain = high_strain / total, low_strain / total
    strain = high_strain + low_strain
    outside = above + below
    if outside < 0.015 and strain < 0.15:
        verdict = "great"
    elif outside < 0.06 and strain < 0.45:
        verdict = "ok"
    else:
        verdict = "hard"
    high, low_side = 2 * above + high_strain, 2 * below + low_strain
    problem = "wide" if min(high, low_side) > 0.12 else "high" if high >= low_side else "low"
    return {
        "verdict": verdict, "problem": None if verdict == "great" else problem, "above": round(above, 3), "below": round(below, 3),
        "strain": round(strain, 3), "cost": distance / total + 6 * outside,
    }  # fmt: skip


RANK = {"great": 0, "ok": 1, "hard": 2}


def best_fit(notes, low, high):
    """The verdict in the song's own key, and a better key if there is one.

    Singing a whole song an octave lower or higher is normal, so that is
    allowed, but it's reported so the label can say so.
    """
    if not notes or low is None or high is None:
        return None

    def at(shift):
        options = []
        for octave in (0, -1, 1):
            found = judge(notes, shift + 12 * octave, low, high)
            if found is None:
                return None
            options.append((found["cost"] + 0.3 * abs(octave), octave, found))
        # Another octave has to clearly help, or the label would be confusing.
        plain = options[0]
        useful = [
            o for o in options[1:]
            if RANK[o[2]["verdict"]] < RANK[plain[2]["verdict"]]
            or (o[2]["verdict"] == plain[2]["verdict"] == "hard" and o[0] < 0.5 * plain[0])
        ]  # fmt: skip
        cost, octave, found = min(useful, key=lambda o: (RANK[o[2]["verdict"]], o[0])) if useful else plain
        return {**found, "cost": cost, "octave": octave, "shift": shift}

    own = at(0)
    if own is None:
        return None
    best = own
    if own["verdict"] != "great":
        others = [at(s) for s in range(-MAX_SHIFT, MAX_SHIFT + 1) if s]
        # Prefer a better verdict, then the smallest change that gets it.
        top = min(others, key=lambda o: (RANK[o["verdict"]], abs(o["shift"]), o["cost"]))
        if RANK[top["verdict"]] < RANK[own["verdict"]]:
            best = top
        else:
            top = min(others, key=lambda o: o["cost"] + 0.05 * abs(o["shift"]))
            if own["verdict"] == "hard" and top["cost"] < 0.6 * own["cost"]:
                best = top
    result = {k: own[k] for k in ("verdict", "problem", "above", "below", "strain", "octave")}
    # The sing page starts in this key and octave.
    result.update(shift=best["shift"], better=best["verdict"], sing_octave=best["octave"])
    return result
