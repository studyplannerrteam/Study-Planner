"""Documente încărcate, istoricul conversației cu AI-ul și nota rapidă."""
import io
import uuid
from datetime import datetime
from pathlib import Path

import docx
import pypdfium2
from pypdf import PdfReader
from werkzeug.utils import secure_filename

import database as db

DOCS_DIR = db.DATA_DIR / "documents"
ALLOWED_EXTENSIONS = [".txt", ".md", ".pdf", ".docx"]
MIN_CHARS = 20
MAX_CHARS = 300_000
CHAT_LIMIT = 60
MAX_SCANNED_PAGES = 20


class DocumentError(Exception):
    pass


def new_id():
    return uuid.uuid4().hex[:10]


def now():
    return datetime.now().isoformat(timespec="seconds")


def ensure_dirs():
    DOCS_DIR.mkdir(parents=True, exist_ok=True)


def read_text_file(path):
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return path.read_text(encoding="cp1250")


def read_pdf(path):
    reader = PdfReader(str(path))
    pages = []
    for page in reader.pages:
        pages.append(page.extract_text() or "")
    return "\n".join(pages)


def read_docx(path):
    document = docx.Document(str(path))
    paragraphs = []
    for paragraph in document.paragraphs:
        paragraphs.append(paragraph.text)
    return "\n".join(paragraphs)


def pdf_page_images(path):
    """Paginile unui PDF scanat, ca imagini JPEG."""
    pdf = pypdfium2.PdfDocument(str(path))
    images = []
    for index in range(min(len(pdf), MAX_SCANNED_PAGES)):
        picture = pdf[index].render(scale=1.6).to_pil().convert("RGB")
        buffer = io.BytesIO()
        picture.save(buffer, format="JPEG", quality=80)
        images.append(buffer.getvalue())
    pdf.close()
    return images


def text_cache_path(doc_id):
    return DOCS_DIR / f"{doc_id}.txt"


def extract_text(path):
    path = Path(path)
    if not path.exists():
        raise DocumentError("Fișierul nu mai există pe disc.")

    extension = path.suffix.lower()
    try:
        if extension in [".txt", ".md"]:
            return read_text_file(path)
        if extension == ".pdf":
            return read_pdf(path)
        if extension == ".docx":
            return read_docx(path)
    except Exception as error:
        raise DocumentError(f"Nu am putut citi fișierul: {error}")

    raise DocumentError(f"Tipul de fișier {extension} nu este acceptat.")


def check_text(text):
    if len(text) < MIN_CHARS:
        raise DocumentError("Documentul este gol sau nu conține text care să poată fi citit.")
    if len(text) > MAX_CHARS:
        raise DocumentError("Documentul este prea mare (peste 300.000 de caractere).")


def save_document(user_id, uploaded_file, read_images=None):
    """Salvează documentul. Pentru un PDF scanat, `read_images` citește textul din imaginile paginilor."""
    if uploaded_file is None or uploaded_file.filename == "":
        raise DocumentError("Nu ai ales niciun fișier.")

    original_name = uploaded_file.filename
    extension = Path(original_name).suffix.lower()
    if extension not in ALLOWED_EXTENSIONS:
        raise DocumentError("Sunt acceptate doar fișiere .txt, .md, .pdf și .docx.")

    ensure_dirs()
    doc_id = new_id()
    safe_name = secure_filename(original_name) or "document" + extension
    if not safe_name.lower().endswith(extension):
        safe_name += extension
    stored_name = f"{doc_id}_{safe_name}"
    path = DOCS_DIR / stored_name
    uploaded_file.save(path)

    try:
        text = extract_text(path).strip()
        if len(text) < MIN_CHARS and extension == ".pdf" and read_images is not None:
            text = read_images(pdf_page_images(path)).strip()
        check_text(text)
    except Exception:
        path.unlink(missing_ok=True)
        raise

    text_cache_path(doc_id).write_text(text, encoding="utf-8")

    document = {
        "id": doc_id,
        "name": original_name,
        "file": stored_name,
        "chars": len(text),
        "words": len(text.split()),
        "uploaded": now(),
    }
    db.execute(
        "INSERT INTO documents (id, user_id, name, file, chars, words, uploaded) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (doc_id, user_id, document["name"], stored_name, document["chars"], document["words"], document["uploaded"]),
    )
    return document


def list_documents(user_id):
    rows = db.query("SELECT * FROM documents WHERE user_id = ? ORDER BY uploaded DESC", (user_id,))
    documents = []
    for row in rows:
        documents.append(dict(row))
    return documents


def get_document(user_id, doc_id):
    row = db.query_one("SELECT * FROM documents WHERE id = ? AND user_id = ?", (doc_id, user_id))
    if row is None:
        return None
    return dict(row)


def get_document_text(user_id, doc_id):
    document = get_document(user_id, doc_id)
    if document is None:
        raise DocumentError("Documentul nu a fost găsit.")

    cache = text_cache_path(doc_id)
    if cache.exists():
        return cache.read_text(encoding="utf-8")
    return extract_text(DOCS_DIR / document["file"])


def delete_document(user_id, doc_id):
    document = get_document(user_id, doc_id)
    if document is not None:
        (DOCS_DIR / document["file"]).unlink(missing_ok=True)
        text_cache_path(doc_id).unlink(missing_ok=True)
        db.execute("DELETE FROM documents WHERE id = ? AND user_id = ?", (doc_id, user_id))


def delete_files(file_names):
    for name in file_names:
        (DOCS_DIR / name).unlink(missing_ok=True)
        doc_id = name.split("_")[0]
        text_cache_path(doc_id).unlink(missing_ok=True)


def chat_history(user_id):
    rows = db.query("SELECT role, content, doc FROM chat WHERE user_id = ? ORDER BY id", (user_id,))
    messages = []
    for row in rows:
        messages.append(dict(row))
    return messages


def add_chat(user_id, role, content, doc=""):
    db.execute("INSERT INTO chat (user_id, role, content, doc) VALUES (?, ?, ?, ?)", (user_id, role, content, doc))
    db.execute(
        "DELETE FROM chat WHERE user_id = ? AND id NOT IN "
        "(SELECT id FROM chat WHERE user_id = ? ORDER BY id DESC LIMIT ?)",
        (user_id, user_id, CHAT_LIMIT),
    )


def clear_chat(user_id):
    db.execute("DELETE FROM chat WHERE user_id = ?", (user_id,))


def get_note(user_id):
    row = db.query_one("SELECT text FROM notes WHERE user_id = ?", (user_id,))
    if row is None:
        return ""
    return row["text"]


def save_note(user_id, text):
    text = text[:600]
    if db.query_one("SELECT 1 FROM notes WHERE user_id = ?", (user_id,)):
        db.execute("UPDATE notes SET text = ? WHERE user_id = ?", (text, user_id))
    else:
        db.execute("INSERT INTO notes (user_id, text) VALUES (?, ?)", (user_id, text))
