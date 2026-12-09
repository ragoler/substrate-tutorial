// Copyright 2026 The Agent Substrate Authors
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.


// The tutorial page. Plain JavaScript, no build step.

"use strict";

const $ = (id) => document.getElementById(id);

const state = {
  course: { tracks: [] },
  view: "", // "map" or "chapter": which of the two the page shows
  current: "", // the step the learner left, as "chapter/step"
  chapter: null, // the chapter of the step on screen
  steps: [], // that chapter's steps
  step: null,
  tutor: { available: false },
  settings: {},
  model: {},
  setup: {},
  defaults: {},
  cluster: {},
  openFile: null,
  extraTabs: [], // files opened from the menu, besides the step's own; they stay open across steps
  hintsShown: 0,
  running: null, // id of the foreground console command, if any
  history: [],
  historyIndex: 0,
};

// API -------------------------------------------------------------------------

const SESSION_KEY = "tutor-session";
let session = sessionStorage.getItem(SESSION_KEY) || "";
// The timers that ask the runner again and again. They stop when the page loses the tutorial.
const polls = [];

// Which version of this script the page runs: the "v" in the script's own address.
// The server compares it with the script it has now, and tells a page that was
// left open across an update of the tutorial to reload.
const PAGE_VERSION = new URL(document.currentScript.src).searchParams.get("v") || "";

function reloadOnce() {
  const KEY = "tutor-reloaded";
  // Not twice in a row: a reload that did not help must not loop.
  if (Date.now() - Number(sessionStorage.getItem(KEY) || 0) < 15000) return;
  sessionStorage.setItem(KEY, String(Date.now()));
  location.reload();
}

// Trades the launch token in the link's fragment for a session secret.
async function openSession() {
  const match = location.hash.match(/token=([^&]+)/);
  if (match) {
    const response = await fetch("/api/session", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token: decodeURIComponent(match[1]) }),
    });
    // Only once the runner has answered: if it could not be reached, the link in the
    // address bar still holds the token, and a reload tries again.
    history.replaceState(null, "", location.pathname);
    if (response.ok) {
      session = (await response.json()).session;
      sessionStorage.setItem(SESSION_KEY, session);
    }
  }
  return Boolean(session);
}

// The page without the tutorial behind it: it has no key, or the runner did not answer.
// Nothing on it can be used any more, and it stops asking the runner. With `keepKey` the
// key stays in this tab, so a reload can try again.
function showSignedOut(detail, { keepKey = false } = {}) {
  if (!keepKey) sessionStorage.removeItem(SESSION_KEY);
  session = "";
  for (const timer of polls.splice(0)) clearInterval(timer);
  for (const dialog of document.querySelectorAll("dialog[open]")) dialog.close();
  for (const control of document.querySelectorAll(".topbar button, .topbar select")) control.disabled = true;
  $("chapter-nav").hidden = true;
  $("map-button").hidden = true;
  document.querySelector("main").hidden = true;
  $("map").hidden = true;
  $("signed-out").hidden = false;
  $("signed-out-detail").textContent = detail || "";
}

// Why the runner refused a request, as a sentence. A malformed request comes back as a list of findings.
function describeRefusal(detail) {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map((item) => (item && item.msg) || JSON.stringify(item)).join(" ");
  return JSON.stringify(detail);
}

async function api(path, options = {}) {
  // A page that has lost its key asks for nothing more.
  if (!session) throw new Error("not signed in");
  const init = { method: options.method || "GET", headers: { "X-Tutor-Session": session, "X-Tutor-Page": PAGE_VERSION } };
  if (options.body !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(options.body);
  }
  const response = await fetch(path, init);
  if (response.status === 401) {
    showSignedOut("This page no longer has the key to the tutorial.");
    throw new Error("not signed in");
  }
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = await response.json();
      detail = body.detail || detail;
      if (response.status === 409 && body.reload) reloadOnce();
    } catch (_) { /* not JSON */ }
    throw new Error(describeRefusal(detail));
  }
  return options.raw ? response : response.json();
}

// Reads a response body of newline-delimited JSON, calling onEvent for each line.
// The last line counts also when no newline follows it. A line that was cut off is an
// error. Whether the stream ended before its last event is for the caller to notice.
async function readEvents(response, onEvent) {
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  const emit = (line) => {
    if (!line.trim()) return;
    let event;
    try {
      event = JSON.parse(line);
    } catch (_) {
      throw new Error("the answer was cut off");
    }
    onEvent(event);
  };
  for (;;) {
    const { value, done } = await reader.read();
    buffer += done ? decoder.decode() : decoder.decode(value, { stream: true });
    let newline;
    while ((newline = buffer.indexOf("\n")) >= 0) {
      const line = buffer.slice(0, newline);
      buffer = buffer.slice(newline + 1);
      emit(line);
    }
    if (done) break;
  }
  emit(buffer);
}

// Asks the learner to confirm something, in a dialog of the page's own.
// Resolves to true when they confirm, and to false when they cancel or press Escape.
function ask({ title, message, confirm, danger = false }) {
  const dialog = $("confirm-dialog");
  // One question at a time. A second click on the button that asked changes nothing.
  if (dialog.open) return Promise.resolve(false);
  const ok = $("confirm-ok");
  const cancel = $("confirm-cancel");
  $("confirm-title").textContent = title;
  $("confirm-message").textContent = message;
  ok.textContent = confirm;
  ok.classList.toggle("danger", danger);
  return new Promise((resolve) => {
    const answer = (confirmed) => {
      ok.onclick = cancel.onclick = dialog.oncancel = null;
      if (dialog.open) dialog.close();
      resolve(confirmed);
    };
    ok.onclick = () => answer(true);
    cancel.onclick = () => answer(false);
    dialog.oncancel = (event) => {
      // Escape. Close only this dialog, not a dialog that is open under it.
      event.preventDefault();
      answer(false);
    };
    dialog.showModal();
    // Enter must not delete anything by accident.
    (danger ? cancel : ok).focus();
  });
}

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

// Editor ----------------------------------------------------------------------

const editor = CodeMirror($("editor-host"), {
  lineNumbers: true,
  indentUnit: 4,
  tabSize: 4,
  indentWithTabs: false,
  lineWrapping: false,
  extraKeys: {
    Tab: (cm) => (cm.somethingSelected() ? cm.indentSelection("add") : cm.replaceSelection(" ".repeat(cm.getOption("indentUnit")))),
    "Shift-Tab": (cm) => cm.indentSelection("subtract"),
    // The editor saves as you type. Save keys write at once instead of opening the browser's own dialog.
    "Cmd-S": () => saveNow(),
    "Ctrl-S": () => saveNow(),
  },
});
const documents = new Map(); // file name -> CodeMirror.Doc

// Saving. Every file that was edited is written, one write at a time. So no edit is
// lost when the learner goes to another file or step while a save is still due, and
// two writes of one file cannot arrive in the wrong order.
const unsaved = new Set(); // the files edited since they were last written
let saveTimer = null;
let saving = Promise.resolve(); // the writes so far, in order

function modeFor(name) {
  if (name.endsWith(".py")) return "python";
  if (name.endsWith(".yaml") || name.endsWith(".yml")) return "yaml";
  if (name === "Dockerfile") return "dockerfile";
  return null;
}

// The file whose text is in the editor. It can differ from the tab being opened,
// whose text is still on its way.
function fileInEditor() {
  const shown = editor.getDoc();
  for (const [name, doc] of documents) if (doc === shown) return name;
  return null;
}

// The editor cannot be typed in while files are being swapped under it.
let editorLocks = 0;

function lockEditor() {
  editorLocks += 1;
  editor.setOption("readOnly", true);
}

function unlockEditor() {
  editorLocks -= 1;
  if (!editorLocks) editor.setOption("readOnly", false);
}

// Counts the files asked for, so that a slower earlier answer does not take the editor back.
let opening = 0;

async function openFile(name, reload = false) {
  const mine = ++opening;
  await flushSave();
  // Read again from disk: the copy the editor had is no longer the truth.
  if (reload) documents.delete(name);
  if (!documents.has(name)) {
    const file = await api(`/api/files/${encodeURIComponent(name)}`);
    if (mine !== opening) return; // another file was asked for meanwhile, and reads this one itself if it needs it
    documents.set(name, CodeMirror.Doc(file.content, modeFor(name)));
  }
  if (mine !== opening) return;
  state.openFile = name;
  if (!state.step.files.includes(name) && !state.extraTabs.includes(name)) state.extraTabs.push(name);
  editor.swapDoc(documents.get(name));
  editor.setOption("indentUnit", name.endsWith(".py") ? 4 : 2);
  $("editor-host").hidden = false;
  $("editor-empty").hidden = true;
  document.querySelector(".work-pane").classList.remove("no-files");
  renderTabs();
  editor.refresh();
}

function scheduleSave() {
  const name = fileInEditor();
  if (!name) return;
  unsaved.add(name);
  $("save-status").textContent = "Saving...";
  clearTimeout(saveTimer);
  saveTimer = setTimeout(flushSave, 400);
}

async function writeUnsaved() {
  for (const name of [...unsaved]) {
    unsaved.delete(name);
    const doc = documents.get(name);
    if (!doc) continue;
    try {
      await api(`/api/files/${encodeURIComponent(name)}`, { method: "PUT", body: { content: doc.getValue() } });
      const time = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
      $("save-status").textContent = `${name} saved automatically at ${time}`;
    } catch (err) {
      // Still to be written: the next save tries again.
      unsaved.add(name);
      $("save-status").textContent = `Could not save ${name}: ${err.message}`;
    }
  }
}

// Makes sure what is on disk matches the editor before a command or check reads it.
function flushSave() {
  clearTimeout(saveTimer);
  saveTimer = null;
  saving = saving.then(writeUnsaved);
  return saving;
}

async function saveNow() {
  const name = fileInEditor();
  if (name) unsaved.add(name);
  await flushSave();
}

editor.on("change", (_, change) => { if (change.origin !== "setValue") scheduleSave(); });

// The step's own files come first and cannot be closed. Files opened from the
// menu follow, each in a tab of its own with a close button.
function tabNames() {
  const files = state.step ? state.step.files : [];
  return [...files, ...state.extraTabs.filter((name) => !files.includes(name))];
}

async function renderTabs() {
  let existing = [];
  try {
    existing = (await api("/api/files")).files;
  } catch (_) { /* the tabs still show the files the page knows */ }
  const names = tabNames();
  const tabs = $("tabs");
  tabs.replaceChildren();
  for (const name of names) {
    const tab = element("div", name === state.openFile ? "tab active" : "tab");
    const open = element("button", "name", name);
    open.addEventListener("click", () => openFile(name));
    tab.append(open);
    if (state.extraTabs.includes(name) && !state.step.files.includes(name)) {
      const close = element("button", "close", "×");
      close.title = `Close ${name}`;
      close.setAttribute("aria-label", `Close ${name}`);
      close.addEventListener("click", () => closeTab(name));
      tab.append(close);
    }
    tabs.append(tab);
  }
  const others = existing.filter((name) => !names.includes(name));
  if (others.length) {
    const select = element("select");
    select.append(new Option("Open another file...", ""));
    for (const name of others) select.append(new Option(name, name));
    select.addEventListener("change", () => select.value && openFile(select.value));
    tabs.append(select);
  }
  return others;
}

async function closeTab(name) {
  await flushSave();
  const names = tabNames();
  const index = names.indexOf(name);
  state.extraTabs = state.extraTabs.filter((other) => other !== name);
  documents.delete(name); // opening it again reads the file afresh
  if (state.openFile !== name) {
    renderTabs();
    return;
  }
  const neighbor = names[index + 1] || names[index - 1];
  if (neighbor) await openFile(neighbor);
  else await showEmptyEditor();
}

// For a step with no files of its own, while no other file is open.
async function showEmptyEditor() {
  state.openFile = null;
  $("editor-host").hidden = true;
  $("editor-empty").hidden = false;
  document.querySelector(".work-pane").classList.add("no-files");
  const others = await renderTabs();
  const available = [...tabNames(), ...others];
  const holder = $("other-files");
  holder.replaceChildren();
  if (available.length) holder.append("Your files so far: " + available.join(", ") + ". Open one from the tabs or the menu above.");
}

// Lesson ----------------------------------------------------------------------

function decorateLesson(root) {
  for (const pre of root.querySelectorAll("pre")) {
    const code = pre.querySelector("code");
    if (!code) continue;
    const text = code.textContent.replace(/\n$/, "");
    if (code.classList.contains("language-console")) {
      pre.classList.add("console");
      pre.title = "Click to copy this command to the console";
      const button = element("button", "copy", "To console");
      pre.append(button);
      pre.addEventListener("click", () => {
        $("console-input").value = text;
        $("console-input").focus();
      });
    } else {
      const button = element("button", "copy", "Copy");
      button.addEventListener("click", async () => {
        await navigator.clipboard.writeText(text);
        button.textContent = "Copied";
        setTimeout(() => { button.textContent = "Copy"; }, 1200);
      });
      pre.append(button);
    }
  }
  for (const link of root.querySelectorAll("a[href^='http']")) {
    link.target = "_blank";
    link.rel = "noopener";
  }
}

function renderOutline() {
  const select = $("step-select");
  select.replaceChildren();
  let part = null;
  let group = null;
  let number = 0; // counts the steps to pass. A page to read has no number.
  for (const step of state.steps) {
    if (step.part !== part) {
      part = step.part;
      group = document.createElement("optgroup");
      group.label = part;
      select.append(group);
    }
    if (!step.page) number += 1;
    group.append(new Option(step.page ? step.title : `${step.passed ? "✓ " : ""}${number}. ${step.title}`, step.id));
  }
  if (state.step) select.value = state.step.id;
  const progress = $("progress");
  progress.replaceChildren();
  for (const step of state.steps) {
    if (step.page) continue; // a page to read is not a step to pass
    const mark = element("i", [step.passed ? "passed" : "", state.step && step.id === state.step.id ? "current" : ""].join(" ").trim());
    mark.title = step.title;
    progress.append(mark);
  }
}

function renderResults(results, passed) {
  const list = $("results");
  list.replaceChildren();
  if (!results) return;
  for (const result of results) {
    const item = element("li", result.ok ? "ok" : "fail", result.label);
    if (result.detail) item.append(element("span", "detail", result.detail));
    list.append(item);
  }
  const done = state.step.next ? "This step is done. Press Next to go on." : "This step is done. That was the last one: you have finished the chapter.";
  // A step stays passed once it was. The results shown are those of the latest check, which may have failed since.
  const notNow = state.step.passed
    ? "You passed this step earlier. The latest check did not pass: see the items marked with a cross."
    : "Not there yet. Fix the first item marked with a cross and check again.";
  const summary = element("li", `summary ${passed ? "ok" : ""}`, passed ? done : notNow);
  list.append(summary);
  if (passed) summary.scrollIntoView({ block: "nearest" });
}

// Back and Next sit above the lesson and again beside Check my work. Next stands out once the step is passed.
// After a chapter's last step, Next leads back to the course map.
function renderNav() {
  const step = state.step;
  const onward = step.passed || !step.next;
  for (const button of document.querySelectorAll(".prev-button")) button.disabled = !step.previous;
  for (const button of document.querySelectorAll(".next-button")) {
    button.textContent = step.next ? "Next" : "Course map";
    button.classList.toggle("primary", onward);
    button.classList.toggle("ghost", !onward);
  }
}

// Every move to a step or to the map gets a number. An answer that arrives for an
// earlier move is dropped, so a slow step cannot take the page back from where the
// learner went next.
let navigation = 0;

async function loadStep(id) {
  const mine = ++navigation;
  const wanted = () => mine === navigation;
  // No typing while the step's files are swapped, so no edit can fall between two files.
  lockEditor();
  try {
    await loadStepContent(id, wanted);
  } catch (err) {
    // The failure of a move the learner has already left is of no interest.
    if (wanted()) throw err;
  } finally {
    unlockEditor();
  }
}

// Goes to a step from inside a chapter. When it cannot be opened, the page stays where it is and says why.
async function goToStep(id) {
  try {
    await loadStep(id);
  } catch (err) {
    tutorNotice(`That step could not be opened: ${err.message}`, "error");
    if (state.step) $("step-select").value = state.step.id;
  }
}

async function loadStepContent(id, wanted) {
  await flushSave();
  const step = await api(`/api/steps/${id}`);
  if (!wanted()) return;
  // The step exists and is here: now it is safe to leave the map.
  showChapterView();
  state.step = step;
  state.current = step.id;
  state.chapter = chapterOf(step.id);
  state.steps = state.chapter.steps;
  $("chapter-title").textContent = state.chapter.title;
  state.hintsShown = 0;
  const viewed = state.openFile;
  state.openFile = null;
  $("step-meta").textContent = step.page ? step.part : `Step ${step.number} of ${step.total} · ${step.part}`;
  // A page to read has nothing to check.
  $("check-button").hidden = step.page;
  renderCheckButton();
  $("step-title").textContent = step.title;
  const lesson = $("lesson");
  lesson.innerHTML = step.html; // rendered by the server from the repository's lesson files
  decorateLesson(lesson);
  lesson.scrollTop = 0;
  renderResults(step.results, Boolean(step.results) && step.results.every((result) => result.ok));
  renderNav();
  $("hint-button").hidden = step.hints === 0;
  $("hint-button").disabled = false;
  $("hint-button").textContent = "Hint";
  $("solution-button").hidden = !(step.files.length && (step.passed || step.attempts >= 2));
  $("reset-button").hidden = step.files.length === 0;
  markStepInTutor(step);
  const outline = state.steps.find((s) => s.id === id);
  if (outline) outline.passed = step.passed;
  renderOutline();
  await flushSave();
  if (!wanted()) return;
  for (const name of step.files) documents.delete(name);
  // A step with no files of its own keeps showing a file the learner opened, if any.
  const kept = state.extraTabs.includes(viewed) ? viewed : state.extraTabs[state.extraTabs.length - 1];
  if (step.files.length) await openFile(step.files[0], true);
  else if (kept) await openFile(kept);
  else await showEmptyEditor();
  if (!wanted()) return;
  if (step.needs_cluster && !state.cluster.mode) openSetup();
}

// Course map ------------------------------------------------------------------

function allChapters() {
  return state.course.tracks.flatMap((track) => track.chapters);
}

// A step's key is "chapter/step".
function chapterOf(key) {
  const id = key.split("/")[0];
  return allChapters().find((chapter) => chapter.id === id);
}

async function showMap() {
  const mine = ++navigation;
  await flushSave();
  if (mine !== navigation) return; // the learner opened a step meanwhile
  state.view = "map";
  $("map").hidden = false;
  document.querySelector("main").hidden = true;
  $("chapter-nav").hidden = true;
  $("map-button").hidden = true;
  $("map-notice").hidden = true;
  renderMap();
  $("map").scrollTop = 0;
  // What was passed since the page last asked.
  try {
    await refreshState();
  } catch (_) { /* the map still shows what the page knew */ }
}

function showChapterView() {
  if (state.view === "chapter") return;
  state.view = "chapter";
  $("map").hidden = true;
  document.querySelector("main").hidden = false;
  $("chapter-nav").hidden = false;
  $("map-button").hidden = false;
  // Nothing can scroll while it is hidden. Show the latest lines of both panels.
  output.scrollTop = output.scrollHeight;
  $("tutor-messages").scrollTop = $("tutor-messages").scrollHeight;
}

// Opens a step from the map. The map stays, with the reason, when the step cannot be loaded.
async function openStep(key) {
  const notice = $("map-notice");
  notice.hidden = true;
  try {
    await loadStep(key);
  } catch (err) {
    notice.textContent = `That step could not be opened: ${err.message}`;
    notice.hidden = false;
  }
}

// The chapter the map sends the learner to: the one they are in, or the first one still to do.
function chapterToContinue() {
  const chapters = allChapters();
  const here = state.current ? chapterOf(state.current) : null;
  if (here && !here.done) return here;
  return chapters.find((chapter) => !chapter.done) || null;
}

function describeChapter(chapter) {
  const level = chapter.level ? chapter.level[0].toUpperCase() + chapter.level.slice(1) : "";
  const steps = `${chapter.total} step${chapter.total === 1 ? "" : "s"}`;
  return [level, chapter.minutes ? `about ${chapter.minutes} minutes` : "", steps].filter(Boolean).join(" · ");
}

function chapterStatus(chapter) {
  if (chapter.done) return "Done ✓";
  if (chapter.started) return `${chapter.passed} of ${chapter.total}`;
  return "Not started";
}

function chapterCard(chapter, next) {
  const card = element("article", ["card", chapter.done ? "done" : "", chapter === next ? "current" : ""].join(" ").trim());
  const head = element("div", "card-head");
  head.append(element("h3", "", chapter.title), element("span", "status", chapterStatus(chapter)));
  card.append(head, element("p", "", chapter.summary), element("p", "meta", describeChapter(chapter)));
  const marks = element("div", "progress");
  for (const step of chapter.steps) {
    if (step.page) continue;
    const mark = element("i", step.passed ? "passed" : "");
    mark.title = step.title;
    marks.append(mark);
  }
  card.append(marks);
  if (chapter.starts_from) {
    const from = chapter.starts_from;
    card.append(element("p", "note", from.done
      ? `Starts from "${from.title}", which you have finished.`
      : `Starts from "${from.title}", which you have not finished yet.`));
  }
  if (chapter.needs) card.append(element("p", "note warn", `Needs access to Gemini. ${chapter.needs}`));
  if (chapter.updated) card.append(element("p", "note", "Updated since you finished it."));
  const label = chapter.done ? "Open again" : chapter.started ? "Continue" : "Start";
  const open = element("button", chapter === next ? "primary" : "ghost", label);
  open.addEventListener("click", () => openStep(chapter.resume));
  card.append(open);
  return card;
}

function plannedCard(item) {
  const card = element("article", "card planned");
  const head = element("div", "card-head");
  head.append(element("h3", "", item.title), element("span", "status", "Planned"));
  card.append(head, element("p", "", item.summary));
  return card;
}

// A cluster on GKE costs money for as long as it exists, also on the days the tutorial is not
// open. The map, which is the first thing on screen every time, says so until it is deleted.
function renderBillingReminder() {
  const cluster = state.cluster || {};
  let text = "";
  if (cluster.mode === "gke") {
    text = `Your GKE cluster ${cluster.gke_cluster} exists and is billed to you until you delete it, also while you are not using the tutorial.`;
  } else if (!cluster.mode && cluster.gke_cluster) {
    text = `A GKE setup that did not finish may have left the cluster ${cluster.gke_cluster} and its storage behind. They are billed to you until you delete them.`;
  }
  $("map-billing").hidden = !text;
  $("map-billing-text").textContent = text;
}

function renderMap() {
  renderBillingReminder();
  const next = chapterToContinue();
  const banner = $("map-continue");
  banner.hidden = false;
  const button = $("map-continue-button");
  if (!next) {
    $("map-continue-label").textContent = "All done";
    $("map-continue-where").textContent = "You have finished every chapter there is so far.";
    button.hidden = true;
  } else {
    const step = next.steps.find((s) => s.id === next.resume) || next.steps[0];
    const begun = allChapters().some((chapter) => chapter.started);
    $("map-continue-label").textContent = next.started ? "Continue" : begun ? "Next chapter" : "Start here";
    $("map-continue-where").textContent = next.started ? `${next.title}: ${step.title}` : next.title;
    button.hidden = false;
    button.textContent = next.started ? "Continue" : "Start";
    button.onclick = () => openStep(next.resume);
  }
  const tracks = $("map-tracks");
  tracks.replaceChildren();
  for (const track of state.course.tracks) {
    if (!track.chapters.length && !track.planned.length) continue;
    const section = element("section", "track");
    section.append(element("h2", "", track.title), element("p", "", track.summary));
    const cards = element("div", "cards");
    for (const chapter of track.chapters) cards.append(chapterCard(chapter, next));
    for (const item of track.planned) cards.append(plannedCard(item));
    section.append(cards);
    tracks.append(section);
  }
}

// Console ---------------------------------------------------------------------

const output = $("console-output");

let consoleAtLineStart = true;

function consoleWrite(text, className) {
  if (!text) return;
  const atBottom = output.scrollHeight - output.scrollTop - output.clientHeight < 40;
  // Output such as a JSON reply may not end with a newline. Start notes and
  // the next command on a line of their own.
  if (className && !consoleAtLineStart) output.append("\n");
  consoleAtLineStart = text.endsWith("\n");
  for (const line of text.split(/(?<=\n)/)) {
    const dim = line.startsWith("Warning: no --token-file");
    const span = element("span", dim ? "dim" : className || "", line);
    output.append(span);
  }
  if (atBottom) output.scrollTop = output.scrollHeight;
}

function setRunning(job) {
  state.running = job ? job.id : null;
  $("console-input").disabled = Boolean(job);
  $("console-stop").hidden = !job;
  if (!job) $("console-input").focus();
}

// Ends a command's output with a link that asks the tutor about that command.
// `about` names it for the server: { command, job, started } or, for a refused command,
// { command, message }. The runner numbers its commands from 1 again when it restarts,
// so the time the command started goes along: the runner then refuses to explain
// another command that got the same number.
function explainLink(about) {
  const link = element("button", "explain", "Explain this");
  link.type = "button";
  link.title = "Ask the tutor what this command and its output mean";
  // Kept on the link, so the link can be made again after the page is reloaded.
  link.dataset.about = JSON.stringify(about);
  link.addEventListener("click", () => {
    const mine = element("div", "message user", "Explain: ");
    mine.append(element("code", "", about.command));
    $("tutor-messages").append(mine);
    if (!state.tutor.available) {
      tutorNotice(state.tutor.reason);
      return;
    }
    tutorRequest("/api/tutor/explain", { step: state.step.id, ...about });
  });
  return link;
}

function offerExplanation(about) {
  const atBottom = output.scrollHeight - output.scrollTop - output.clientHeight < 40;
  if (!consoleAtLineStart) output.append("\n");
  consoleAtLineStart = true;
  output.append(explainLink(about), "\n");
  if (atBottom) output.scrollTop = output.scrollHeight;
}

// A command was submitted and has not ended. Until it has, no second one: their
// output would mix, and only one of them could be stopped.
let commandPending = false;

async function runCommand(text) {
  const command = text.trim();
  if (!command || commandPending) return;
  state.history.push(command);
  state.historyIndex = state.history.length;
  consoleWrite(`$ ${command}\n`, "cmd");
  output.scrollTop = output.scrollHeight;
  if (command === "clear") {
    output.replaceChildren();
    consoleAtLineStart = true;
    return;
  }
  commandPending = true;
  $("console-input").disabled = true;
  try {
    await flushSave();
    let response;
    try {
      response = await api("/api/run", { method: "POST", body: { command }, raw: true });
    } catch (err) {
      consoleWrite(`${err.message}\n`, "err");
      offerExplanation({ command, message: err.message });
      return;
    }
    let job = null;
    let failed = false;
    let ended = false;
    try {
      await readEvents(response, (event) => {
        // Also for a background command: the input waits until its first lines are shown.
        if (event.type === "start") {
          setRunning(event.job);
          job = event.job;
        }
        else if (event.type === "out") consoleWrite(event.data);
        else if (event.type === "exit") {
          ended = true;
          if (event.code !== 0) {
            consoleWrite(`(exit code ${event.code})\n`, "err");
            failed = true;
          }
        } else if (event.type === "background") {
          ended = true;
          failed = !event.job.running && event.job.exit_code !== 0;
          if (event.job.running) {
            // Its first lines are on screen. What it prints later is shown from here on.
            shownOutput.set(jobKey(event.job), event.job.printed);
            watchedJobs.set(jobKey(event.job), event.job);
          }
          consoleWrite(event.job.running
            ? "(running in the background; what it prints from now on appears here; stop it with its button above the console)\n"
            : `(exited with code ${event.job.exit_code})\n`, "note");
        }
      });
      if (!ended) consoleWrite("The connection to the runner was lost before the command ended.\n", "err");
    } catch (err) {
      consoleWrite(`The connection to the runner was lost: ${err.message}\n`, "err");
    }
    if (job) offerExplanation({ command, job: job.id, started: job.started });
    // A request to the agent may have made it print something, such as an error. Show that
    // right under the command, and look once more for what arrives a moment later.
    refreshJobs();
    setTimeout(refreshJobs, 700);
    // kubectl, and curl to an actor's proxy, fail when the cluster itself is broken.
    if (failed && /^(kubectl|curl)\b/.test(command)) noteClusterTrouble();
  } finally {
    commandPending = false;
    setRunning(null);
  }
}

$("console-form").addEventListener("submit", (event) => {
  event.preventDefault();
  if (commandPending) return; // what was typed stays in the input
  const input = $("console-input");
  const text = input.value;
  input.value = "";
  runCommand(text);
});

$("console-input").addEventListener("keydown", (event) => {
  if (event.key !== "ArrowUp" && event.key !== "ArrowDown") return;
  event.preventDefault();
  const delta = event.key === "ArrowUp" ? -1 : 1;
  state.historyIndex = Math.max(0, Math.min(state.history.length, state.historyIndex + delta));
  event.target.value = state.history[state.historyIndex] || "";
});

$("console-stop").addEventListener("click", async () => {
  if (state.running) await api(`/api/jobs/${state.running}`, { method: "DELETE" });
});

// Background programs ---------------------------------------------------------
//
// A program such as the agent or an actor's proxy keeps running after its
// first lines are shown. The page looks at the running ones every few seconds
// and after every command, and writes what they printed since into the console.

// Names one run of a program. The runner numbers its commands from 1 again when it restarts.
const jobKey = (job) => `${job.id}:${job.started}`;
// For each background program, how much of its output the console has shown.
const shownOutput = new Map();
// The background programs that were running at the last look.
const watchedJobs = new Map();
// The ones the learner stopped, so that their end is not reported as a surprise.
const stoppedJobs = new Set();

// Writes what a background program printed since the last look. Returns how it is doing now.
async function showNewOutput(job) {
  const key = jobKey(job);
  let detail;
  try {
    detail = await api(`/api/jobs/${job.id}?after=${shownOutput.get(key) || 0}`);
  } catch (_) {
    return null;
  }
  if (jobKey(detail) !== key) return null;
  shownOutput.set(key, detail.printed);
  if (detail.output) {
    consoleWrite(`${job.command} printed:\n`, "note");
    consoleWrite(detail.output, "background");
  }
  return detail;
}

async function lookAtJobs() {
  let jobs;
  try {
    jobs = (await api("/api/jobs")).jobs;
  } catch (_) {
    return;
  }
  // Not into the middle of a command that is still printing. It is shown when that command ends.
  if (!state.running) {
    const running = new Set(jobs.map(jobKey));
    for (const [key, job] of [...watchedJobs]) {
      if (running.has(key)) continue;
      const detail = await showNewOutput(job);
      watchedJobs.delete(key);
      shownOutput.delete(key);
      if (stoppedJobs.delete(key)) consoleWrite(`(stopped: ${job.command})\n`, "note");
      else if (detail) {
        consoleWrite(`(${job.command} stopped running, with exit code ${detail.exit_code})\n`, "err");
        if (job.command.startsWith("kubectl")) noteClusterTrouble();
      }
    }
    for (const job of jobs) {
      const key = jobKey(job);
      // A program this page did not start, or started before a reload: show only what comes from now on.
      if (!shownOutput.has(key)) shownOutput.set(key, job.printed);
      else if (job.printed > shownOutput.get(key)) await showNewOutput(job);
      watchedJobs.set(key, job);
    }
  }
  const holder = $("jobs");
  holder.replaceChildren();
  for (const job of jobs) {
    const chip = element("span", "job");
    const name = element("span", "name", job.command);
    const all = element("button", "", "output");
    all.title = "Show everything this program has printed";
    all.addEventListener("click", async () => {
      const detail = await api(`/api/jobs/${job.id}`);
      consoleWrite(`--- output of: ${detail.command}\n`, "note");
      consoleWrite(detail.output || "(nothing yet)\n", "background");
      consoleWrite("---\n", "note");
      output.scrollTop = output.scrollHeight;
    });
    const stop = element("button", "", "stop");
    stop.addEventListener("click", async () => {
      stoppedJobs.add(jobKey(job));
      await api(`/api/jobs/${job.id}`, { method: "DELETE" });
      refreshJobs();
    });
    chip.append(name, all, stop);
    holder.append(chip);
  }
}

// One look at a time, so that nothing is written twice.
let jobsLook = Promise.resolve();

function refreshJobs() {
  jobsLook = jobsLook.then(lookAtJobs, lookAtJobs);
  return jobsLook;
}

// Checks, hints, solutions ------------------------------------------------------

const checking = new Set(); // the steps whose check is running

// The button belongs to the step on screen: it waits only while that step is being checked.
function renderCheckButton() {
  const button = $("check-button");
  const busy = Boolean(state.step) && checking.has(state.step.id);
  button.disabled = busy;
  button.textContent = busy ? "Checking..." : "Check my work";
}

async function checkWork() {
  const checked = state.step.id;
  if (checking.has(checked)) return;
  checking.add(checked);
  renderCheckButton();
  try {
    await flushSave();
    const result = await api("/api/check", { method: "POST", body: { step: checked } });
    const outline = state.steps.find((s) => s.id === checked);
    if (outline && result.passed) outline.passed = true;
    renderOutline();
    // The map counts what was passed too, and may be what the learner is looking at by now.
    if (state.view === "map") refreshState().catch(() => {});
    if (state.step.id !== checked) return; // the learner moved on while the check ran
    state.step.passed = state.step.passed || result.passed;
    renderNav();
    state.step.attempts = result.attempts;
    renderResults(result.results, result.passed);
    $("solution-button").hidden = !(state.step.files.length && (state.step.passed || result.attempts >= 2));
    if (state.tutor.available) {
      tutorRequest("/api/tutor/feedback", { step: checked });
    } else if (!result.passed && state.step.hints > state.hintsShown) {
      tutorNotice("Stuck? Press Hint for a nudge.");
    }
  } catch (err) {
    if (state.step.id !== checked) return;
    renderResults([{ label: "The check could not run", ok: false, detail: err.message }], false);
    if (/cluster/i.test(err.message)) openSetup();
  } finally {
    checking.delete(checked);
    renderCheckButton();
  }
}

let hintOnItsWay = false;

async function showHint() {
  const step = state.step;
  if (hintOnItsWay || state.hintsShown >= step.hints) return;
  hintOnItsWay = true;
  const number = state.hintsShown + 1;
  try {
    const hint = await api(`/api/steps/${step.id}/hints/${number}`);
    if (state.step !== step) return; // the learner moved on: the hint belongs to the step they left
    // Counted only now, so a hint that could not be fetched is not skipped.
    state.hintsShown = number;
    tutorMessage("hint", `Hint ${number} of ${step.hints}`, hint.html);
    $("hint-button").textContent = number < step.hints ? "Another hint" : "No more hints";
    $("hint-button").disabled = number >= step.hints;
  } catch (err) {
    tutorNotice(`The hint could not be shown: ${err.message}`, "error");
  } finally {
    hintOnItsWay = false;
  }
}

async function showSolution() {
  const step = state.step;
  const dialog = $("solution-dialog");
  if (dialog.open) return;
  let solution;
  try {
    solution = await api(`/api/steps/${step.id}/solution`);
  } catch (err) {
    tutorNotice(err.message);
    return;
  }
  // A second click, or another step, while the answer was on its way.
  if (dialog.open || state.step !== step) return;
  const body = $("solution-body");
  body.replaceChildren();
  for (const [name, content] of Object.entries(solution.files)) {
    body.append(element("h3", "", name), element("pre", "", content));
  }
  dialog.showModal();
}

async function resetStep() {
  const step = state.step;
  const confirmed = await ask({
    title: "Reset this step's files?",
    message: "The step's files go back to how the step begins. Your changes to them will be lost.",
    confirm: "Reset the files",
    danger: true,
  });
  if (!confirmed || state.step !== step) return;
  // No typing while the files are put back: an edit made now would be written over them.
  lockEditor();
  try {
    await flushSave();
    const result = await api(`/api/steps/${step.id}/reset`, { method: "POST" });
    if (state.step !== step) return;
    for (const name of result.files) documents.delete(name);
    if (result.files.length) await openFile(state.openFile && result.files.includes(state.openFile) ? state.openFile : result.files[0], true);
  } catch (err) {
    tutorNotice(`The files could not be reset: ${err.message}`, "error");
  } finally {
    unlockEditor();
  }
}

// Tutor -----------------------------------------------------------------------

function tutorMessage(kind, who, html) {
  const messages = $("tutor-messages");
  const message = element("div", `message ${kind}`);
  if (who) message.append(element("div", "who", who));
  const body = element("div");
  body.innerHTML = html; // rendered by the server with raw HTML escaped
  for (const link of body.querySelectorAll("a[href]")) {
    link.target = "_blank";
    link.rel = "noopener noreferrer";
  }
  message.append(body);
  messages.append(message);
  messages.scrollTop = messages.scrollHeight;
  return message;
}

function tutorNotice(text, kind = "notice") {
  const messages = $("tutor-messages");
  const message = element("div", `message ${kind}`, text);
  messages.append(message);
  messages.scrollTop = messages.scrollHeight;
  return message;
}

// The panel keeps the whole session, so the learner can scroll back. Each step
// starts under a line with its name.
function markStepInTutor(step) {
  const messages = $("tutor-messages");
  // A step the learner left without any exchange leaves no empty section behind.
  while (messages.lastChild && messages.lastChild.matches(".step-mark, .intro")) messages.lastChild.remove();
  const title = `${step.chapter.title} · ${step.page ? step.title : `Step ${step.number} · ${step.title}`}`;
  const marks = messages.querySelectorAll(".step-mark");
  // After a reload the restored panel may already end in this step's section.
  if (!marks.length || marks[marks.length - 1].textContent !== title) messages.append(element("div", "step-mark", title));
  if (!messages.querySelector(".intro")) {
    tutorNotice(!state.tutor.available ? state.tutor.reason : step.page
      ? "Ask me anything about what you built."
      : "Press Check my work and I will look at what you did. You can also ask me anything about this step.", "notice intro");
  }
  messages.scrollTop = messages.scrollHeight;
}

async function tutorRequest(path, body) {
  const waiting = tutorNotice("The tutor is looking at your work...", "notice waiting");
  // The tutor reads the files from disk: write the latest edit first.
  await flushSave();
  // The answer takes the place of the waiting note, so it stays under the step
  // it belongs to even when the learner has moved on.
  // The panel follows the answer only when the waiting note was the last thing in
  // it. A learner who scrolled up or moved on is left where they are.
  const settle = (build) => {
    const messages = $("tutor-messages");
    const last = waiting === messages.lastChild;
    const top = messages.scrollTop;
    const message = build(); // added at the end of the panel, which scrolls to it
    waiting.replaceWith(message);
    messages.scrollTop = last ? messages.scrollHeight : top;
  };
  try {
    const answer = await api(path, { method: "POST", body });
    settle(() => tutorMessage("tutor", "Tutor", answer.html));
  } catch (err) {
    settle(() => tutorNotice(`The tutor could not answer: ${err.message}`, "error"));
  }
}

$("tutor-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const input = $("tutor-input");
  const question = input.value.trim();
  if (!question) return;
  input.value = "";
  const mine = element("div", "message user", question);
  $("tutor-messages").append(mine);
  if (!state.tutor.available) {
    tutorNotice(state.tutor.reason);
    return;
  }
  tutorRequest("/api/tutor/ask", { step: state.step.id, question });
});

// Setup -----------------------------------------------------------------------

function setupMode() {
  return document.querySelector("input[name='setup-mode']:checked").value;
}

async function refreshPreflight() {
  const mode = setupMode();
  $("setup-fields-gke").hidden = mode !== "gke";
  $("setup-fields-existing").hidden = mode !== "existing";
  const list = $("preflight");
  list.replaceChildren();
  if (mode === "existing") {
    $("setup-start").disabled = followingSetup;
    return;
  }
  list.append(element("li", "", "Checking this machine..."));
  $("setup-start").disabled = true;
  try {
    const result = await api(`/api/setup/preflight?mode=${mode}`);
    if (setupMode() !== mode) return;
    list.replaceChildren();
    for (const check of result.checks) {
      const item = element("li", check.ok ? "ok" : "fail", check.name + " ");
      item.append(element("span", "", check.ok ? check.detail : ""));
      if (!check.ok) item.append(element("em", "", `${check.detail}. ${check.fix}`));
      list.append(item);
    }
    $("setup-start").disabled = !result.ok || followingSetup;
  } catch (err) {
    list.replaceChildren(element("li", "fail", err.message));
  }
}

// This page is showing a setup or teardown as it runs. The runner knows of the run too,
// but the page hears of that only when it asks, so it keeps its own word.
let followingSetup = false;

function openSetup() {
  const dialog = $("setup-dialog");
  if (dialog.open) return;
  if (followingSetup) {
    // Closed and opened again during a run: the log and the buttons are as the run left them.
    dialog.showModal();
    return;
  }
  $("setup-log").hidden = true;
  $("setup-status").textContent = state.cluster.mode
    ? `Current cluster: ${describeCluster()}. Setting up another one leaves it running.`
    : state.cluster.gke_cluster
      ? `An unfinished GKE setup left cluster ${state.cluster.gke_cluster} behind.`
      : state.cluster.local_left_behind
        ? "This machine has a local cluster of the tutorial that this copy has not finished setting up. Set up again to use it, or delete it."
        : "";
  $("setup-delete").hidden = !canDeleteCluster();
  for (const [id, value] of [["gke-project", state.defaults.gke_project], ["gke-location", state.defaults.gke_zone], ["gke-cluster", state.defaults.gke_cluster]]) {
    if (!$(id).value) $(id).value = value || "";
  }
  $("setup-title").textContent = state.cluster.mode ? "Your cluster" : "Set up a cluster";
  $("setup-intro").textContent = state.cluster.mode
    ? "To move the course to another cluster, choose where:"
    : "The course runs on a real cluster with Agent Substrate installed. Choose where.";
  dialog.showModal();
  state.healthNote = "";
  refreshHealth({ fresh: true });
  if (state.setup.running) {
    // A setup is still going from before the page was reopened. Pick it up.
    followSetup(() => api("/api/setup/events", { raw: true }), state.setup.kind);
    return;
  }
  refreshPreflight();
}

// Shows a setup or teardown run in the dialog's log as its events arrive, to its end.
// `kind` is "setup" or "teardown". Returns whether the run succeeded.
async function followSetup(request, kind) {
  if (followingSetup) return false;
  followingSetup = true;
  const log = $("setup-log");
  $("setup-start").disabled = true;
  $("setup-delete").disabled = true;
  let ok = false;
  try {
    for (;;) {
      log.hidden = false;
      log.replaceChildren();
      $("setup-status").textContent = "Working...";
      const doneText = kind === "teardown" ? "The cluster is gone." : "Your cluster is ready.";
      let finished = false;
      let refused = "";
      try {
        const response = await request();
        await readEvents(response, (event) => {
          if (event.type === "step") {
            log.append(element("span", "step", `\n[${event.number}/${event.total}] ${event.title}\n`));
            $("setup-status").textContent = `Step ${event.number} of ${event.total}: ${event.title}`;
          } else if (event.type === "out") {
            log.append(event.data);
          } else if (event.type === "done") {
            finished = true;
            ok = event.ok;
            $("setup-status").textContent = ok ? doneText : `Stopped at: ${event.failed}`;
          }
          log.scrollTop = log.scrollHeight;
        });
      } catch (err) {
        refused = err.message;
      }
      // What the runner says now: which cluster the course uses, and whether a run is still going.
      try {
        await refreshState();
      } catch (err) {
        if (!finished) $("setup-status").textContent = `The connection to the tutorial was lost: ${err.message}`;
        break;
      }
      if (finished) break;
      if (!state.setup.running) {
        $("setup-status").textContent = refused || "The connection was lost before the run ended. Look at the cluster's state above, and run it again if needed.";
        break;
      }
      // The run goes on without this page: another page started it, or the connection
      // dropped. Follow it from its beginning.
      await sleep(1000);
      kind = state.setup.kind || kind;
      request = () => api("/api/setup/events", { raw: true });
    }
  } finally {
    followingSetup = false;
    $("setup-start").disabled = false;
    $("setup-delete").disabled = false;
    $("setup-delete").hidden = !canDeleteCluster();
  }
  refreshHealth({ fresh: true });
  // The lesson text and its commands name the cluster's registry and platform: show the open step again.
  if (ok && state.view === "chapter" && state.step) await goToStep(state.step.id);
  return ok;
}

// A cluster the tutorial knows about, including a setup that stopped partway, on GKE or on this machine.
function canDeleteCluster() {
  return Boolean(state.cluster.mode || state.cluster.gke_cluster || state.cluster.local_left_behind);
}

async function deleteCluster() {
  if (followingSetup) return;
  const name = describeCluster() || (state.cluster.gke_cluster ? `GKE ${state.cluster.gke_cluster}` : "local (kind)");
  const confirmed = await ask(state.cluster.mode === "existing"
    ? {
      title: "Stop using this cluster?",
      message: "The tutorial forgets the cluster. Nothing on the cluster is deleted.",
      confirm: "Stop using it",
    }
    : {
      title: `Delete the cluster ${name}?`,
      message: "The cluster and everything on it are deleted. Your files and your progress are kept.",
      confirm: "Delete the cluster",
      danger: true,
    });
  if (!confirmed) return;
  await followSetup(() => api("/api/setup/teardown", { method: "POST", body: {}, raw: true }), "teardown");
  refreshPreflight();
}

async function startSetup() {
  if (followingSetup) return;
  const mode = setupMode();
  const body = {
    mode,
    project: $("gke-project").value,
    location: $("gke-location").value,
    cluster: $("gke-cluster").value,
    context: $("existing-context").value,
    registry: $("existing-registry").value,
    platform: $("existing-platform").value,
  };
  if (mode === "gke") {
    const confirmed = await ask({
      title: "Create a GKE cluster?",
      message: "This creates billable resources in your Google Cloud project. They cost money until you delete the cluster.",
      confirm: "Create the cluster",
    });
    if (!confirmed) return;
  }
  const ok = await followSetup(() => api("/api/setup/run", { method: "POST", body, raw: true }), "setup");
  if (ok) $("setup-start").textContent = "Set up again";
}

function describeCluster() {
  const cluster = state.cluster;
  if (cluster.mode === "kind") return "local (kind)";
  if (cluster.mode === "gke") return `GKE ${cluster.gke_cluster}`;
  if (cluster.mode === "existing") return "your cluster";
  return "";
}

// Settings --------------------------------------------------------------------

function modelAccess() {
  return document.querySelector("input[name='model-access']:checked").value;
}

function openSettings() {
  const s = state.settings;
  const model = state.model;
  document.querySelector(`input[name='model-access'][value='${model.access}']`).checked = true;
  $("set-vertex-project").value = model.project;
  $("set-vertex-location").value = model.location;
  $("set-gemini-key").value = "";
  $("set-tutor-key").value = "";
  $("set-gemini-status").textContent = model.has_gemini_key ? "A key is saved." : "No key saved yet.";
  $("set-forget-key").hidden = !model.has_gemini_key;
  $("set-tutor-key-status").textContent = s.has_tutor_key ? "A key is saved." : "";
  $("set-provider").value = s.tutor_provider;
  $("set-model").value = s.tutor_model;
  $("set-base-url").value = s.tutor_base_url;
  $("set-agent-port").value = s.agent_port;
  $("settings-status").textContent = model.missing;
  toggleSettingsFields();
  $("settings-dialog").showModal();
}

function toggleSettingsFields() {
  $("set-vertex-fields").hidden = modelAccess() !== "vertex";
  $("set-key-fields").hidden = modelAccess() !== "api-key";
  $("set-openai-fields").hidden = $("set-provider").value !== "openai-compatible";
}

async function saveSettings() {
  // An empty field keeps the port. Anything else must be a whole number. The runner checks its range.
  const typed = $("set-agent-port").value.trim();
  const port = typed === "" ? state.settings.agent_port : Number(typed);
  if (!Number.isInteger(port)) {
    $("settings-status").textContent = "The port for your agent must be a whole number.";
    return;
  }
  try {
    applyState(await api("/api/settings", {
      method: "POST",
      body: {
        model_access: modelAccess(),
        vertex_project: $("set-vertex-project").value,
        vertex_location: $("set-vertex-location").value,
        gemini_api_key: $("set-gemini-key").value,
        tutor_api_key: $("set-tutor-key").value,
        tutor_provider: $("set-provider").value,
        tutor_model: $("set-model").value,
        tutor_base_url: $("set-base-url").value,
        agent_port: port,
      },
    }));
  } catch (err) {
    $("settings-status").textContent = err.message;
    return;
  }
  $("settings-dialog").close();
  // The lesson text names the model service and the agent's port, so show it again.
  if (state.view === "chapter" && state.step) await goToStep(state.step.id);
}

async function forgetGeminiKey() {
  try {
    applyState(await api("/api/settings", { method: "POST", body: { forget_gemini_key: true } }));
  } catch (err) {
    $("settings-status").textContent = err.message;
    return;
  }
  // A key in .env or in the shell is not the tutorial's to remove, and stays in use.
  $("set-gemini-status").textContent = state.model.has_gemini_key
    ? "The saved key is removed. A key from .env or your shell is still in use."
    : "No key saved yet.";
  $("set-forget-key").hidden = true;
  $("settings-status").textContent = state.model.missing;
}

// Keeping the panels across a reload ----------------------------------------------

// The console, the tutor panel, and the command history are saved in this
// browser as they change, and put back when the page is loaded again. They
// hold what was already on the page: the server removes credentials from
// console output and tutor answers before the page sees them.
const TRANSCRIPT_KEY = "tutor-transcript";
const KEEP = { console: 4000, tutor: 300, history: 200 };
let transcriptTimer = null;

function saveTranscript() {
  clearTimeout(transcriptTimer);
  transcriptTimer = null;
  if (!state.instance) return;
  const lines = [];
  for (const node of output.childNodes) {
    if (node.nodeType === Node.TEXT_NODE) lines.push({ t: node.textContent });
    else if (node.dataset.about) lines.push({ about: node.dataset.about });
    else lines.push({ c: node.className, t: node.textContent });
  }
  const messages = [];
  for (const node of $("tutor-messages").children) {
    // An answer that is still on its way is not kept: nothing would ever replace the note.
    if (!node.classList.contains("waiting")) messages.push({ c: node.className, h: node.innerHTML });
  }
  let keep = { ...KEEP };
  for (let attempt = 0; attempt < 4; attempt += 1) {
    try {
      localStorage.setItem(TRANSCRIPT_KEY, JSON.stringify({
        instance: state.instance,
        console: lines.slice(-keep.console),
        tutor: messages.slice(-keep.tutor),
        history: state.history.slice(-keep.history),
      }));
      return;
    } catch (_) {
      // The browser's storage is full: keep less.
      keep = { console: keep.console >> 1, tutor: keep.tutor >> 1, history: keep.history };
    }
  }
}

function restoreTranscript() {
  let saved;
  try {
    saved = JSON.parse(localStorage.getItem(TRANSCRIPT_KEY) || "null");
  } catch (_) {
    saved = null;
  }
  // Another copy of the tutorial on the same port has its own console and tutor.
  if (!saved || saved.instance !== state.instance) return;
  for (const line of saved.console || []) {
    if (line.about) output.append(explainLink(JSON.parse(line.about)));
    else if (line.c === undefined) output.append(line.t);
    else output.append(element("span", line.c, line.t));
  }
  consoleAtLineStart = !output.textContent || output.textContent.endsWith("\n");
  output.scrollTop = output.scrollHeight;
  const messages = $("tutor-messages");
  for (const message of saved.tutor || []) {
    const node = element("div", message.c);
    node.innerHTML = message.h; // what this page showed before; the server escaped raw HTML when it rendered it
    messages.append(node);
  }
  messages.scrollTop = messages.scrollHeight;
  state.history = saved.history || [];
  state.historyIndex = state.history.length;
}

function keepTranscript() {
  const changed = () => {
    if (!transcriptTimer) transcriptTimer = setTimeout(saveTranscript, 400);
  };
  const observer = new MutationObserver(changed);
  observer.observe(output, { childList: true });
  observer.observe($("tutor-messages"), { childList: true, subtree: true });
  window.addEventListener("pagehide", saveTranscript);
}

// Startup ---------------------------------------------------------------------

function applyState(data) {
  state.course = data.course;
  state.current = data.current;
  if (state.step) {
    // The same chapter, with what the learner has passed since.
    state.chapter = chapterOf(state.step.id);
    state.steps = state.chapter.steps;
  }
  state.tutor = data.tutor;
  state.settings = data.settings;
  state.model = data.model;
  state.setup = data.setup;
  state.defaults = data.defaults;
  state.cluster = data.cluster;
  state.instance = data.instance;
  $("substrate-version").textContent = data.substrate_version;
  renderHealth();
  $("tutor-model").textContent = state.tutor.available ? `· ${state.tutor.model}` : "· hints only";
  renderOutline();
  if (state.view === "map") renderMap();
  return data;
}

async function refreshState() {
  return applyState(await api("/api/state"));
}

// The cluster's health ----------------------------------------------------------
//
// A cluster can break while the learner is away: a laptop sleeps, and one of
// Substrate's own pods stays unready. The page asks the runner how the cluster
// is every half minute, when the page comes back into view, and when a command
// fails. It says what it finds in the badge, in the console, and in the
// cluster dialog, which also offers to fix it.

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const WHERE_TO_FIX = "Click the cluster's name at the top of the page";

// Asks the runner. With `quiet` the caller writes its own note to the console.
async function refreshHealth({ fresh = false, quiet = false } = {}) {
  if (!state.cluster || !state.cluster.mode) {
    // No cluster, so nothing is known about one, and nothing was said about one.
    state.health = null;
    state.troubleSaid = false;
    renderHealth();
    return null;
  }
  let health;
  try {
    health = await api(`/api/cluster/health${fresh ? "?fresh=true" : ""}`);
  } catch (_) {
    return state.health;
  }
  state.health = health;
  renderHealth();
  // No look was taken: a cluster is being created or deleted. That says nothing about how it is.
  if (!health.checked) return health;
  // Said once, where the learner is looking, when a problem appears and when it is gone.
  // A pod that was just restarted and is still starting is neither.
  if (!health.ok && !state.troubleSaid) {
    state.troubleSaid = true;
    if (!quiet) {
      consoleWrite(`The cluster has a problem: ${health.problems[0].what} ${WHERE_TO_FIX} to ${health.fixable ? "fix it" : "see what to do"}.\n`, "err");
    }
  } else if (health.ok && !health.settling.length && state.troubleSaid) {
    state.troubleSaid = false;
    consoleWrite("The cluster is working again.\n", "note");
  }
  return health;
}

// After something failed that goes through the cluster: says so when the cluster is the likely cause.
async function noteClusterTrouble() {
  const health = await refreshHealth({ fresh: true, quiet: true });
  if (!health || !health.checked || health.ok) return;
  consoleWrite(
    `That may have failed because the cluster has a problem, not because of your work: ${health.problems[0].what} `
    + `${WHERE_TO_FIX} to ${health.fixable ? "fix it" : "see what to do"}.\n`,
    "err",
  );
}

function renderHealth() {
  const badge = $("cluster-badge");
  const mode = state.cluster && state.cluster.mode;
  const health = mode ? state.health : null;
  const trouble = Boolean(health && !health.ok);
  const starting = Boolean(health && health.ok && health.settling.length);
  badge.textContent = mode ? `Cluster: ${describeCluster()}${trouble ? " · problem" : starting ? " · starting" : ""}` : "No cluster yet";
  badge.classList.toggle("missing", !mode);
  badge.classList.toggle("trouble", trouble);
  badge.title = trouble ? `${health.problems[0].what} Click to see it.` : "Cluster setup";
  const panel = $("cluster-health");
  // No look was taken while a cluster is being created or deleted.
  panel.hidden = !health || !health.checked;
  if (panel.hidden) return;
  panel.replaceChildren();
  panel.classList.toggle("trouble", trouble);
  if (trouble) {
    panel.append(element("p", "", health.problems.length === 1 ? "Your cluster has a problem." : "Your cluster has problems."));
    const list = element("ul");
    for (const problem of health.problems) {
      const item = element("li");
      item.append(element("strong", "", problem.what));
      if (problem.detail) item.append(element("span", "", problem.detail));
      if (problem.fix) item.append(element("em", "", `Fix: ${problem.fix}`));
      else if (problem.advice) item.append(element("em", "", problem.advice));
      list.append(item);
    }
    panel.append(list);
  } else if (starting) {
    panel.append(element("p", "", `Your cluster is starting. Not ready yet: ${health.settling.join(", ")}.`));
  } else {
    panel.append(element("p", "ok", "Your cluster is working: everything the course needs on it is running."));
  }
  const buttons = element("div", "health-buttons");
  if (health.fixable) {
    const fix = element("button", "primary", "Fix it");
    fix.disabled = Boolean(state.fixing);
    fix.addEventListener("click", fixCluster);
    buttons.append(fix);
  }
  const again = element("button", "ghost", "Check again");
  again.disabled = Boolean(state.fixing);
  again.addEventListener("click", async () => {
    state.healthNote = "";
    await refreshHealth({ fresh: true });
  });
  buttons.append(again);
  if (state.healthNote) buttons.append(element("span", "health-note", state.healthNote));
  panel.append(buttons);
}

async function fixCluster() {
  if (state.fixing || !state.health) return;
  const fixes = state.health.problems.filter((problem) => problem.fix);
  const endsActors = fixes.some((problem) => problem.ends_actors);
  const confirmed = await ask({
    title: "Fix the cluster?",
    message: `${fixes.map((problem) => problem.fix).join("\n")}\n\n${endsActors
      ? "Actors that are running may crash. kubectl ate revert actor NAME brings one back from its last snapshot."
      : "Your actors and what they saved are kept."}`,
    confirm: "Fix it",
  });
  if (!confirmed) return;
  state.fixing = true;
  state.healthNote = "Working...";
  renderHealth();
  try {
    const { done } = await api("/api/cluster/fix", { method: "POST", body: {} });
    for (const line of done) consoleWrite(`Cluster: ${line}\n`, "note");
    state.healthNote = "Waiting for the cluster to be ready again...";
    renderHealth();
    // What was restarted counts as starting until it is ready, and as a problem again when
    // it keeps crashing or takes too long. The first half minute belongs to what it replaces,
    // which may still be listed. A cluster whose container was started is another matter: it
    // does not answer for a minute or more, and then every pod on it starts again. It gets the
    // whole five minutes, and so does any cluster for as long as it does not answer.
    const wholeCluster = fixes.some((problem) => problem.restarts === "container");
    const started = Date.now();
    let outcome = "The restart did not help. See what the cluster reports above.";
    while (Date.now() - started < 5 * 60 * 1000) {
      await sleep(3000);
      const health = await refreshHealth({ fresh: true });
      if (!state.cluster.mode) {
        outcome = "The cluster is gone.";
        break;
      }
      if (!health) continue;
      if (!health.checked) {
        outcome = "The cluster is being set up or deleted. Look again when that is done.";
        break;
      }
      if (health.ok && !health.settling.length) {
        outcome = "Fixed. The cluster is working again.";
        break;
      }
      if (!health.ok && health.reachable && !wholeCluster && Date.now() - started > 30 * 1000) break;
    }
    state.healthNote = outcome;
  } catch (err) {
    state.healthNote = err.message;
  } finally {
    state.fixing = false;
    renderHealth();
  }
}

$("check-button").addEventListener("click", checkWork);
$("hint-button").addEventListener("click", showHint);
$("solution-button").addEventListener("click", showSolution);
$("reset-button").addEventListener("click", resetStep);
for (const button of document.querySelectorAll(".prev-button")) button.addEventListener("click", () => state.step.previous && goToStep(state.step.previous));
for (const button of document.querySelectorAll(".next-button")) button.addEventListener("click", () => (state.step.next ? goToStep(state.step.next) : showMap()));
$("map-button").addEventListener("click", showMap);
$("step-select").addEventListener("change", (event) => goToStep(event.target.value));
$("cluster-badge").addEventListener("click", openSetup);
$("map-billing-open").addEventListener("click", openSetup);
$("settings-button").addEventListener("click", openSettings);
$("settings-save").addEventListener("click", saveSettings);
$("set-forget-key").addEventListener("click", forgetGeminiKey);
$("settings-close").addEventListener("click", () => $("settings-dialog").close());
$("set-provider").addEventListener("change", toggleSettingsFields);
for (const radio of document.querySelectorAll("input[name='model-access']")) radio.addEventListener("change", toggleSettingsFields);
$("setup-start").addEventListener("click", startSetup);
$("setup-delete").addEventListener("click", deleteCluster);
$("setup-close").addEventListener("click", () => $("setup-dialog").close());
$("solution-close").addEventListener("click", () => $("solution-dialog").close());
for (const radio of document.querySelectorAll("input[name='setup-mode']")) radio.addEventListener("change", refreshPreflight);

(async function start() {
  try {
    if (!(await openSession())) {
      showSignedOut();
      return;
    }
    const data = await refreshState();
    restoreTranscript();
    keepTranscript();
    // The tutorial opens on the course map every time.
    await showMap();
    if (data.setup.running) openSetup();
    refreshJobs();
    refreshHealth();
    polls.push(setInterval(refreshJobs, 2000), setInterval(() => refreshHealth(), 30000));
    // A laptop that slept is where clusters break. Look as soon as the page is in view again.
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) refreshHealth({ fresh: true });
    });
  } catch (err) {
    // Not a blank page. The key is kept when the page has one: the runner may only be starting.
    if (!$("signed-out").hidden) return; // already said, with the reason
    showSignedOut(`The page could not start: ${err.message}. Reload the page to try again.`, { keepKey: true });
  }
})();
