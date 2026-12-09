"""Comunicarea cu modelul AI (DeepSeek sau Gemini)."""
import base64
import json
import os

import requests

from quiz import Question, QuizError

PROVIDERS = {
    "deepseek": {
        "url": "https://api.deepseek.com/chat/completions",
        "key_name": "DEEPSEEK_API_KEY",
        "model": "deepseek-flash",
        "json_mode": True,
        "reads_images": False,
        "extra": {},
    },
    "gemini": {
        "url": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        "key_name": "GEMINI_API_KEY",
        "model": "gemini-3.8-flash",
        "json_mode": False,
        "reads_images": True,
        "extra": {"reasoning_effort": "low"},
    },
}
MAX_CONTEXT = 14_000
TIMEOUT = 120
PAGES_PER_REQUEST = 4

SYSTEM_PROMPT = (
    "Ești un asistent de studiu pentru studenți. Răspunzi în limba română, clar și concis, "
    "cu exemple când ajută. Dacă primești un document, te bazezi pe el; dacă răspunsul nu se află "
    "în document, spui asta și apoi răspunzi din cunoștințe generale. "
    "Folosește **bold** pentru termenii importanți și liste scurte. "
    "Nu folosi LaTeX și nici simbolul $: scrie formulele ca text simplu, de exemplu I_CQ sau V_CE."
)

OCR_PROMPT = (
    "Transcrie integral textul din paginile de mai jos, în ordine, exact cum apare. "
    "Păstrează titlurile și listele. Nu adăuga comentarii."
)

QUIZ_PROMPT = """Din notițele de mai jos, creează {count} întrebări grilă în limba română.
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
{text}"""

CARDS_PROMPT = """Din notițele de mai jos, creează {count} flashcarduri în limba română pentru
memorarea conceptelor cheie. Răspunde DOAR cu un obiect JSON:
{{"cards": [{{"front": "întrebare sau termen scurt", "back": "răspuns scurt (max 2 propoziții)"}}]}}

NOTIȚE:
{text}"""

HTTP_ERRORS = {
    401: "Cheia API nu este validă.",
    402: "Contul AI nu mai are credit.",
    403: "Cheia API nu are acces la acest model.",
    429: "S-a atins limita de cereri. Încearcă din nou mai târziu.",
}


class AIError(Exception):
    pass


def get_provider():
    name = os.getenv("AI_PROVIDER", "").strip().lower()
    if name not in PROVIDERS:
        if os.getenv("GEMINI_API_KEY", "").strip():
            name = "gemini"
        else:
            name = "deepseek"
    return PROVIDERS[name]


def get_api_key():
    return os.getenv(get_provider()["key_name"], "").strip()


def is_configured():
    return get_api_key() != ""


def error_details(response):
    try:
        data = response.json()
    except ValueError:
        return ""
    if isinstance(data, list) and data:
        data = data[0]
    if isinstance(data, dict) and isinstance(data.get("error"), dict):
        return data["error"].get("message", "")
    return ""


def shorten(text):
    text = text.strip()
    if len(text) > MAX_CONTEXT:
        text = text[:MAX_CONTEXT] + "\n[...documentul a fost scurtat...]"
    return text


def send_request(messages, json_mode=False):
    provider = get_provider()
    api_key = get_api_key()
    if api_key == "":
        raise AIError(f"Lipsește cheia {provider['key_name']} din fișierul .env.")

    payload = {
        "model": os.getenv("AI_MODEL") or provider["model"],
        "messages": messages,
        "temperature": 0.4 if json_mode else 0.7,
    }
    if json_mode and provider["json_mode"]:
        payload["response_format"] = {"type": "json_object"}
    payload.update(provider["extra"])

    try:
        response = requests.post(provider["url"], json=payload, timeout=TIMEOUT,
                                 headers={"Authorization": f"Bearer {api_key}"})
    except requests.exceptions.ConnectionError:
        raise AIError("Nu mă pot conecta la AI. Verifică conexiunea la internet.")
    except requests.exceptions.Timeout:
        raise AIError("AI-ul nu a răspuns la timp. Încearcă din nou.")
    except requests.exceptions.RequestException as error:
        raise AIError(f"Eroare de rețea: {error}")

    if response.status_code in HTTP_ERRORS:
        raise AIError(HTTP_ERRORS[response.status_code])
    if response.status_code >= 500:
        raise AIError("Serverul AI are probleme momentan. Încearcă mai târziu.")
    if response.status_code >= 400:
        details = error_details(response)
        if "API key" in details or "API_KEY" in details:
            raise AIError("Cheia API nu este validă.")
        raise AIError(f"AI-ul a refuzat cererea (cod {response.status_code}). {details}".strip())

    try:
        return response.json()["choices"][0]["message"]["content"].strip()
    except (ValueError, KeyError, IndexError):
        raise AIError("AI-ul a trimis un răspuns într-un format neașteptat.")


def parse_json(text):
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1:
        raise AIError("AI-ul nu a trimis JSON. Încearcă din nou.")
    try:
        return json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        raise AIError("AI-ul a trimis un JSON invalid. Încearcă din nou.")


def chat(message, history=None, context=None):
    message = (message or "").strip()
    if message == "":
        raise AIError("Scrie o întrebare.")

    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    if context:
        messages.append({"role": "system", "content": "Documentul de studiu:\n\n" + shorten(context)})

    for item in (history or [])[-10:]:
        messages.append({"role": item["role"], "content": item["content"]})

    messages.append({"role": "user", "content": message})
    return send_request(messages)


def generate_questions(text, count=10):
    prompt = QUIZ_PROMPT.format(count=count, text=shorten(text))
    data = parse_json(send_request([{"role": "user", "content": prompt}], json_mode=True))

    if not isinstance(data, dict) or not isinstance(data.get("questions"), list):
        raise AIError("Răspunsul AI-ului nu conține lista de întrebări.")

    questions = []
    for item in data["questions"]:
        try:
            questions.append(Question.from_dict(item).to_dict())
        except QuizError:
            continue

    if len(questions) == 0:
        raise AIError("AI-ul nu a generat nicio întrebare validă. Încearcă din nou.")
    return questions


def read_images(images):
    """Citește textul din imaginile paginilor unui document scanat."""
    if not get_provider()["reads_images"]:
        raise AIError("Documentul este scanat, iar textul lui poate fi citit doar cu Gemini (AI_PROVIDER=gemini).")

    parts = []
    for start in range(0, len(images), PAGES_PER_REQUEST):
        content = [{"type": "text", "text": OCR_PROMPT}]
        for image in images[start:start + PAGES_PER_REQUEST]:
            encoded = base64.b64encode(image).decode("ascii")
            content.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + encoded}})
        parts.append(send_request([{"role": "user", "content": content}]))
    return "\n\n".join(parts)


def is_valid_card(card):
    if not isinstance(card, dict):
        return False
    front = card.get("front")
    back = card.get("back")
    return isinstance(front, str) and isinstance(back, str) and front.strip() != "" and back.strip() != ""


def generate_flashcards(text, count=15):
    prompt = CARDS_PROMPT.format(count=count, text=shorten(text))
    data = parse_json(send_request([{"role": "user", "content": prompt}], json_mode=True))

    if not isinstance(data, dict) or not isinstance(data.get("cards"), list):
        raise AIError("Răspunsul AI-ului nu conține flashcarduri.")

    cards = []
    for card in data["cards"]:
        if is_valid_card(card):
            cards.append({"front": card["front"].strip(), "back": card["back"].strip()})

    if len(cards) == 0:
        raise AIError("AI-ul nu a generat flashcarduri valide. Încearcă din nou.")
    return cards


def title_from_filename(filename):
    name = os.path.splitext(filename)[0]
    name = name.replace("_", " ").replace("-", " ").strip()
    if name == "":
        return "Notițe"
    return (name[0].upper() + name[1:])[:60]
