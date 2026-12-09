"""planner.py — examene (calendar) și sarcini (to-do list), salvate în baza de date."""
from datetime import date, timedelta

import database as db
from storage import new_id, now_iso

PRIORITIES = {"high": "Mare", "medium": "Medie", "low": "Mică"}
WEEKDAYS = ["L", "M", "M", "J", "V", "S", "D"]


class PlannerError(Exception):
    """Date invalide introduse de utilizator."""


def parse_date(value, required=True):
    if not value:
        if required:
            raise PlannerError("Alege o dată.")
        return None
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise PlannerError("Data nu este validă.")


def _clean(text, field, max_len=120, required=True):
    text = (text or "").strip()
    if required and not text:
        raise PlannerError(f"Completează câmpul „{field}”.")
    if len(text) > max_len:
        raise PlannerError(f"Câmpul „{field}” are maximum {max_len} caractere.")
    return text


# ---------------------------------------------------------------- Exam -----

class Exam:
    def __init__(self, title, day, subject="", time="", notes="", exam_id=None):
        self.id = exam_id or new_id()
        self.title = title
        self.date = day            # string ISO: "2026-12-20"
        self.subject = subject
        self.time = time
        self.notes = notes

    @property
    def day(self):
        return date.fromisoformat(self.date)

    @property
    def days_left(self):
        return (self.day - date.today()).days

    @classmethod
    def from_row(cls, r):
        return cls(r["title"], r["date"], r["subject"], r["time"], r["notes"], r["id"])


def list_exams(user_id):
    rows = db.query("SELECT * FROM exams WHERE user_id = ? ORDER BY date, time", (user_id,))
    return [Exam.from_row(r) for r in rows]


def upcoming_exams(user_id):
    return [e for e in list_exams(user_id) if e.days_left >= 0]


def add_exam(user_id, title, day, subject="", time="", notes=""):
    exam = Exam(_clean(title, "Titlu"), parse_date(day).isoformat(),
                _clean(subject, "Materie", required=False),
                _clean(time, "Oră", 5, required=False),
                _clean(notes, "Note", 300, required=False))
    db.execute("INSERT INTO exams (id, user_id, title, subject, date, time, notes) VALUES (?, ?, ?, ?, ?, ?, ?)",
               (exam.id, user_id, exam.title, exam.subject, exam.date, exam.time, exam.notes))
    return exam


def delete_exam(user_id, exam_id):
    db.execute("DELETE FROM exams WHERE id = ? AND user_id = ?", (exam_id, user_id))


# ---------------------------------------------------------------- Task -----

class Task:
    def __init__(self, title, due="", subject="", priority="medium", done=False,
                 task_id=None, created=None):
        self.id = task_id or new_id()
        self.title = title
        self.due = due             # "" sau string ISO
        self.subject = subject
        self.priority = priority if priority in PRIORITIES else "medium"
        self.done = bool(done)
        self.created = created or now_iso()

    @property
    def priority_label(self):
        return PRIORITIES[self.priority]

    @property
    def overdue(self):
        return bool(self.due) and not self.done and date.fromisoformat(self.due) < date.today()

    @classmethod
    def from_row(cls, r):
        return cls(r["title"], r["due"], r["subject"], r["priority"], r["done"], r["id"], r["created"])


def list_tasks(user_id):
    order = {"high": 0, "medium": 1, "low": 2}
    tasks = [Task.from_row(r) for r in db.query("SELECT * FROM tasks WHERE user_id = ?", (user_id,))]
    # nefinalizate primele, apoi după termen, apoi după prioritate
    return sorted(tasks, key=lambda t: (t.done, t.due or "9999", order[t.priority]))


def add_task(user_id, title, due="", subject="", priority="medium"):
    due_date = parse_date(due, required=False)
    task = Task(_clean(title, "Sarcină", 150), due_date.isoformat() if due_date else "",
                _clean(subject, "Materie", required=False), priority)
    db.execute("INSERT INTO tasks (id, user_id, title, subject, due, priority, done, created) "
               "VALUES (?, ?, ?, ?, ?, ?, 0, ?)",
               (task.id, user_id, task.title, task.subject, task.due, task.priority, task.created))
    return task


def toggle_task(user_id, task_id):
    db.execute("UPDATE tasks SET done = 1 - done WHERE id = ? AND user_id = ?", (task_id, user_id))


def delete_task(user_id, task_id):
    db.execute("DELETE FROM tasks WHERE id = ? AND user_id = ?", (task_id, user_id))


def subjects(user_id):
    rows = db.query("SELECT subject FROM tasks WHERE user_id = ? AND subject != '' "
                    "UNION SELECT subject FROM exams WHERE user_id = ? AND subject != '' "
                    "ORDER BY subject", (user_id, user_id))
    return [r["subject"] for r in rows]


# ------------------------------------------------------ Calendar & azi -----

def events_by_day(user_id):
    """{'2026-12-20': [{'type': 'exam', 'title': ..., 'time': ...}, ...]}"""
    events = {}
    for e in list_exams(user_id):
        events.setdefault(e.date, []).append(
            {"type": "exam", "title": e.title, "time": e.time, "subject": e.subject})
    for t in list_tasks(user_id):
        if t.due:
            events.setdefault(t.due, []).append(
                {"type": "task", "title": t.title, "time": "", "done": t.done, "subject": t.subject})
    return events


def week_overview(user_id, today=None):
    """Cele 7 zile ale săptămânii curente, cu sarcini și examene pe fiecare zi."""
    today = today or date.today()
    monday = today - timedelta(days=today.weekday())
    events = events_by_day(user_id)
    week = []
    for i in range(7):
        day = monday + timedelta(days=i)
        items = events.get(day.isoformat(), [])
        tasks = [x for x in items if x["type"] == "task"]
        week.append({
            "label": WEEKDAYS[i],
            "day": day.day,
            "is_today": day == today,
            "has_exam": any(x["type"] == "exam" for x in items),
            "tasks": len(tasks),
            "done": sum(1 for x in tasks if x["done"]),
        })
    return week


def today_plan(user_id, today=None):
    """Sarcinile pentru azi: cele cu termen azi, cele întârziate și cele fără termen."""
    today = (today or date.today()).isoformat()
    plan = [t for t in list_tasks(user_id) if (not t.due or t.due <= today) and
            (not t.done or t.due == today)]
    return plan[:7]
