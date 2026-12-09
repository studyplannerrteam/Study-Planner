"""ai_client.py — comunicarea cu LLM-ul (DeepSeek, API compatibil OpenAI).

Cheia se citește din variabila de mediu DEEPSEEK_API_KEY (fișierul .env).
Funcții publice:
    chat(message, history, context)      -> răspuns text
    generate_questions(text, n)          -> listă de dict-uri în formatul Question
    generate_flashcards(text, n)         -> listă de {"front", "back"}
Toate aruncă AIError cu un mesaj pe înțeles când ceva nu merge.
"""
import json
import os
import re

import requests

from quiz import Question, QuizError

API_URL = os.getenv("DEEPSEEK_API_URL", "https://api.deepseek.com/chat/completions")
MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-flash")
MAX_CONTEXT_CHARS = 14_000      # cât text din document trimitem la AI
TIMEOUT = 90                    # secunde


class AIError(Exception):
    """Orice problemă cu AI-ul: cheie lipsă, rețea, răspuns invalid."""


def is_configured():
    return bool(os.getenv("DEEPSEEK_API_KEY", "").strip())


def _call(messages, json_mode=False, temperature=0.7):
    key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    if not key:
        raise AIError("Lipsește cheia API. Pune-o în fișierul .env la DEEPSEEK_API_KEY "
                      "și repornește aplicația.")

    payload = {"model": MODEL, "messages": messages, "temperature": temperature}
    if json_mode:
        payload["response_format"] = {"type": "json_object"}

    try:
        r = requests.post(API_URL, json=payload, timeout=TIMEOUT,
                          headers={"Authorization": f"Bearer {key}"})
    except requests.exceptions.ConnectionError:
        raise AIError("Nu mă pot conecta la AI. Verifică conexiunea la internet.")
    except requests.exceptions.Timeout:
        raise AIError("AI-ul nu a răspuns la timp. Încearcă din nou.")
    except requests.exceptions.RequestException as e:
        raise AIError(f"Eroare de rețea: {e}")

    if r.status_code == 401:
        raise AIError("Cheia API nu este validă (401). Verifică fișierul .env.")
    if r.status_code == 402:
        raise AIError("Contul DeepSeek nu mai are credit (402 — Insufficient Balance).")
    if r.status_code == 429:
        raise AIError("Prea multe cereri într-un timp scurt. Așteaptă câteva secunde.")
    if r.status_code >= 500:
        raise AIError("Serverul AI are probleme momentan. Încearcă mai târziu.")
    if r.status_code >= 400:
        detail = ""
        try:
            detail = r.json().get("error", {}).get("message", "")
        except ValueError:
            pass
        if "model" in detail.lower():
            raise AIError(f"Modelul „{MODEL}” nu este acceptat. Schimbă DEEPSEEK_MODEL în .env "
                          "(de ex. deepseek-flash sau deepseek-v4-pro).")
        raise AIError(f"AI-ul a refuzat cererea (cod {r.status_code}). {detail}".strip())

    try:
        return r.json()["choices"][0]["message"]["content"].strip()
    except (ValueError, KeyError, IndexError, AttributeError):
        raise AIError("AI-ul a trimis un răspuns într-un format neașteptat.")


def _parse_json(text):
    """Scoate obiectul JSON din răspuns, chiar dacă vine între ```json ... ```."""
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.MULTILINE).strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise AIError("AI-ul nu a trimis JSON. Încearcă din nou.")
    try:
        return json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        raise AIError("AI-ul a trimis un JSON invalid. Încearcă din nou.")


def _trim(text):
    text = text.strip()
    if len(text) > MAX_CONTEXT_CHARS:
        text = text[:MAX_CONTEXT_CHARS] + "\n[...documentul continuă, a fost scurtat...]"
    return text


# ------------------------------------------------------------- Chat -----

SYSTEM_CHAT = (
    "Ești un asistent de studiu pentru studenți. Răspunzi în limba română, clar și "
    "concis, cu exemple când ajută. Dacă primești un document, te bazezi pe el; "
    "dacă răspunsul nu se află în document, spui asta și apoi răspunzi din cunoștințe "
    "generale. Folosește **bold** pentru termenii importanți și liste scurte."
)


def chat(message, history=None, context=None):
    message = (message or "").strip()
    if not message:
        raise AIError("Scrie o întrebare.")
    messages = [{"role": "system", "content": SYSTEM_CHAT}]
    if context:
        messages.append({"role": "system",
                         "content": f"Documentul de studiu al utilizatorului:\n\n{_trim(context)}"})
    for h in (history or [])[-10:]:
        if h.get("role") in ("user", "assistant"):
            messages.append({"role": h["role"], "content": h["content"]})
    messages.append({"role": "user", "content": message})
    return _call(messages)


# ------------------------------------------------------------- Quiz -----

def generate_questions(text, n=10):
    prompt = f"""Din notițele de mai jos, creează {n} întrebări grilă în limba română.
Răspunde DOAR cu un obiect JSON de forma:
{{"questions": [
  {{"question": "textul întrebării",
    "options": ["varianta 1", "varianta 2", "varianta 3", "varianta 4"],
    "answer": "textul exact al variantei corecte",
    "chapter": "capitolul sau tema din notițe"}}
]}}
Reguli: exact 4 variante diferite; `answer` copiază exact una dintre variante;
o singură variantă corectă; variantele greșite să fie plauzibile.

NOTIȚE:
{_trim(text)}"""
    data = _parse_json(_call([{"role": "user", "content": prompt}], json_mode=True, temperature=0.4))

    raw = data.get("questions") if isinstance(data, dict) else None
    if not isinstance(raw, list):
        raise AIError("Răspunsul AI-ului nu conține lista de întrebări.")

    valid = []
    for item in raw:
        try:
            valid.append(Question.from_dict(item).to_dict())
        except QuizError:
            continue            # întrebarea invalidă e ignorată, nu oprim tot quiz-ul
    if not valid:
        raise AIError("AI-ul nu a generat nicio întrebare validă. Încearcă din nou.")
    return valid


# ------------------------------------------------------- Flashcards -----

def generate_flashcards(text, n=15):
    prompt = f"""Din notițele de mai jos, creează {n} flashcarduri în limba română pentru
memorarea conceptelor cheie. Răspunde DOAR cu un obiect JSON:
{{"cards": [{{"front": "întrebare sau termen scurt", "back": "răspuns scurt (max 2 propoziții)"}}]}}

NOTIȚE:
{_trim(text)}"""
    data = _parse_json(_call([{"role": "user", "content": prompt}], json_mode=True, temperature=0.4))

    raw = data.get("cards") if isinstance(data, dict) else None
    if not isinstance(raw, list):
        raise AIError("Răspunsul AI-ului nu conține flashcarduri.")
    cards = [{"front": c["front"].strip(), "back": c["back"].strip()}
             for c in raw
             if isinstance(c, dict) and isinstance(c.get("front"), str)
             and isinstance(c.get("back"), str) and c["front"].strip() and c["back"].strip()]
    if not cards:
        raise AIError("AI-ul nu a generat flashcarduri valide. Încearcă din nou.")
    return cards


def title_from_text(name):
    """Un titlu frumos dintr-un nume de fișier: 'curs_3_retele.pdf' -> 'Curs 3 retele'."""
    base = os.path.splitext(name)[0].replace("_", " ").replace("-", " ").strip()
    return (base[:1].upper() + base[1:])[:60] or "Notițe"
