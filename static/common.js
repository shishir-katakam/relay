"use strict";
const $ = (id) => document.getElementById(id);
const esc = (v) =>
  String(v ?? "").replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
  );
const ic = (name, cls = "") =>
  `<svg class="icon ${cls}" aria-hidden="true"><use href="/static/icons.svg#${name}"/></svg>`;
const btn = (id, name, icon, cls = "outline") =>
  `<button id="${id}" class="${cls}">${icon ? ic(icon) : ""}${esc(name)}</button>`;
const tool = (id, name, icon, cls = "") =>
  `<button type="button" class="iconbtn ${cls}" title="${name}" aria-label="${name}" id="${id}">${ic(icon)}</button>`;
const motion = matchMedia("(prefers-reduced-motion: reduce)");
const dialog = $("dialog");
let account,
  noticeTimer,
  working = false;
function note(text) {
  clearTimeout(noticeTimer);
  if (dialog.open) {
    $("issue").textContent = text;
    return;
  }
  $("notice").textContent = text;
  noticeTimer = setTimeout(() => ($("notice").textContent = ""), 4600);
}
async function request(path, data) {
  const res = await fetch(path, {
    method: data ? "POST" : "GET",
    headers: { "Content-Type": "application/json" },
    body: data ? JSON.stringify(data) : undefined,
    signal: AbortSignal.timeout(38000),
  });
  const j = await res.json().catch(() => ({ detail: "Service unavailable." }));
  if (!res.ok) {
    if (res.status === 401 && path === "/api") {
      location.reload();
    }
    throw Object.assign(new Error(j.detail || "Please retry."), { status: res.status });
  }
  return j;
}
const api = (action, data = {}) => request("/api", { action, ...data });
async function task(f, control) {
  if (working) return;
  const old = control?.innerHTML;
  try {
    working = true;
    $("issue").textContent = "";
    if (control) {
      control.disabled = true;
      control.innerHTML = ic("loader-circle", "spin") + " Working";
    }
    await f();
  } catch (e) {
    note(e.name === "TimeoutError" ? "Timed out. Refresh before retrying." : e.message);
  } finally {
    working = false;
    if (control && control.isConnected) {
      control.innerHTML = old;
      control.disabled = false;
    }
  }
}
function modal(title, body, wide = false, locked = false) {
  $("issue").textContent = "";
  $("modaltitle").textContent = title;
  $("content").innerHTML = body;
  dialog.className = wide ? "wide" : "";
  $("close").hidden = locked;
  dialog.oncancel = (e) => {
    if (locked) e.preventDefault();
  };
  if (!dialog.open) dialog.showModal();
}
$("close").onclick = () => dialog.close();
function download(name, data, type = "text/plain") {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([data], { type }));
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}
async function copy(text) {
  try {
    await navigator.clipboard.writeText(text);
    note("Copied to clipboard");
  } catch {
    note("Select the text to copy manually.");
  }
}
function login(demo) {
  modal(
    "Sign in to " + document.title.split(" ·")[0],
    `<form id="login" class="stack"><label>Username<input required name="username" autocomplete="username"></label><label>Password<input required type="password" name="password" autocomplete="current-password"></label><button class="primary">Sign in</button></form>${demo ? '<button id="try" class="full outline">Explore a new demo</button>' : ""}<small>Use an account created by your workspace administrator.</small>`,
    false,
    true,
  );
  $("login").onsubmit = (e) => {
    e.preventDefault();
    task(async () => {
      const d = new FormData(e.target);
      await request("/auth", { name: d.get("username"), password: d.get("password") });
      location.reload();
    });
  };
  if ($("try"))
    $("try").onclick = () =>
      task(async () => {
        await request("/auth", { guest: true });
        location.reload();
      });
}
$("account").onclick = () => {
  if (!account) return;
  modal(
    "Workspace",
    `<h3>${esc(account.guest ? "Demo workspace" : account.name)}</h3><p>${account.guest ? "This sample session expires at " + new Date(account.guest * 1000).toLocaleTimeString() + ". Signing out erases the demo, including your changes." : "Your private workspace is active on this device."}</p>${btn("exit", account.guest ? "End demo and sign in" : "Sign out", "log-out")}`,
  );
  $("exit").onclick = () =>
    task(async () => {
      await request("/logout", {});
      try {
        sessionStorage.setItem("signedout", "1");
        location.reload();
      } catch {
        location.replace(location.pathname + "?signin");
      }
    });
};
async function boot() {
  try {
    const s = await request("/session");
    account = s.account;
    let signedOut = new URLSearchParams(location.search).has("signin");
    try {
      signedOut = signedOut || !!sessionStorage.getItem("signedout");
    } catch {}
    if (!account && s.demo && !signedOut) account = await request("/auth", { guest: true });
    if (!account) {
      login(s.demo);
      return;
    }
    try {
      sessionStorage.removeItem("signedout");
    } catch {}
    if (signedOut) history.replaceState(null, "", location.pathname);
    $("account").innerHTML =
      `<span class="avatar" aria-hidden="true">${account.guest ? "D" : esc(account.name.slice(0, 2).toUpperCase())}</span><span>${esc(account.guest ? "Demo" : account.name)}</span><span class="assist"> workspace</span>${ic("chevron-down")}`;
    await init();
  } catch (e) {
    modal(
      "Could not load workspace",
      "<p>" + esc(e.message) + "</p>" + btn("retry", "Retry", "refresh-cw"),
      false,
      true,
    );
    $("retry").onclick = () => location.reload();
  }
}
