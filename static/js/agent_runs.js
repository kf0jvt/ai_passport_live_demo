// Run panel: trigger an agent, poll its status once a second, render the reasoning log.
// Buttons carry data-agent (agent key) and data-target (record id); the panel is #run-panel.
document.addEventListener("DOMContentLoaded", function () {
  var panel = document.getElementById("run-panel");
  var buttons = document.querySelectorAll("[data-agent]");
  if (!panel || !buttons.length) { return; }

  var log = document.getElementById("run-log");
  var link = document.getElementById("run-link");
  var meta = document.getElementById("run-meta");
  var result = document.getElementById("run-result");

  // Collapse or expand the log and result; the title line stays so the run is still identifiable.
  var body = document.getElementById("run-body");
  var toggle = document.getElementById("run-toggle");
  function setCollapsed(collapsed) {
    body.hidden = collapsed;
    toggle.textContent = collapsed ? "Show details" : "Hide details";
    toggle.setAttribute("aria-expanded", collapsed ? "false" : "true");
  }
  toggle.addEventListener("click", function () { setCollapsed(!body.hidden); });

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) { node.className = cls; }
    if (text !== undefined) { node.textContent = text; }
    return node;
  }

  // One line per step. textContent only, so model output can never inject markup.
  function renderStep(step) {
    var row = el("div", "step " + step.kind);
    if (step.kind === "tool_call") {
      row.appendChild(el("span", "tag", "call"));
      row.appendChild(el("span", "mono", step.tool + "(" + JSON.stringify(step.arguments) + ")"));
    } else if (step.kind === "tool_result") {
      row.appendChild(el("span", "tag", "result"));
      row.appendChild(el("span", "mono", step.result + (step.truncated ? " …" : "")));
    } else if (step.kind === "verdict") {
      row.appendChild(el("span", "tag", "verdict"));
      row.appendChild(el("span", "mono", JSON.stringify(step.output)));
    } else {
      row.appendChild(el("span", "tag", step.kind === "narration" ? "agent" : step.kind));
      row.appendChild(el("span", "", step.text || ""));
    }
    return row;
  }

  function render(run) {
    link.textContent = run.agent + " · " + run.run_number + " · " + run.run_status;
    link.href = "/agent-runs/" + run.run_id;
    var facts = [];
    if (run.model) { facts.push("Model " + run.model); }
    if (run.passport_outcome) { facts.push("Passport " + run.passport_outcome + " (decision " + run.passport_decision_id + ")"); }
    if (run.duration_ms) { facts.push((run.duration_ms / 1000).toFixed(1) + " s"); }
    meta.textContent = facts.join(" · ");
    log.replaceChildren.apply(log, run.steps.map(renderStep));
    if (run.terminal) {
      result.textContent = run.outcome_summary || run.error || "";
      result.className = "run-result " + run.run_status;
    }
  }

  function poll(runId) {
    fetch("/api/agent_runs/" + runId)
      .then(function (r) { return r.json(); })
      .then(function (run) {
        render(run);
        // Reload on a terminal state so holds, statuses and notes show what the agent did.
        if (run.terminal) { window.location.reload(); } else { setTimeout(function () { poll(runId); }, 1000); }
      })
      .catch(function () { setTimeout(function () { poll(runId); }, 2000); });
  }

  // A run was already in flight when the page loaded (e.g. a refresh): resume following it.
  if (panel.dataset.activeRun) {
    buttons.forEach(function (b) { b.disabled = true; });
    poll(panel.dataset.activeRun);
  }

  buttons.forEach(function (button) {
    button.addEventListener("click", function () {
      buttons.forEach(function (b) { b.disabled = true; });  // one run per record at a time
      panel.hidden = false;
      setCollapsed(false);  // a new run always opens expanded
      link.textContent = "Starting…";
      link.removeAttribute("href");
      meta.textContent = "";
      log.replaceChildren();
      result.textContent = "";
      fetch("/api/agents/" + button.dataset.agent + "/run/" + button.dataset.target, { method: "POST" })
        .then(function (r) { return r.json().then(function (body) { return { ok: r.ok, body: body }; }); })
        .then(function (res) {
          if (!res.ok) {
            link.textContent = "Could not start";
            result.textContent = res.body.error;
            result.className = "run-result failed";
            buttons.forEach(function (b) { b.disabled = false; });
            return;
          }
          poll(res.body.run_id);
        });
    });
  });
});
