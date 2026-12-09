// Study Planner — interacțiuni mici în browser (calendar, chat AI, flashcarduri, quiz).

// ---------- confirmare la ștergere ----------
document.querySelectorAll("form[data-confirm]").forEach((form) => {
  form.addEventListener("submit", (e) => {
    if (!confirm(form.dataset.confirm)) e.preventDefault();
  });
});

// ---------- calendar: click pe zi -> completează data în formular ----------
document.querySelectorAll(".cal-cell").forEach((cell) => {
  cell.addEventListener("click", () => {
    document.querySelectorAll(".cal-cell.selected").forEach((c) => c.classList.remove("selected"));
    cell.classList.add("selected");
    document.querySelectorAll(".js-date").forEach((input) => (input.value = cell.dataset.date));
  });
});

// ---------- tab-uri Examen / Sarcină ----------
document.querySelectorAll("[data-tabs]").forEach((tabs) => {
  const card = tabs.closest(".card");
  tabs.querySelectorAll(".tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      tabs.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t === tab));
      card.querySelectorAll("[data-panel]").forEach((p) => (p.hidden = p.dataset.panel !== tab.dataset.tab));
    });
  });
});

// ---------- markdown simplu pentru răspunsurile AI ----------
function escapeHtml(s) {
  return s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
const SYMBOLS = {
  "\\cdot": "·", "\\times": "×", "\\approx": "≈", "\\le": "≤", "\\ge": "≥", "\\neq": "≠",
  "\\alpha": "α", "\\beta": "β", "\\gamma": "γ", "\\delta": "δ", "\\Delta": "Δ", "\\mu": "µ",
  "\\omega": "ω", "\\Omega": "Ω", "\\pi": "π", "\\infty": "∞", "\\rightarrow": "→", "\\to": "→",
};

function cleanFormula(formula) {
  let text = formula.replace(/\\frac\{([^}]*)\}\{([^}]*)\}/g, "($1)/($2)");
  text = text.replace(/\\(?:text|mathrm|mathbf)\{([^}]*)\}/g, "$1");
  for (const [command, symbol] of Object.entries(SYMBOLS)) text = text.split(command).join(symbol);
  text = text.replace(/_\{([^}]*)\}/g, "<sub>$1</sub>").replace(/_([A-Za-z0-9])/g, "<sub>$1</sub>");
  text = text.replace(/\^\{([^}]*)\}/g, "<sup>$1</sup>").replace(/\^([A-Za-z0-9])/g, "<sup>$1</sup>");
  return text.replace(/\\/g, "");
}

function renderInline(text) {
  return text
    .replace(/\$\$?([^$\n]+?)\$\$?/g, (match, formula) => cleanFormula(formula))
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[\s(])\*([^*\s][^*]*)\*/g, "$1<em>$2</em>");
}

function renderMarkdown(source) {
  const lines = escapeHtml(source).split("\n");
  const html = [];
  const lists = [];
  let code = null;

  const closeLists = (indent = -1) => {
    while (lists.length && lists[lists.length - 1].indent > indent) html.push(`</${lists.pop().type}>`);
  };

  for (const line of lines) {
    if (line.trim().startsWith("```")) {
      if (code === null) {
        closeLists();
        code = [];
      } else {
        html.push(`<pre><code>${code.join("\n")}</code></pre>`);
        code = null;
      }
      continue;
    }
    if (code !== null) {
      code.push(line);
      continue;
    }

    const item = line.match(/^(\s*)([-*+•]|\d+[.)])\s+(.*)$/);
    if (item) {
      const indent = item[1].length;
      const type = /\d/.test(item[2]) ? "ol" : "ul";
      closeLists(indent);
      const top = lists[lists.length - 1];
      if (top && top.indent === indent && top.type !== type) closeLists(indent - 1);
      if (!lists.length || lists[lists.length - 1].indent < indent) {
        lists.push({ type, indent });
        html.push(`<${type}>`);
      }
      const value = type === "ol" ? ` value="${parseInt(item[2], 10)}"` : "";
      html.push(`<li${value}>${renderInline(item[3])}</li>`);
      continue;
    }

    if (line.trim() === "") {
      closeLists();
      continue;
    }

    const heading = line.match(/^#{1,6}\s+(.*)$/);
    closeLists();
    if (heading) html.push(`<h4>${renderInline(heading[1])}</h4>`);
    else html.push(`<p>${renderInline(line.trim())}</p>`);
  }

  if (code !== null) html.push(`<pre><code>${code.join("\n")}</code></pre>`);
  closeLists();
  return html.join("");
}
document.querySelectorAll("[data-md]").forEach((el) => (el.innerHTML = renderMarkdown(el.textContent)));

// ---------- chat AI ----------
const chatForm = document.getElementById("chat-form");
if (chatForm) {
  const log = document.getElementById("chat-log");
  const input = document.getElementById("chat-input");
  const send = document.getElementById("chat-send");
  const docSelect = document.getElementById("chat-doc");
  const scrollDown = () => (log.scrollTop = log.scrollHeight);
  scrollDown();

  function addMsg(role, text, docName) {
    log.querySelector(".chat-empty")?.remove();
    const wrap = document.createElement("div");
    wrap.className = `msg ${role}`;
    if (docName) wrap.innerHTML = `<span class="msg-doc">📄 ${escapeHtml(docName)}</span>`;
    const body = document.createElement("div");
    body.className = "msg-body";
    if (role === "typing") {
      wrap.className = "msg assistant";
      body.innerHTML = '<span class="typing"><span></span><span></span><span></span></span>';
    } else {
      body.innerHTML = role === "user" ? escapeHtml(text).replace(/\n/g, "<br>") : renderMarkdown(text);
    }
    wrap.appendChild(body);
    log.appendChild(wrap);
    scrollDown();
    return wrap;
  }

  async function ask(message) {
    const docName = docSelect.value ? docSelect.options[docSelect.selectedIndex].text : "";
    addMsg("user", message, docName);
    const typing = addMsg("typing");
    send.disabled = true;
    try {
      const res = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message, doc_id: docSelect.value }),
      });
      const data = await res.json();
      typing.remove();
      if (!res.ok) addMsg("error", data.error || "A apărut o eroare.");
      else addMsg("assistant", data.answer);
    } catch {
      typing.remove();
      addMsg("error", "Serverul aplicației nu răspunde. Rulează încă python app.py?");
    } finally {
      send.disabled = false;
      input.focus();
    }
  }

  chatForm.addEventListener("submit", (e) => {
    e.preventDefault();
    const message = input.value.trim();
    if (!message || send.disabled) return;
    input.value = "";
    ask(message);
  });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      chatForm.requestSubmit();
    }
  });
  document.querySelectorAll(".chip").forEach((chip) =>
    chip.addEventListener("click", () => {
      input.value = chip.textContent.trim();
      chatForm.requestSubmit();
    })
  );
  document.getElementById("chat-clear").addEventListener("click", async () => {
    await fetch("/api/chat/clear", { method: "POST" });
    location.reload();
  });
}

// ---------- încărcare document: drag & drop + nume fișier ----------
const dropzone = document.getElementById("dropzone");
if (dropzone) {
  const file = dropzone.querySelector("input");
  const text = dropzone.querySelector(".dz-text");
  file.addEventListener("change", () => (text.textContent = file.files[0]?.name || "Alege sau trage aici un fișier"));
  ["dragenter", "dragover"].forEach((ev) => dropzone.addEventListener(ev, () => dropzone.classList.add("drag")));
  ["dragleave", "drop"].forEach((ev) => dropzone.addEventListener(ev, () => dropzone.classList.remove("drag")));
}

// ---------- ecran de așteptare când AI-ul generează quiz / flashcarduri ----------
document.querySelectorAll("form[data-loading]").forEach((form) =>
  form.addEventListener("submit", () => (document.getElementById("loading").hidden = false))
);

// ---------- studiu flashcarduri ----------
if (window.STUDY && document.getElementById("flip")) {
  const { deckId, cards } = window.STUDY;
  const flip = document.getElementById("flip");
  const front = document.getElementById("card-front");
  const back = document.getElementById("card-back");
  const count = document.getElementById("study-count");
  const bar = document.getElementById("study-progress");
  let i = 0, known = 0, unknown = 0;

  // ordine aleatoare
  for (let k = cards.length - 1; k > 0; k--) {
    const j = Math.floor(Math.random() * (k + 1));
    [cards[k], cards[j]] = [cards[j], cards[k]];
  }

  function show() {
    const wasFlipped = flip.classList.contains("flipped");
    flip.classList.remove("flipped");
    if (i >= cards.length) {
      flip.hidden = true;
      document.getElementById("study-actions").hidden = true;
      document.getElementById("study-done").hidden = false;
      document.getElementById("done-known").textContent = known;
      document.getElementById("done-unknown").textContent = unknown;
      count.textContent = "";
      bar.style.width = "100%";
      return;
    }
    setTimeout(() => {
      front.textContent = cards[i].front;
      back.textContent = cards[i].back;
    }, wasFlipped ? 250 : 0);
    count.textContent = `Cartonașul ${i + 1} din ${cards.length}`;
    bar.style.width = `${(100 * i) / cards.length}%`;
  }

  function answer(isKnown) {
    if (i >= cards.length) return;
    isKnown ? known++ : unknown++;
    fetch(`/api/flashcards/${deckId}/${cards[i].id}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ known: isKnown }),
    });
    i++;
    show();
  }

  flip.addEventListener("click", () => flip.classList.toggle("flipped"));
  document.getElementById("btn-known").addEventListener("click", () => answer(true));
  document.getElementById("btn-unknown").addEventListener("click", () => answer(false));
  document.addEventListener("keydown", (e) => {
    if (e.code === "Space") { e.preventDefault(); flip.classList.toggle("flipped"); }
    if (e.key === "1") answer(false);
    if (e.key === "2") answer(true);
  });
  show();
}

// ---------- quiz: câte întrebări au răspuns ----------
const quizForm = document.getElementById("quiz-form");
if (quizForm) {
  const total = quizForm.querySelectorAll("fieldset").length;
  const update = () => {
    const answered = new Set([...quizForm.querySelectorAll("input:checked")].map((r) => r.name)).size;
    document.getElementById("answered").textContent = answered;
    document.getElementById("quiz-bar").style.width = `${(100 * answered) / total}%`;
  };
  quizForm.addEventListener("change", update);
  quizForm.addEventListener("submit", (e) => {
    const answered = quizForm.querySelectorAll("input:checked").length;
    if (answered < total && !confirm(`Ai răspuns la ${answered} din ${total}. Trimiți oricum?`)) e.preventDefault();
  });
}
