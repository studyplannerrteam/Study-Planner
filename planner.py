"""Examene, sarcini și calendar."""
from datetime import date, timedelta

import database as db
from storage import new_id, now

PRIORITIES = {"high": "Mare", "medium": "Medie", "low": "Mică"}
PRIORITY_ORDER = {"high": 0, "medium": 1, "low": 2}
WEEKDAYS = ["L", "M", "M", "J", "V", "S", "D"]


class PlannerError(Exception):
    pass


def parse_date(value, required=True):
    if not value:
        if required:
            raise PlannerError("Alege o dată.")
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise PlannerError("Data nu este validă.")


def clean_text(text, field, max_length=120, required=True):
    text = (text or "").strip()
    if required and text == "":
        raise PlannerError(f"Completează câmpul „{field}”.")
    if len(text) > max_length:
        raise PlannerError(f"Câmpul „{field}” are maximum {max_length} caractere.")
    return text


class Exam:
    def __init__(self, title, day, subject="", time="", notes="", exam_id=None):
        self.id = exam_id or new_id()
        self.title = title
        self.date = day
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
    def from_row(cls, row):
        return cls(row["title"], row["date"], row["subject"], row["time"], row["notes"], row["id"])


class Task:
    def __init__(self, title, due="", subject="", priority="medium", done=False, task_id=None, created=None):
        if priority not in PRIORITIES:
            priority = "medium"
        self.id = task_id or new_id()
        self.title = title
        self.due = due
        self.subject = subject
        self.priority = priority
        self.done = bool(done)
        self.created = created or now()

    @property
    def priority_label(self):
        return PRIORITIES[self.priority]

    @property
    def overdue(self):
        if self.done or self.due == "":
            return False
        return date.fromisoformat(self.due) < date.today()

    @classmethod
    def from_row(cls, row):
        return cls(row["title"], row["due"], row["subject"], row["priority"], row["done"], row["id"], row["created"])


def list_exams(user_id):
    rows = db.query("SELECT * FROM exams WHERE user_id = ? ORDER BY date, time", (user_id,))
    exams = []
    for row in rows:
        exams.append(Exam.from_row(row))
    return exams


def upcoming_exams(user_id):
    result = []
    for exam in list_exams(user_id):
        if exam.days_left >= 0:
            result.append(exam)
    return result


def add_exam(user_id, title, day, subject="", time="", notes=""):
    exam = Exam(
        clean_text(title, "Titlu"),
        parse_date(day).isoformat(),
        clean_text(subject, "Materie", required=False),
        clean_text(time, "Oră", 5, required=False),
        clean_text(notes, "Note", 300, required=False),
    )
    db.execute(
        "INSERT INTO exams (id, user_id, title, subject, date, time, notes) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (exam.id, user_id, exam.title, exam.subject, exam.date, exam.time, exam.notes),
    )
    return exam


def delete_exam(user_id, exam_id):
    db.execute("DELETE FROM exams WHERE id = ? AND user_id = ?", (exam_id, user_id))


def task_sort_key(task):
    return (task.done, task.due or "9999-12-31", PRIORITY_ORDER[task.priority])


def list_tasks(user_id):
    rows = db.query("SELECT * FROM tasks WHERE user_id = ?", (user_id,))
    tasks = []
    for row in rows:
        tasks.append(Task.from_row(row))
    tasks.sort(key=task_sort_key)
    return tasks


def add_task(user_id, title, due="", subject="", priority="medium"):
    due_date = parse_date(due, required=False)
    due_text = due_date.isoformat() if due_date else ""
    task = Task(clean_text(title, "Sarcină", 150), due_text, clean_text(subject, "Materie", required=False), priority)
    db.execute(
        "INSERT INTO tasks (id, user_id, title, subject, due, priority, done, created) VALUES (?, ?, ?, ?, ?, ?, 0, ?)",
        (task.id, user_id, task.title, task.subject, task.due, task.priority, task.created),
    )
    return task


def toggle_task(user_id, task_id):
    db.execute("UPDATE tasks SET done = 1 - done WHERE id = ? AND user_id = ?", (task_id, user_id))


def delete_task(user_id, task_id):
    db.execute("DELETE FROM tasks WHERE id = ? AND user_id = ?", (task_id, user_id))


def subjects(user_id):
    names = set()
    for task in list_tasks(user_id):
        if task.subject:
            names.add(task.subject)
    for exam in list_exams(user_id):
        if exam.subject:
            names.add(exam.subject)
    return sorted(names)


def events_by_day(user_id):
    """Dicționar cu evenimentele fiecărei zile, de forma {"2026-12-20": [...]}."""
    events = {}
    for exam in list_exams(user_id):
        event = {"type": "exam", "title": exam.title, "time": exam.time, "subject": exam.subject}
        events.setdefault(exam.date, []).append(event)

    for task in list_tasks(user_id):
        if task.due:
            event = {"type": "task", "title": task.title, "time": "", "done": task.done, "subject": task.subject}
            events.setdefault(task.due, []).append(event)
    return events


def week_overview(user_id):
    today = date.today()
    monday = today - timedelta(days=today.weekday())
    events = events_by_day(user_id)

    week = []
    for i in range(7):
        day = monday + timedelta(days=i)
        day_events = events.get(day.isoformat(), [])

        tasks = 0
        done = 0
        has_exam = False
        for event in day_events:
            if event["type"] == "exam":
                has_exam = True
            else:
                tasks += 1
                if event["done"]:
                    done += 1

        week.append({
            "label": WEEKDAYS[i],
            "day": day.day,
            "is_today": day == today,
            "has_exam": has_exam,
            "tasks": tasks,
            "done": done,
        })
    return week


def today_plan(user_id):
    """Sarcinile de azi, cele întârziate și cele fără termen."""
    today = date.today().isoformat()
    plan = []
    for task in list_tasks(user_id):
        is_relevant = task.due == "" or task.due <= today
        is_visible = not task.done or task.due == today
        if is_relevant and is_visible:
            plan.append(task)
    return plan[:7]
