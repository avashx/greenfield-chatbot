// The chat page. It only displays things: every rule and price comes from Python.

const $ = (id) => document.getElementById(id);
const GREETING = "Hi! I can answer questions about our services and book an appointment for you. How can I help?";
const STARTERS = ["What's the earliest slot for an oil change?", "Can I get a loaner car?", "What time do you open on Saturday?"];

let chatId; // tells the server which conversation this is
let waiting = false;

// ---------- small helpers ----------

// Always uses textContent, never innerHTML, so text typed by a customer
// (such as a name containing HTML) can't run as code in the page.
function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

// Handles the only formatting the bot uses: **bold**, "- " lists and paragraphs.
function addFormatted(parent, text) {
  let list = null;
  for (const line of text.split("\n")) {
    const bullet = line.match(/^\s*[-*] (.*)/);
    if (!line.trim()) { list = null; continue; }
    if (bullet && !list) list = parent.appendChild(element("ul"));
    if (!bullet) list = null;
    const block = bullet ? list.appendChild(element("li")) : parent.appendChild(element("p"));
    (bullet ? bullet[1] : line).split("**").forEach((part, i) => {
      block.append(i % 2 ? element("strong", "", part) : part);
    });
  }
}

function scrollDown() { $("messages").scrollTop = $("messages").scrollHeight; }

// ---------- messages ----------

function addBubble(text, own) {
  const row = element("div", own ? "msg-row own" : "msg-row");
  const bubble = row.appendChild(element("div", own ? "bubble own" : "bubble"));
  if (own) bubble.append(element("p", "", text));
  else addFormatted(bubble, text);
  const time = new Date().toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  bubble.append(element("div", "bubble-time", time));
  $("messages").append(row);
  scrollDown();
  return row;
}

function addQuickReplies(options) {
  const box = element("div", "quick");
  for (const { label, main, onClick } of options) {
    const button = box.appendChild(element("button", main ? "main" : "", label));
    button.type = "button";
    button.onclick = onClick;
  }
  $("messages").append(box);
  scrollDown();
}

function setWaiting(value) {
  waiting = value;
  $("send").disabled = value;
  $("status").textContent = value ? "typing…" : "Questions and bookings";
  $("status").classList.toggle("typing", value);
}

async function send(text) {
  text = text.trim();
  if (!text || waiting) return;
  document.querySelectorAll(".quick, .error").forEach((node) => node.remove());
  $("input").value = "";
  const sent = addBubble(text, true);
  setWaiting(true);

  const typing = element("div", "msg-row");
  const dots = typing.appendChild(element("div", "bubble")).appendChild(element("div", "dots"));
  dots.append(element("span"), element("span"), element("span"));
  $("messages").append(typing);
  scrollDown();

  const thisChat = chatId;
  let data, problem;
  try {
    const response = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ chat_id: chatId, text }),
    });
    data = await response.json();
    if (!response.ok) problem = typeof data.detail === "string" ? data.detail : "That message couldn't be sent.";
  } catch {
    problem = "Can't reach the server. Check that it's running, then send again.";
  }
  if (thisChat !== chatId) return; // a new chat was started while waiting

  typing.remove();
  setWaiting(false);
  if (problem) {
    sent.remove();
    $("input").value = text; // give the message back so it can be sent again
    $("messages").append(element("div", "error", problem));
    scrollDown();
  } else {
    addBubble(data.reply, false);
    if (data.awaiting_yes) {
      addQuickReplies([
        { label: "Yes, book it", main: true, onClick: () => send("Yes, book it") },
        { label: "Change something", onClick: () => fillInput("Please change ") },
      ]);
    }
    loadInfo(); // a slot may have just been taken
  }
  $("input").focus();
}

function fillInput(text) {
  document.body.classList.remove("show-sidebar");
  $("input").value = text;
  $("input").focus();
}

function newChat() {
  chatId = Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("");
  setWaiting(false);
  $("messages").replaceChildren(element("div", "day-divider", "Today"));
  addBubble(GREETING, false);
  addQuickReplies(STARTERS.map((label) => ({ label, onClick: () => send(label) })));
  $("input").focus();
}

// ---------- sidebar ----------

function duration(minutes) {
  if (minutes < 60) return `${minutes} min`;
  return minutes === 60 ? "1 hour" : `${minutes / 60} hours`;
}

async function loadInfo() {
  let info;
  try {
    info = await (await fetch("/api/info")).json();
  } catch {
    return; // keep showing the last known slots
  }

  $("services").replaceChildren(...info.services.map((service) => {
    const row = element("button", "service");
    const left = row.appendChild(element("div"));
    left.append(element("div", "service-name", service.name), element("div", "service-time", duration(service.minutes)));
    row.append(element("div", "service-price", `₹${service.price.toLocaleString("en-IN")}`));
    row.onclick = () => fillInput(`I'd like to book this service: ${service.name}`);
    return row;
  }));

  const days = groupByDay(info.slots);
  $("slots").replaceChildren(...[...days].map(([day, slots]) => {
    const box = element("div", "day");
    const row = element("div", "day-slots");
    const open = slots.filter((slot) => slot.free).length;
    const count = element("div", open ? "day-count" : "day-count none", open ? `${open} open` : "Full");
    const head = element("div", "day-head");
    head.append(element("div", "day-name", day), count);
    box.append(head, row);
    for (const slot of slots) {
      const button = row.appendChild(element("button", "slot", slot.time));
      button.disabled = !slot.free;
      if (!slot.free) button.setAttribute("aria-label", `${slot.time}, booked`);
      button.onclick = () => fillInput(`I'd like ${day} at ${slot.time}`);
    }
    return box;
  }));
  if (!info.slots.length) $("slots").append(element("div", "day", "No upcoming slots."));
}

function groupByDay(slots) {
  const days = new Map();
  for (const slot of slots) days.set(slot.day, [...(days.get(slot.day) || []), slot]);
  return days;
}

// ---------- start ----------

function setTheme(theme) {
  document.documentElement.dataset.theme = theme;
  localStorage.setItem("theme", theme);
}

$("composer").onsubmit = (event) => { event.preventDefault(); send($("input").value); };
$("new-chat").onclick = newChat;
$("theme").onclick = () => setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");
$("open-sidebar").onclick = () => document.body.classList.add("show-sidebar");
$("close-sidebar").onclick = () => document.body.classList.remove("show-sidebar");

setTheme(localStorage.getItem("theme") || "light");
loadInfo();
newChat();
