/** @odoo-module **/
// «جرّبني» player: a guide link "#try-<tour name>" opens the tour's screen and walks the user
// over its fields/buttons with a bubble («التالي / السابق / إنهاء»). The screen is covered by a
// transparent shield while the tour runs, so nothing can be typed, clicked or saved.
// Tour definitions live in registry "web_tour.tours" (see tours/accounting_tours.js).
import { registry } from "@web/core/registry";

const KEY = "nffcd_try_tour";
const MAX_AGE = 30 * 60 * 1000;
const WAIT_MS = 6000;
const tours = registry.category("web_tour.tours");

let state = null; // {name, i, dir, back, t}
let ui = null;
let timer = null;
let token = 0;
let lastBack = null;

function save() {
    try {
        if (state) {
            sessionStorage.setItem(KEY, JSON.stringify(state));
        } else {
            sessionStorage.removeItem(KEY);
        }
    } catch {
        // storage blocked: the tour still runs inside this page
    }
}

function steps() {
    const tour = state && tours.get(state.name, null);
    if (!tour) {
        return [];
    }
    return tour.steps().filter((s) => !(s.isActive || []).includes("auto"));
}

function visible(el) {
    return el && el.getClientRects().length > 0;
}

function find(selector) {
    try {
        return [...document.querySelectorAll(selector)].find(visible) || null;
    } catch {
        return null;
    }
}

function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) {
        node.className = cls;
    }
    if (text) {
        node.textContent = text;
    }
    return node;
}

function buildUi() {
    if (ui) {
        return ui;
    }
    const shield = el("div", "nffcd_try_shield");
    const hole = el("div", "nffcd_try_hole");
    const bubble = el("div", "nffcd_try_bubble");
    bubble.setAttribute("dir", "rtl");
    const close = el("button", "nffcd_try_close", "✕");
    close.title = "إنهاء التجربة";
    const text = el("div", "nffcd_try_text");
    const foot = el("div", "nffcd_try_foot");
    const count = el("span", "nffcd_try_count");
    const prev = el("button", "btn btn-light btn-sm nffcd_try_prev", "السابق");
    const next = el("button", "btn btn-primary btn-sm nffcd_try_next", "التالي");
    foot.append(count, prev, next);
    bubble.append(close, text, foot);
    document.body.append(shield, hole, bubble);
    close.addEventListener("click", () => finish(false));
    prev.addEventListener("click", () => go(-1));
    next.addEventListener("click", () => {
        if (!state) {
            backToGuide();
        } else if (next.dataset.end) {
            finish(true);
        } else {
            go(1);
        }
    });
    ui = { shield, hole, bubble, text, count, prev, next };
    return ui;
}

function removeUi() {
    clearInterval(timer);
    timer = null;
    if (ui) {
        ui.shield.remove();
        ui.hole.remove();
        ui.bubble.remove();
        ui = null;
    }
}

function place(target) {
    if (!ui) {
        return;
    }
    const { hole, bubble } = ui;
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const bw = bubble.offsetWidth;
    const bh = bubble.offsetHeight;
    if (!target) {
        hole.style.display = "none";
        bubble.style.left = `${Math.max(8, (vw - bw) / 2)}px`;
        bubble.style.top = `${Math.max(8, (vh - bh) / 3)}px`;
        return;
    }
    const r = target.getBoundingClientRect();
    hole.style.display = "block";
    hole.style.left = `${r.left - 4}px`;
    hole.style.top = `${r.top - 4}px`;
    hole.style.width = `${r.width + 8}px`;
    hole.style.height = `${r.height + 8}px`;
    let top = r.bottom + 12;
    if (top + bh > vh - 8) {
        top = r.top - bh - 12;
    }
    if (top < 8) {
        top = Math.min(Math.max(8, r.top + 12), vh - bh - 8);
    }
    const left = Math.min(Math.max(8, r.left + r.width / 2 - bw / 2), vw - bw - 8);
    bubble.style.top = `${top}px`;
    bubble.style.left = `${left}px`;
}

function render(content, target, i, total) {
    const u = buildUi();
    u.text.textContent = content;
    u.count.textContent = total ? `${i + 1} / ${total}` : "";
    u.prev.style.visibility = i > 0 && total ? "visible" : "hidden";
    const last = !total || i >= total - 1;
    u.next.textContent = total ? (last ? "خلصت ✔" : "التالي") : "ارجع للدليل";
    u.next.dataset.end = last ? "1" : "";
    if (target) {
        target.scrollIntoView({ block: "center", inline: "nearest" });
    }
    clearInterval(timer);
    place(target);
    timer = setInterval(() => place(target && target.isConnected ? target : null), 250);
}

async function show() {
    const list = steps();
    if (!state || !list.length) {
        finish(false);
        return;
    }
    const my = ++token;
    if (state.i < 0) {
        state.i = 0;
    }
    if (state.i >= list.length) {
        state.i = list.length - 1;
    }
    const step = list[state.i];
    render("لحظة…", null, state.i, list.length);
    const start = Date.now();
    let target = find(step.trigger);
    while (!target && Date.now() - start < WAIT_MS) {
        await new Promise((r) => setTimeout(r, 200));
        if (my !== token) {
            return;
        }
        target = find(step.trigger);
    }
    if (my !== token) {
        return;
    }
    if (!target) {
        // not on this screen (optional step, or hidden for this user): skip it
        const nextI = state.i + (state.dir || 1);
        if (nextI < 0 || nextI >= list.length) {
            render(step.content, null, state.i, list.length);
            return;
        }
        state.i = nextI;
        save();
        return show();
    }
    render(step.content, target, state.i, list.length);
}

function go(dir) {
    const list = steps();
    const step = list[state.i];
    state.dir = dir;
    if (dir > 0 && step && step.run === "click") {
        const target = find(step.trigger);
        state.i += 1;
        save();
        if (target) {
            target.click();
        }
    } else {
        state.i += dir;
        save();
    }
    show();
}

function finish(done) {
    lastBack = state && state.back;
    token++;
    state = null;
    save();
    if (!done) {
        removeUi();
        return;
    }
    render("خلصت التجربة 👍 دلوقتي تقدر تعمل ده بنفسك. ارجع للدليل لو محتاج الخطوات تاني.", null, 0, 0);
}

function backToGuide() {
    removeUi();
    if (lastBack && lastBack !== window.location.pathname + window.location.search) {
        nav.go(lastBack);
    }
}

// page navigation goes through here (tests replace `nav.go` to see where a click leads)
export const nav = { go: (url) => window.location.assign(url) };

// From a guide link the tour always opens its own screen (the guide article is a form too,
// so "a form is on screen" can't mean "already there"). `here: true` starts on the current page.
export function startTryTour(name, { here = false } = {}) {
    const tour = tours.get(name, null);
    if (!tour) {
        return false;
    }
    state = { name, i: 0, dir: 1, back: window.location.pathname + window.location.search, t: Date.now() };
    save();
    if (tour.url && !here) {
        nav.go(tour.url);
    } else {
        show();
    }
    return true;
}

document.addEventListener(
    "click",
    (ev) => {
        const link = ev.target.closest && ev.target.closest("a[href*='#try-']");
        if (!link) {
            return;
        }
        const name = new URL(link.href, window.location.href).hash.slice(5);
        if (name && tours.contains(name)) {
            ev.preventDefault();
            ev.stopPropagation();
            startTryTour(name);
        }
    },
    true
);

// keep the keyboard away from the screen while a tour runs (Esc ends it)
document.addEventListener(
    "keydown",
    (ev) => {
        if (!ui || ev.target.closest?.(".nffcd_try_bubble")) {
            return;
        }
        ev.preventDefault();
        ev.stopPropagation();
        if (ev.key === "Escape") {
            finish(false);
        }
    },
    true
);

try {
    state = JSON.parse(sessionStorage.getItem(KEY) || "null");
} catch {
    state = null;
}
if (state && Date.now() - state.t > MAX_AGE) {
    state = null;
    save();
}
if (state) {
    const resume = () => setTimeout(show, 300);
    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", resume);
    } else {
        resume();
    }
}
