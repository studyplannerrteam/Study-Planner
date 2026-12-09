"""Statistici calculate din istoricul quiz-urilor."""
from collections import Counter

CHART_WIDTH = 560
CHART_HEIGHT = 160
CHART_LEFT = 40
CHART_PADDING = 16


def summary(history):
    if len(history) == 0:
        return {"count": 0, "average": None, "best": None, "last": None,
                "evolution": [], "weak_chapters": [], "chart": ""}

    percents = []
    mistakes = Counter()
    for result in history:
        percents.append(result["percent"])
        mistakes.update(result["wrong_chapters"])

    evolution = []
    for result in history[-12:]:
        label = result["date"][5:].replace("-", ".")
        evolution.append({"label": label, "percent": result["percent"], "title": result["title"]})

    values = []
    for item in evolution:
        values.append(item["percent"])

    return {
        "count": len(history),
        "average": round(sum(percents) / len(percents)),
        "best": max(percents),
        "last": history[-1],
        "evolution": evolution,
        "weak_chapters": mistakes.most_common(5),
        "chart": chart_points(values),
    }


def chart_points(values):
    """Coordonatele punctelor pentru graficul SVG al scorurilor (0–100)."""
    if len(values) == 0:
        return ""
    if len(values) == 1:
        values = values * 2

    step = (CHART_WIDTH - CHART_LEFT - CHART_PADDING) / (len(values) - 1)
    usable_height = CHART_HEIGHT - 2 * CHART_PADDING

    points = []
    for i, value in enumerate(values):
        x = CHART_LEFT + i * step
        y = CHART_HEIGHT - CHART_PADDING - value / 100 * usable_height
        points.append(f"{x:.1f},{y:.1f}")
    return " ".join(points)
