/** @odoo-module **/
// Guide glossary links ("…#g-term"): the web client drops the URL hash, so remember the
// anchor on click (or on page load) and scroll to it once the glossary article renders.
const KEY = "nffcd_doc_anchor";
let pending = null;

function remember(hash) {
    pending = { hash, t: Date.now() };
    try {
        localStorage.setItem(KEY, JSON.stringify(pending));
    } catch {
        // storage blocked: in-tab navigation still works through `pending`
    }
}

try {
    pending = JSON.parse(localStorage.getItem(KEY) || "null");
} catch {
    pending = null;
}
if (window.location.hash.startsWith("#g-")) {
    remember(window.location.hash);
}

document.addEventListener(
    "click",
    (ev) => {
        const link = ev.target.closest && ev.target.closest("a[href*='#g-']");
        if (link) {
            remember(new URL(link.href, window.location.href).hash);
        }
    },
    true
);

new MutationObserver(() => {
    if (!pending) {
        return;
    }
    if (Date.now() - pending.t > 20000) {
        pending = null;
        return;
    }
    const target = document.getElementById(pending.hash.slice(1));
    if (target) {
        pending = null;
        try {
            localStorage.removeItem(KEY);
        } catch {
            // ignore
        }
        target.scrollIntoView({ block: "center" });
        target.classList.add("nffcd_doc_hit");
    }
}).observe(document.documentElement, { childList: true, subtree: true });
