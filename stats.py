"""stats.py — statistici din istoricul quiz-urilor (data/history.json)."""
from collections import Counter


def summary(history):
    """Scor mediu, cel mai bun scor, evoluția și capitolele cu cele mai multe greșeli."""
    if not history:
        return {"count": 0, "average": None, "best": None, "last": None,
                "evolution": [], "weak_chapters": [], "chart": ""}

    percents = [h["percent"] for h in history]
    mistakes = Counter()
    for h in history:
        mistakes.update(h.get("wrong_chapters", []))

    evolution = [{"label": h["date"][5:].replace("-", "."), "percent": h["percent"],
                  "title": h["title"]} for h in history[-12:]]
    return {
        "count": len(history),
        "average": round(sum(percents) / len(percents)),
        "best": max(percents),
        "last": history[-1],
        "evolution": evolution,
        "weak_chapters": mistakes.most_common(5),
        "chart": chart_points([e["percent"] for e in evolution]),
    }


def chart_points(values, width=560, height=160, pad=16):
    """Coordonatele unui grafic SVG (polyline) pentru valori între 0 și 100."""
    if not values:
        return ""
    if len(values) == 1:
        values = values * 2
    left = 40                     # loc pentru etichetele axei Y
    step = (width - left - pad) / (len(values) - 1)
    points = []
    for i, v in enumerate(values):
        x = left + i * step
        y = height - pad - (v / 100) * (height - 2 * pad)
        points.append(f"{x:.1f},{y:.1f}")
    return " ".join(points)
