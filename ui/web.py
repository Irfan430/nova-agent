"""
NOVA Web UI
Localhost/LAN control panel for mobile and desktop browsers.
"""
from __future__ import annotations

import json
import socket
import threading
from contextlib import closing
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse


HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>NOVA Web Control</title>
  <style>
    :root {
      --bg: #08111f;
      --panel: #0f1d33;
      --soft: #162743;
      --line: #27466f;
      --text: #eaf2ff;
      --muted: #91a8c9;
      --accent: #3b82f6;
      --danger: #d9485f;
      --ok: #31c48d;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: system-ui, sans-serif;
      background: radial-gradient(circle at top, #0d1b34 0%, var(--bg) 58%);
      color: var(--text);
    }
    .shell {
      max-width: 1280px;
      margin: 0 auto;
      padding: 16px;
      display: grid;
      gap: 16px;
    }
    .hero, .card {
      background: rgba(15, 29, 51, 0.92);
      border: 1px solid var(--line);
      border-radius: 18px;
      padding: 16px;
      backdrop-filter: blur(10px);
    }
    .hero h1 { margin: 0; font-size: 26px; }
    .muted { color: var(--muted); }
    .grid {
      display: grid;
      grid-template-columns: 1.7fr 1fr;
      gap: 16px;
    }
    .stack { display: grid; gap: 16px; }
    .row { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
    .pill {
      display: inline-flex;
      padding: 6px 10px;
      border-radius: 999px;
      background: var(--soft);
      border: 1px solid var(--line);
      color: var(--muted);
      font-size: 13px;
    }
    textarea {
      width: 100%;
      min-height: 100px;
      border-radius: 14px;
      border: 1px solid var(--line);
      background: #0b1729;
      color: var(--text);
      padding: 12px;
      resize: vertical;
    }
    button {
      border: 0;
      border-radius: 12px;
      padding: 12px 16px;
      color: white;
      background: var(--accent);
      font-weight: 700;
    }
    button.stop { background: var(--danger); }
    .list {
      max-height: 300px;
      overflow: auto;
      display: grid;
      gap: 10px;
    }
    .item {
      border-radius: 14px;
      border: 1px solid var(--line);
      background: #0b1729;
      padding: 12px;
      white-space: pre-wrap;
      word-break: break-word;
    }
    .kpi {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 10px;
    }
    .kpi .item { min-height: 90px; }
    .settings {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 10px;
    }
    label {
      display: flex;
      align-items: center;
      gap: 8px;
      border: 1px solid var(--line);
      border-radius: 12px;
      padding: 10px 12px;
      background: #0b1729;
    }
    @media (max-width: 900px) {
      .grid { grid-template-columns: 1fr; }
      .settings, .kpi { grid-template-columns: 1fr; }
    }
  </style>
</head>
<body>
  <div class="shell">
    <section class="hero">
      <div class="row" style="justify-content: space-between;">
        <div>
          <h1>NOVA Web Control</h1>
          <div class="muted">Mobile-friendly localhost control panel</div>
        </div>
        <div class="row">
          <span class="pill" id="status-pill">Ready</span>
          <span class="pill" id="cost-pill">$0.0000</span>
        </div>
      </div>
    </section>

    <section class="grid">
      <div class="stack">
        <div class="card">
          <div class="row" style="justify-content: space-between;">
            <strong>Chat</strong>
            <span class="muted" id="health-line">Health pending...</span>
          </div>
          <div class="list" id="messages" style="margin-top: 12px; max-height: 380px;"></div>
          <div style="margin-top: 12px;">
            <textarea id="prompt" placeholder="Tell NOVA what to do..."></textarea>
            <div class="row" style="margin-top: 10px;">
              <button id="send-btn">Send</button>
              <button id="stop-btn" class="stop">Stop</button>
            </div>
          </div>
        </div>

        <div class="card">
          <strong>Live Actions</strong>
          <div class="list" id="actions" style="margin-top: 12px;"></div>
        </div>

        <div class="card">
          <strong>Latest Result</strong>
          <div class="item" id="result-box" style="margin-top: 12px; min-height: 140px;">Waiting for a completed task...</div>
        </div>

        <div class="card">
          <strong>Results (Pick a Number)</strong>
          <div class="muted" id="selection-hint" style="margin-top: 6px;">No results ready.</div>
          <div class="list" id="results" style="margin-top: 12px; max-height: 320px;"></div>
        </div>
      </div>

      <div class="stack">
        <div class="card">
          <strong>Live Cockpit</strong>
          <div class="kpi" style="margin-top: 12px;">
            <div class="item"><div class="muted">Doing</div><div id="step-text"></div></div>
            <div class="item"><div class="muted">Thinking</div><div id="thinking-text"></div></div>
            <div class="item"><div class="muted">Browser</div><div id="browser-text"></div></div>
            <div class="item"><div class="muted">Visible Action</div><div id="browser-action-text"></div></div>
            <div class="item"><div class="muted">Last Error</div><div id="error-text"></div></div>
            <div class="item"><div class="muted">Current Task</div><div id="task-text"></div></div>
          </div>
        </div>

        <div class="card">
          <strong>Task Queue</strong>
          <div class="list" id="tasks" style="margin-top: 12px; max-height: 280px;"></div>
        </div>

        <div class="card">
          <strong>Settings</strong>
          <div class="settings" style="margin-top: 12px;">
            <label><input type="checkbox" data-setting="voice_input_enabled" />Voice Input</label>
            <label><input type="checkbox" data-setting="voice_output_enabled" />Voice Output</label>
            <label><input type="checkbox" data-setting="wake_word_enabled" />Wake Word</label>
            <label><input type="checkbox" data-setting="vision_enabled" />Vision</label>
            <label><input type="checkbox" data-setting="browser_headless" />Browser Headless</label>
            <label><input type="checkbox" data-setting="always_on_top" />Always On Top</label>
          </div>
          <div class="muted" id="autonomy-line" style="margin-top: 12px;"></div>
        </div>
      </div>
    </section>
  </div>

  <script>
    async function api(path, options = {}) {
      const res = await fetch(path, {
        headers: { "Content-Type": "application/json" },
        ...options,
      });
      return res.json();
    }

    function renderItems(targetId, items, formatter) {
      const el = document.getElementById(targetId);
      el.innerHTML = "";
      items.forEach(item => {
        const div = document.createElement("div");
        div.className = "item";
        div.textContent = formatter(item);
        el.appendChild(div);
      });
    }

    function renderResults(results, awaiting) {
      const el = document.getElementById("results");
      const hint = document.getElementById("selection-hint");
      el.innerHTML = "";
      if (!results || !results.items || results.items.length === 0) {
        hint.textContent = "No results ready.";
        return;
      }
      hint.textContent = awaiting ? "Reply with: open <number> / play <number>" : "Results captured.";
      results.items.slice(0, 12).forEach(item => {
        const div = document.createElement("div");
        div.className = "item";
        const idx = item.index || (results.items.indexOf(item) + 1);
        const title = item.title || item.text || "";
        const price = item.price ? ` — ${item.price}` : "";
        const url = item.url || item.href || "";
        div.textContent = `${idx}. ${title.slice(0, 140)}${price}${url ? "\\n" + url : ""}`;
        div.style.cursor = "pointer";
        div.onclick = () => api("/api/message", { method: "POST", body: JSON.stringify({ text: `open ${idx}` }) });
        el.appendChild(div);
      });
    }

    async function refresh() {
      const snapshot = await api("/api/snapshot");
      const policyText = snapshot.task_policy || "waiting";
      const answerSource = snapshot.answer_source || "pending";
      const answerFlags = `${answerSource}${snapshot.headless_used ? " | headless" : ""}${snapshot.web_verification_used ? " | verified" : ""}`;
      document.getElementById("status-pill").textContent = snapshot.status || "Ready";
      document.getElementById("cost-pill").textContent = snapshot.cost_status || "$0.0000";
      document.getElementById("step-text").textContent = snapshot.current_step || "Waiting...";
      document.getElementById("thinking-text").textContent = `${snapshot.current_thinking || ""}${snapshot.current_thinking ? "\n" : ""}Policy: ${policyText}\nSource: ${answerFlags}`;
      document.getElementById("browser-text").textContent =
        `${snapshot.active_browser || snapshot.default_browser || "chromium"} | ${snapshot.browser_engine_in_use || snapshot.browser_mode || "idle"} | ${snapshot.browser_progress || "idle"} | results: ${snapshot.results_collected || 0}`;
      document.getElementById("browser-action-text").textContent =
        snapshot.browser_last_obstruction || snapshot.browser_retry_reason || snapshot.browser_preflight || snapshot.visible_action || "Waiting for browser work...";
      document.getElementById("error-text").textContent = snapshot.last_error || "";
      const lastResult = snapshot.last_result || {};
      document.getElementById("result-box").textContent =
        lastResult.summary
          ? `${lastResult.state || "done"} | ${lastResult.goal || ""}\n${lastResult.task_policy ? "Policy: " + lastResult.task_policy + "\\n" : ""}${lastResult.answer_source ? "Source: " + lastResult.answer_source + "\\n" : ""}${lastResult.active_browser ? "Browser: " + lastResult.active_browser + "\\n" : ""}${lastResult.browser_preflight ? "Preflight: " + lastResult.browser_preflight + "\\n" : ""}${lastResult.page_title ? "Page: " + lastResult.page_title + "\\n" : ""}${lastResult.page_url ? "URL: " + lastResult.page_url + "\\n" : ""}${lastResult.selected_result_index ? "Selected result: #" + lastResult.selected_result_index + "\\n" : ""}${lastResult.price_summary ? "Price summary: " + lastResult.price_summary + "\\n" : ""}${lastResult.summary}\n${lastResult.extracted_items && lastResult.extracted_items.length ? "Items:\\n" + JSON.stringify(lastResult.extracted_items, null, 2).slice(0, 900) + "\\n" : ""}${lastResult.result ? JSON.stringify(lastResult.result, null, 2).slice(0, 900) : ""}`
          : "Waiting for a completed task...";

      const activeTask = (snapshot.tasks || []).find(t => t.state === "running") || (snapshot.tasks || []).slice(-1)[0];
      document.getElementById("task-text").textContent = activeTask ? `${activeTask.task_id} [${activeTask.state}] ${activeTask.goal}` : "No active task";

      const health = snapshot.health || {};
      document.getElementById("health-line").textContent =
        "Health: " + Object.entries(health).map(([k, v]) => `${k}:${v === null ? "skip" : v ? "ok" : "fail"}`).join("  ");

      renderItems("messages", (snapshot.messages || []).slice(-80), item =>
        `${item.role.toUpperCase()} [${item.status}] ${item.timestamp.slice(11,19)}\n${item.content}`
      );
      renderItems("actions", (snapshot.tool_events || []).slice(-50), item =>
        `${item.timestamp.slice(11,19)} ${item.tool}.${item.function} [${item.success === null ? "..." : item.success ? "ok" : "fail"}]\n${item.message || ""}\n${item.output_preview || ""}${item.error ? "\\nerror: " + item.error : ""}`
      );
      renderItems("tasks", (snapshot.tasks || []).slice(-30), item =>
        `${item.task_id} [${item.state}] ${item.mode}\n${item.goal}\n${item.summary || ""}`
      );
      renderResults(snapshot.last_results || {}, snapshot.awaiting_selection);

      const settings = snapshot.settings || {};
      document.querySelectorAll("[data-setting]").forEach(input => {
        input.checked = !!settings[input.dataset.setting];
      });
      document.getElementById("autonomy-line").textContent =
        `Autonomy: ${settings.autonomy_mode || "unknown"} | Cost cap: $${(settings.session_cost_limit_usd || 0).toFixed(2)}`;
    }

    document.getElementById("send-btn").addEventListener("click", async () => {
      const prompt = document.getElementById("prompt");
      const text = prompt.value.trim();
      if (!text) return;
      await api("/api/message", { method: "POST", body: JSON.stringify({ text }) });
      prompt.value = "";
      refresh();
    });

    document.getElementById("stop-btn").addEventListener("click", async () => {
      await api("/api/stop", { method: "POST", body: JSON.stringify({}) });
      refresh();
    });

    document.querySelectorAll("[data-setting]").forEach(input => {
      input.addEventListener("change", async () => {
        await api("/api/settings", {
          method: "POST",
          body: JSON.stringify({ key: input.dataset.setting, value: input.checked }),
        });
        refresh();
      });
    });

    document.getElementById("prompt").addEventListener("keydown", async e => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        document.getElementById("send-btn").click();
      }
    });

    refresh();
    setInterval(refresh, 1200);
  </script>
</body>
</html>
"""


MOBILE_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no" />
  <title>NOVA Mobile</title>
  <style>
    :root {
      --bg: #07101c;
      --panel: #0c182b;
      --line: #203754;
      --text: #f3f7ff;
      --muted: #94a8c8;
      --accent: #2563eb;
      --danger: #e11d48;
    }
    * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
    body {
      margin: 0;
      font-family: system-ui, sans-serif;
      background: linear-gradient(180deg, #0a1730 0%, var(--bg) 40%);
      color: var(--text);
    }
    .app {
      width: 100%;
      max-width: 430px;
      min-height: 100vh;
      margin: 0 auto;
      padding: 14px 12px 28px;
      display: grid;
      gap: 12px;
    }
    .card {
      background: rgba(12, 24, 43, 0.96);
      border: 1px solid var(--line);
      border-radius: 20px;
      padding: 14px;
    }
    h1 { margin: 0; font-size: 24px; }
    .muted { color: var(--muted); font-size: 13px; }
    .row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
    .pill {
      border-radius: 999px;
      border: 1px solid var(--line);
      padding: 7px 10px;
      font-size: 12px;
      background: #101f38;
      color: var(--muted);
    }
    .feed {
      display: grid;
      gap: 10px;
      max-height: 260px;
      overflow: auto;
    }
    .bubble {
      background: #0a1424;
      border: 1px solid var(--line);
      border-radius: 16px;
      padding: 10px 12px;
      white-space: pre-wrap;
      word-break: break-word;
    }
    textarea {
      width: 100%;
      min-height: 104px;
      resize: none;
      border-radius: 16px;
      border: 1px solid var(--line);
      background: #091321;
      color: var(--text);
      padding: 12px;
      font-size: 15px;
    }
    button {
      flex: 1;
      min-height: 48px;
      border: 0;
      border-radius: 14px;
      font-weight: 800;
      color: white;
      background: var(--accent);
    }
    button.stop { background: var(--danger); }
    .mini-grid {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 10px;
    }
    .mini-grid .bubble { min-height: 88px; }
    .settings {
      display: grid;
      gap: 8px;
    }
    label {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      padding: 12px;
      border-radius: 14px;
      border: 1px solid var(--line);
      background: #0a1424;
      font-size: 14px;
    }
  </style>
</head>
<body>
  <div class="app">
    <section class="card">
      <div class="row" style="justify-content: space-between; align-items: flex-start;">
        <div>
          <h1>NOVA Mobile</h1>
          <div class="muted">Touch-first remote control</div>
        </div>
        <div class="pill" id="status-pill">Ready</div>
      </div>
      <div class="row" style="margin-top: 10px;">
        <div class="pill" id="cost-pill">$0.0000</div>
        <div class="pill" id="health-line">Health pending...</div>
      </div>
    </section>

    <section class="card">
      <div class="muted">Command</div>
      <textarea id="prompt" placeholder="Tell NOVA what to do..."></textarea>
      <div class="row" style="margin-top: 10px;">
        <button id="send-btn">Send</button>
        <button id="stop-btn" class="stop">Stop</button>
      </div>
    </section>

    <section class="card">
      <div class="mini-grid">
        <div class="bubble"><div class="muted">Doing</div><div id="step-text"></div></div>
        <div class="bubble"><div class="muted">Thinking</div><div id="thinking-text"></div></div>
      </div>
      <div class="mini-grid" style="margin-top: 10px;">
        <div class="bubble"><div class="muted">Browser</div><div id="browser-text"></div></div>
        <div class="bubble"><div class="muted">Visible Action</div><div id="browser-action-text"></div></div>
      </div>
      <div class="bubble" style="margin-top: 10px;"><div class="muted">Last Error</div><div id="error-text"></div></div>
    </section>

    <section class="card">
      <div class="muted">Conversation</div>
      <div class="feed" id="messages" style="margin-top: 10px;"></div>
    </section>

    <section class="card">
      <div class="muted">Live Actions</div>
      <div class="feed" id="actions" style="margin-top: 10px; max-height: 220px;"></div>
    </section>

    <section class="card">
      <div class="muted">Latest Result</div>
      <div class="bubble" id="result-box" style="margin-top: 10px; min-height: 110px;">Waiting for a completed task...</div>
    </section>

    <section class="card">
      <div class="muted">Results (Pick a Number)</div>
      <div class="muted" id="selection-hint" style="margin-top: 6px;">No results ready.</div>
      <div class="feed" id="results" style="margin-top: 10px; max-height: 220px;"></div>
    </section>

    <section class="card">
      <div class="muted">Recent Tasks</div>
      <div class="feed" id="tasks" style="margin-top: 10px; max-height: 220px;"></div>
    </section>

    <section class="card">
      <div class="muted">Settings</div>
      <div class="settings" style="margin-top: 10px;">
        <label>Voice Input <input type="checkbox" data-setting="voice_input_enabled" /></label>
        <label>Voice Output <input type="checkbox" data-setting="voice_output_enabled" /></label>
        <label>Wake Word <input type="checkbox" data-setting="wake_word_enabled" /></label>
        <label>Vision <input type="checkbox" data-setting="vision_enabled" /></label>
        <label>Browser Headless <input type="checkbox" data-setting="browser_headless" /></label>
        <label>Telegram <input type="checkbox" data-setting="telegram_enabled" /></label>
      </div>
      <div class="muted" id="autonomy-line" style="margin-top: 10px;"></div>
    </section>
  </div>
  <script>
    async function api(path, options = {}) {
      const res = await fetch(path, {
        headers: { "Content-Type": "application/json" },
        ...options,
      });
      return res.json();
    }
    function renderItems(targetId, items, formatter) {
      const el = document.getElementById(targetId);
      el.innerHTML = "";
      items.forEach(item => {
        const div = document.createElement("div");
        div.className = "bubble";
        div.textContent = formatter(item);
        el.appendChild(div);
      });
    }
    function renderResults(results, awaiting) {
      const el = document.getElementById("results");
      const hint = document.getElementById("selection-hint");
      el.innerHTML = "";
      if (!results || !results.items || results.items.length === 0) {
        hint.textContent = "No results ready.";
        return;
      }
      hint.textContent = awaiting ? "Reply with: open <number> / play <number>" : "Results captured.";
      results.items.slice(0, 10).forEach(item => {
        const div = document.createElement("div");
        div.className = "bubble";
        const idx = item.index || (results.items.indexOf(item) + 1);
        const title = item.title || item.text || "";
        const price = item.price ? ` — ${item.price}` : "";
        const url = item.url || item.href || "";
        div.textContent = `${idx}. ${title.slice(0, 120)}${price}${url ? "\\n" + url : ""}`;
        div.style.cursor = "pointer";
        div.onclick = () => api("/api/message", { method: "POST", body: JSON.stringify({ text: `open ${idx}` }) });
        el.appendChild(div);
      });
    }
    async function refresh() {
      const snapshot = await api("/api/snapshot");
      const policyText = snapshot.task_policy || "waiting";
      const answerSource = snapshot.answer_source || "pending";
      const answerFlags = `${answerSource}${snapshot.headless_used ? " | headless" : ""}${snapshot.web_verification_used ? " | verified" : ""}`;
      document.getElementById("status-pill").textContent = snapshot.status || "Ready";
      document.getElementById("cost-pill").textContent = snapshot.cost_status || "$0.0000";
      document.getElementById("step-text").textContent = snapshot.current_step || "Waiting...";
      document.getElementById("thinking-text").textContent = `${snapshot.current_thinking || ""}${snapshot.current_thinking ? "\n" : ""}Policy: ${policyText}\nSource: ${answerFlags}`;
      document.getElementById("browser-text").textContent = `${snapshot.active_browser || snapshot.default_browser || "chromium"} | ${snapshot.browser_engine_in_use || snapshot.browser_mode || "idle"} | ${snapshot.browser_progress || "idle"} | ${snapshot.results_collected || 0}`;
      document.getElementById("browser-action-text").textContent = snapshot.browser_last_obstruction || snapshot.browser_retry_reason || snapshot.browser_preflight || snapshot.visible_action || "Waiting for browser work...";
      document.getElementById("error-text").textContent = snapshot.last_error || "";
      const lastResult = snapshot.last_result || {};
      document.getElementById("result-box").textContent =
        lastResult.summary
          ? `${lastResult.state || "done"} | ${lastResult.goal || ""}\n${lastResult.task_policy ? "Policy: " + lastResult.task_policy + "\\n" : ""}${lastResult.answer_source ? "Source: " + lastResult.answer_source + "\\n" : ""}${lastResult.active_browser ? "Browser: " + lastResult.active_browser + "\\n" : ""}${lastResult.browser_preflight ? "Preflight: " + lastResult.browser_preflight + "\\n" : ""}${lastResult.page_title ? "Page: " + lastResult.page_title + "\\n" : ""}${lastResult.page_url ? "URL: " + lastResult.page_url + "\\n" : ""}${lastResult.selected_result_index ? "Selected result: #" + lastResult.selected_result_index + "\\n" : ""}${lastResult.price_summary ? "Price summary: " + lastResult.price_summary + "\\n" : ""}${lastResult.summary}\n${lastResult.extracted_items && lastResult.extracted_items.length ? "Items:\\n" + JSON.stringify(lastResult.extracted_items, null, 2).slice(0, 700) + "\\n" : ""}${lastResult.result ? JSON.stringify(lastResult.result, null, 2).slice(0, 700) : ""}`
          : "Waiting for a completed task...";
      const health = snapshot.health || {};
      document.getElementById("health-line").textContent = Object.entries(health).map(([k, v]) => `${k}:${v === null ? "skip" : v ? "ok" : "fail"}`).join("  ");
      renderItems("messages", (snapshot.messages || []).slice(-40), item => `${item.role.toUpperCase()} [${item.status}]\\n${item.content}`);
      renderItems("actions", (snapshot.tool_events || []).slice(-30), item => `${item.tool}.${item.function} [${item.success === null ? "..." : item.success ? "ok" : "fail"}]\\n${item.message || ""}\\n${item.output_preview || ""}`);
      renderItems("tasks", (snapshot.tasks || []).slice(-20), item => `${item.state} | ${item.mode}\\n${item.goal}\\n${item.summary || ""}`);
      renderResults(snapshot.last_results || {}, snapshot.awaiting_selection);
      const settings = snapshot.settings || {};
      document.querySelectorAll("[data-setting]").forEach(input => input.checked = !!settings[input.dataset.setting]);
      document.getElementById("autonomy-line").textContent = `Autonomy: ${settings.autonomy_mode || "unknown"} | Telegram: ${settings.telegram_enabled ? "on" : "off"}`;
    }
    document.getElementById("send-btn").addEventListener("click", async () => {
      const prompt = document.getElementById("prompt");
      const text = prompt.value.trim();
      if (!text) return;
      await api("/api/message", { method: "POST", body: JSON.stringify({ text }) });
      prompt.value = "";
      refresh();
    });
    document.getElementById("stop-btn").addEventListener("click", async () => {
      await api("/api/stop", { method: "POST", body: JSON.stringify({}) });
      refresh();
    });
    document.querySelectorAll("[data-setting]").forEach(input => {
      input.addEventListener("change", async () => {
        await api("/api/settings", { method: "POST", body: JSON.stringify({ key: input.dataset.setting, value: input.checked }) });
        refresh();
      });
    });
    document.getElementById("prompt").addEventListener("keydown", e => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        document.getElementById("send-btn").click();
      }
    });
    refresh();
    setInterval(refresh, 1200);
  </script>
</body>
</html>
"""


def _local_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            return sock.getsockname()[0]
    except Exception:
        return "127.0.0.1"


class _ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True


def _port_is_available(host: str, port: int) -> bool:
    bind_host = host if host not in {"0.0.0.0", ""} else "127.0.0.1"
    with closing(socket.socket(socket.AF_INET, socket.SOCK_STREAM)) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((bind_host, port))
            return True
        except OSError:
            return False


def _find_available_port(host: str, preferred_port: int, attempts: int = 30) -> int:
    if _port_is_available(host, preferred_port):
        return preferred_port
    for port in range(preferred_port + 1, preferred_port + attempts + 1):
        if _port_is_available(host, port):
            return port
    raise OSError(f"No free port found in range {preferred_port}-{preferred_port + attempts}")


class NovaWebServer:
    def __init__(self, controller, host: str = "0.0.0.0", port: int = 8765):
        self.controller = controller
        self.host = host
        self.port = port
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        controller = self.controller

        class Handler(BaseHTTPRequestHandler):
            def _send_json(self, payload, status=HTTPStatus.OK):
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _read_json(self):
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length) if length else b"{}"
                return json.loads(raw.decode("utf-8") or "{}")

            def log_message(self, format, *args):
                return

            def do_GET(self):
                path = urlparse(self.path).path
                if path == "/":
                    body = HTML.encode("utf-8")
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if path == "/mobile":
                    body = MOBILE_HTML.encode("utf-8")
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if path == "/api/snapshot":
                    self._send_json(controller.snapshot())
                    return
                self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)

            def do_POST(self):
                path = urlparse(self.path).path
                data = self._read_json()
                if path == "/api/message":
                    text = (data.get("text") or "").strip()
                    if not text:
                        self._send_json({"success": False, "error": "Empty message"}, status=HTTPStatus.BAD_REQUEST)
                        return
                    controller.submit_message(text)
                    self._send_json({"success": True, "queued": True})
                    return
                if path == "/api/settings":
                    key = data.get("key")
                    value = data.get("value")
                    controller.update_setting(key, value)
                    self._send_json({"success": True})
                    return
                if path == "/api/stop":
                    controller.stop_active_task()
                    self._send_json({"success": True})
                    return
                self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)

        chosen_port = _find_available_port(self.host, self.port)
        if chosen_port != self.port:
            print(f"NOVA web port {self.port} is busy, using {chosen_port} instead.")
            self.port = chosen_port
        self._server = _ReusableThreadingHTTPServer((self.host, self.port), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def urls(self) -> dict[str, str]:
        lan_ip = _local_ip()
        return {
            "localhost": f"http://127.0.0.1:{self.port}",
            "lan": f"http://{lan_ip}:{self.port}",
            "mobile_localhost": f"http://127.0.0.1:{self.port}/mobile",
            "mobile_lan": f"http://{lan_ip}:{self.port}/mobile",
        }

    def wait_forever(self) -> None:
        if not self._thread:
            return
        self._thread.join()

    def shutdown(self) -> None:
        if self._server:
            self._server.shutdown()
            self._server.server_close()
        if self._thread:
            self._thread.join(timeout=5)
