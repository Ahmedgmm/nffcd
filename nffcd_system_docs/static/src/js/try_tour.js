/** @odoo-module **/
// «جرّبني» player: a guide link "#try-<tour name>" opens the tour's screen and walks the user
// over its fields/buttons with a bubble («التالي / السابق / إنهاء»). The screen is covered by a
// transparent shield while the tour runs, so nothing can be typed, clicked or saved.
// Tour definitions live in registry "web_tour.tours" (see tours/accounting_tours.js).
//
// Cycles (registry "nffcd_try_cycles", see tours/cheque_cycle_tours.js) chain several screens:
//   "#try-<cycle>"        look-only: plays the tour of each stage, one screen after the other;
//                         a stage with `real` opens the finished example record instead of an empty screen
//                         (looked up by domain; not found or no access = the empty screen);
//   "#do-<cycle>[-<n>]"   hands-on: the screen stays open for typing, the bubble sits in the corner and
//                         says what to do; the user saves real documents and moves on when ready.
import { cookie } from "@web/core/browser/cookie";
import { rpc } from "@web/core/network/rpc";
import { registry } from "@web/core/registry";
import { session } from "@web/session";

const KEY = "nffcd_try_tour";
const MAX_AGE = 30 * 60 * 1000;
const WAIT_MS = 6000;
const MAX_AGE_DO = 12 * 60 * 60 * 1000; // hands-on work can wait for an approval
const tours = registry.category("web_tour.tours");
const cycles = registry.category("nffcd_try_cycles");

let state = null; // {name, i, dir, back, t} + in a cycle {cycle, stage, mode: "look" | "do"}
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

function stages() {
    return (state && state.cycle && cycles.get(state.cycle, null)?.stages) || [];
}

function handsOn() {
    return Boolean(state && state.mode === "do");
}

function steps() {
    if (handsOn()) {
        return stages()[state.stage]?.do || [];
    }
    if (state && state.real) {
        return stages()[state.stage]?.real.steps || [];
    }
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
    const stage = el("div", "nffcd_try_stage");
    const text = el("div", "nffcd_try_text");
    const foot = el("div", "nffcd_try_foot");
    const count = el("span", "nffcd_try_count");
    const prev = el("button", "btn btn-light btn-sm nffcd_try_prev", "السابق");
    const next = el("button", "btn btn-primary btn-sm nffcd_try_next", "التالي");
    foot.append(count, prev, next);
    bubble.append(close, stage, text, foot);
    document.body.append(shield, hole, bubble);
    close.addEventListener("click", () => finish(false));
    prev.addEventListener("click", () => go(-1));
    next.addEventListener("click", () => {
        if (!state) {
            backToGuide();
        } else if (next.dataset.end) {
            if (state.cycle && state.stage < stages().length - 1) {
                goStage(state.stage + 1);
            } else {
                finish(true);
            }
        } else {
            go(1);
        }
    });
    ui = { shield, hole, bubble, stage, text, count, prev, next };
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
    if (bubble.classList.contains("nffcd_try_docked")) {
        // hands-on: the bubble stays in its corner (CSS), only the frame follows the field
        hole.style.display = target ? "block" : "none";
        if (target) {
            const box = target.getBoundingClientRect();
            hole.style.left = `${box.left - 4}px`;
            hole.style.top = `${box.top - 4}px`;
            hole.style.width = `${box.width + 8}px`;
            hole.style.height = `${box.height + 8}px`;
        }
        return;
    }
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
    const doing = handsOn();
    const all = stages();
    u.shield.style.display = doing ? "none" : "";
    u.hole.classList.toggle("nffcd_try_hole_do", doing);
    u.bubble.classList.toggle("nffcd_try_docked", doing);
    if (doing) {
        u.bubble.style.left = u.bubble.style.top = "";
    }
    u.stage.textContent = all.length
        ? `${doing ? "✍️" : "👀"} المرحلة ${state.stage + 1} من ${all.length}: ${all[state.stage].title}`
        : "";
    u.text.textContent = content;
    u.count.textContent = total ? `${i + 1} / ${total}` : "";
    u.prev.style.visibility = i > 0 && total ? "visible" : "hidden";
    const last = !total || i >= total - 1;
    u.next.textContent = total ? (last ? "خلصت ✔" : "التالي") : "ارجع للدليل";
    if (total && last && all.length && state.stage < all.length - 1) {
        u.next.textContent = doing ? "خلّصت المرحلة، اللي بعدها" : "المرحلة اللي بعدها";
    }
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
    if (handsOn()) {
        // the user moves freely between screens: never skip a step, frame the field when it shows up
        const first = find(step.trigger);
        render(step.content, first, state.i, list.length);
        clearInterval(timer);
        timer = setInterval(() => place(find(step.trigger)), 250);
        return;
    }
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
    if (!handsOn() && dir > 0 && step && step.run === "click") {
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

function goStage(n) {
    const stage = stages()[n];
    state.stage = n;
    state.name = stage.tour;
    state.i = 0;
    state.dir = 1;
    state.t = Date.now();
    state.real = false;
    if (!handsOn() && stage.real) {
        openReal(stage);
        return;
    }
    save();
    nav.go((handsOn() && stage.doUrl) || tours.get(stage.tour).url);
}

// The example record can belong to a company the user has access to but did not select now:
// it is selected for the demo only, and put back when the demo ends.
async function openReal(stage) {
    const my = state;
    const allowed = Object.keys(session.user_companies?.allowed_companies || {}).map(Number);
    let record = null;
    try {
        const found = await rpc(`/web/dataset/call_kw/${stage.real.model}/search_read`, {
            model: stage.real.model,
            method: "search_read",
            args: [stage.real.domain, ["company_id"]],
            kwargs: { limit: 1, order: "id desc", context: { allowed_company_ids: allowed } },
        }, { silent: true });
        record = found[0] || null;
    } catch {
        record = null; // no access to this app: show the empty screen
    }
    if (state !== my) {
        return;
    }
    if (!record) {
        save();
        nav.go(tours.get(stage.tour).url);
        return;
    }
    const company = record.company_id && record.company_id[0];
    const current = String(cookie.get("cids") || "");
    if (company && Number(current.split("-")[0]) !== company) {
        state.cids ??= current;
        cookie.set("cids", String(company));
    }
    state.real = true;
    save();
    nav.go(`${stage.real.url}/${record.id}`);
}

function restoreCompany() {
    if (state && state.cids !== undefined) {
        if (state.cids) {
            cookie.set("cids", state.cids);
        } else {
            cookie.delete("cids");
        }
        return true;
    }
    return false;
}

function finish(done) {
    const doing = handsOn();
    lastBack = state && state.back;
    const switched = restoreCompany();
    token++;
    state = null;
    save();
    if (!done) {
        removeUi();
        if (switched) {
            nav.go(lastBack || "/odoo"); // the page still shows the example's company
        }
        return;
    }
    render(
        doing
            ? "مبروك 🎉 خلّصت الدورة كلها بنفسك. ارجع للدليل لو محتاج أي مرحلة تاني."
            : "خلصت التجربة 👍 دلوقتي تقدر تعمل ده بنفسك. ارجع للدليل لو محتاج الخطوات تاني.",
        null, 0, 0
    );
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

// Start a cycle at a stage (0 = first). mode "look" locks the screen, "do" leaves it open for typing.
export function startTryCycle(name, { mode = "look", stage = 0 } = {}) {
    const cycle = cycles.get(name, null);
    if (!cycle || !cycle.stages[stage]) {
        return false;
    }
    state = { cycle: name, mode, back: window.location.pathname + window.location.search };
    goStage(stage);
    return true;
}

// replay the saved step on this page, the way a page load does (tests)
export function resumeTry() {
    show();
}

document.addEventListener(
    "click",
    (ev) => {
        const link = ev.target.closest && ev.target.closest("a[href*='#try-'], a[href*='#do-']");
        if (!link) {
            return;
        }
        const hash = new URL(link.href, window.location.href).hash;
        const [, kind, key, stage] = hash.match(/^#(try|do)-(\w+)(?:-(\d+))?$/) || [];
        if (key && cycles.contains(key)) {
            ev.preventDefault();
            ev.stopPropagation();
            startTryCycle(key, { mode: kind === "do" ? "do" : "look", stage: stage ? Number(stage) - 1 : 0 });
            return;
        }
        const name = hash.slice(5);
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
        if (!ui || handsOn() || ev.target.closest?.(".nffcd_try_bubble")) {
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
if (state && Date.now() - state.t > (state.mode === "do" ? MAX_AGE_DO : MAX_AGE)) {
    restoreCompany();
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
