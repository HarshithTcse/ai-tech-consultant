const state = {
  emails: [],
  selectedEmailId: null,
  selectedDetail: null,
  selectedDraftId: null,
  globalSettings: null,
};

function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function showToast(message) {
  const el = document.getElementById("toast");
  el.textContent = message;
  el.classList.remove("hidden");
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => el.classList.add("hidden"), 4000);
}

async function api(url, options = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.error || `Request failed (${res.status})`);
  }
  return data;
}

function openConfirmModal(title, message) {
  return new Promise((resolve) => {
    const modal = document.getElementById("confirm-modal");
    document.getElementById("modal-title").textContent = title;
    document.getElementById("modal-message").textContent = message;
    modal.classList.remove("hidden");

    const cancelBtn = document.getElementById("modal-cancel-btn");
    const confirmBtn = document.getElementById("modal-confirm-btn");

    const cleanup = (result) => {
      modal.classList.add("hidden");
      cancelBtn.removeEventListener("click", onCancel);
      confirmBtn.removeEventListener("click", onConfirm);
      resolve(result);
    };
    const onCancel = () => cleanup(false);
    const onConfirm = () => cleanup(true);

    cancelBtn.addEventListener("click", onCancel);
    confirmBtn.addEventListener("click", onConfirm);
  });
}

function statusPillClass(status) {
  if (status === "AUTO_SENT") return "pill-info";
  if (["APPROVED_SENT", "EDITED_SENT", "CUSTOM_SENT"].includes(status)) return "pill-success";
  if (["ESCALATED", "FAILED"].includes(status)) return "pill-danger";
  if (status === "AWAITING_REVIEW" || status === "PENDING_REVIEW") return "pill-warn";
  return "pill-neutral";
}

function statusDisplayLabel(status) {
  if (status === "AUTO_SENT") return "AUTO_SENT (Simulated)";
  if (status === "AWAITING_REVIEW") return "PENDING HUMAN REVIEW";
  return status;
}

async function withButtonLoading(buttonEl, busyLabel, fn) {
  if (!buttonEl) {
    return fn();
  }
  const origText = buttonEl.textContent;
  const origDisabled = buttonEl.disabled;
  buttonEl.disabled = true;
  buttonEl.textContent = busyLabel;
  try {
    return await fn();
  } finally {
    buttonEl.disabled = origDisabled;
    buttonEl.textContent = origText;
  }
}

async function refreshHealth() {
  try {
    const health = await api("/health");
    const kbPill = document.getElementById("kb-status-pill");
    const articles = Number(health.kbHealth.articleCount || 0);
    const chunks = Number(health.kbHealth.chunkCount || 0);
    if (health.kbHealth.healthy) {
      if (articles > 0) {
        kbPill.textContent = `Task 1 KB: Connected (${articles} articles, ${chunks} chunks)`;
        kbPill.className = "pill pill-success";
      } else {
        kbPill.textContent = "Task 1 KB: Connected (Empty — 0 articles indexed)";
        kbPill.className = "pill pill-warn";
      }
    } else if (health.kbHealth.reachable) {
      kbPill.textContent = "Task 1 KB: Degraded";
      kbPill.className = "pill pill-warn";
    } else {
      kbPill.textContent = "Task 1 KB: Offline (Safe Escalation)";
      kbPill.className = "pill pill-danger";
    }

    const claudePill = document.getElementById("claude-status-pill");
    const credBanner = document.getElementById("credential-banner");
    if (health.anthropicConfigured) {
      claudePill.textContent = `Claude Key: Configured (${health.anthropicKeySource || "ENV"})`;
      claudePill.className = "pill pill-success";
      credBanner.classList.add("hidden");
      credBanner.textContent = "";
    } else {
      claudePill.textContent = "Claude Key: Missing (Fallback Mode)";
      claudePill.className = "pill pill-danger";
      credBanner.textContent =
        "Anthropic API key is not configured — email classification and drafting are running in safe human-escalation fallback mode.";
      credBanner.classList.remove("hidden");
    }

    document.getElementById("model-pill").textContent = `Model: ${health.claudeModel}`;
    renderKillSwitchBanner(health.automation.globalKillSwitch);
  } catch (err) {
    showToast(err.message);
  }
}

function renderKillSwitchBanner(killActive) {
  const banner = document.getElementById("kill-switch-banner");
  const label = document.getElementById("kill-switch-label");
  const btn = document.getElementById("toggle-kill-switch-btn");
  if (killActive) {
    banner.className = "kill-banner kill-active";
    label.textContent = "KILL SWITCH ACTIVE (All Auto-Sends Blocked)";
    btn.textContent = "Deactivate Kill Switch";
    btn.className = "btn btn-secondary btn-sm";
  } else {
    banner.className = "kill-banner kill-inactive";
    label.textContent = "Kill Switch Off";
    btn.textContent = "Activate Kill Switch";
    btn.className = "btn btn-danger btn-sm";
  }
}

async function loadEmails() {
  const search = document.getElementById("search-input").value.trim();
  const category = document.getElementById("category-filter").value;
  const status = document.getElementById("status-filter").value;
  const qs = new URLSearchParams();
  if (search) qs.set("search", search);
  if (category) qs.set("category", category);
  if (status) qs.set("status", status);

  const data = await api(`/api/emails?${qs.toString()}`);
  state.emails = data.items;
  document.getElementById("email-count").textContent = `${data.total} email(s)`;

  const listEl = document.getElementById("email-list");
  if (data.items.length === 0) {
    listEl.innerHTML = category
      ? `<div class="muted small-meta">No emails currently classified as <strong>${escapeHtml(category)}</strong>. Category filtering only matches already-classified emails; select <strong>All Categories</strong> to triage unclassified emails.</div>`
      : `<div class="muted small-meta">No emails match your filters.</div>`;
    return;
  }

  listEl.innerHTML = data.items
    .map((item) => {
      const cat = item.classification
        ? `${escapeHtml(item.classification.category)} / ${escapeHtml(item.classification.subtype)}`
        : "Unclassified";
      const urg = item.classification ? item.classification.urgency : "—";
      const selectedClass = item.emailId === state.selectedEmailId ? "selected" : "";
      return `
        <div class="email-item ${selectedClass}" data-email-id="${escapeHtml(item.emailId)}">
          <div class="row-between">
            <span class="small-meta muted">${escapeHtml(item.senderName)}</span>
            <span class="pill ${statusPillClass(item.processingStatus)}">${escapeHtml(statusDisplayLabel(item.processingStatus))}</span>
          </div>
          <div class="email-item-subject">${escapeHtml(item.subject)}</div>
          <div class="email-item-meta">
            <span class="pill pill-neutral">${cat}</span>
            <span>Urgency: ${escapeHtml(urg)}</span>
          </div>
        </div>
      `;
    })
    .join("");

  for (const card of listEl.querySelectorAll(".email-item")) {
    card.addEventListener("click", () => {
      selectEmail(card.getAttribute("data-email-id"));
    });
  }
}

async function selectEmail(emailId) {
  state.selectedEmailId = emailId;
  state.selectedDraftId = null;
  await loadEmails();
  const detail = await api(`/api/emails/${encodeURIComponent(emailId)}`);
  state.selectedDetail = detail;
  if (detail.drafts.length > 0) {
    state.selectedDraftId = detail.drafts[0].draftId;
  }
  renderEmailDetail();
}

function renderEmailDetail() {
  const pane = document.getElementById("detail-pane");
  const d = state.selectedDetail;
  if (!d) {
    pane.innerHTML = `<div class="card empty-state"><h3>Select an email</h3></div>`;
    return;
  }

  const { email, threadMessages, classification, kbLookups, drafts, outboundSends, subtypeEligibility } = d;
  const activeDraft =
    drafts.find((dr) => dr.draftId === state.selectedDraftId) || drafts[0] || null;

  const attachmentsHtml = email.attachments.length
    ? `<div class="small-meta muted">Attachments: ${email.attachments.map((a) => `${escapeHtml(a.filename)} (${escapeHtml(a.mimeType)})`).join(", ")}</div>`
    : "";

  const threadHtml = threadMessages.length > 1
    ? `<details class="thread-list"><summary class="small-meta">Previous Thread (${threadMessages.length} messages)</summary>${threadMessages
        .map(
          (m) => `
          <div class="thread-msg">
            <div><strong>${escapeHtml(m.senderName)}</strong> (${escapeHtml(m.direction)}) &bull; <span class="muted">${escapeHtml(m.sentAt)}</span></div>
            <div>${escapeHtml(m.body)}</div>
          </div>`,
        )
        .join("")}</details>`
    : "";

  const classIsFallback =
    classification &&
    (classification.modelName.startsWith("none:") ||
      classification.subtype === "CLASSIFICATION_FAILED");

  const classHtml = classification
    ? `
      <div class="row-between">
        <div>
          <span class="pill ${classIsFallback ? "pill-danger" : "pill-info"}">${escapeHtml(classification.category)} / ${escapeHtml(classification.subtype)}</span>
          ${classIsFallback ? `<span class="pill pill-danger">Fallback Used (Not AI Classified)</span>` : `<span class="pill pill-success">AI Classified (${escapeHtml(classification.modelName)})</span>`}
          <span class="pill pill-neutral">Urgency: ${escapeHtml(classification.urgency)}</span>
          <span class="pill pill-neutral">Sentiment: ${escapeHtml(classification.sentiment)}</span>
          <span class="pill pill-neutral">Confidence: ${(classification.confidence * 100).toFixed(0)}%</span>
        </div>
        <button id="classify-btn" class="btn btn-secondary btn-sm">Re-Classify</button>
      </div>
      <p><strong>Summary:</strong> ${escapeHtml(classification.shortSummary)}</p>
      <p class="small-meta"><strong>Intent:</strong> ${escapeHtml(classification.customerIntent)}</p>
      ${classification.importantExtractedDetails?.failureReason ? `<div class="alert alert-danger"><strong>Provider Error:</strong> ${escapeHtml(classification.importantExtractedDetails.failureReason)}</div>` : ""}
      ${classification.promptInjectionDetected ? `<div class="alert alert-danger">Prompt-injection signals detected — locked to human review.</div>` : ""}
      ${classification.requiresHumanReview ? `<div class="alert alert-warn">Classification requires mandatory human review.</div>` : ""}
      ${subtypeEligibility ? `<div class="small-meta muted">Subtype Streak: <strong>${subtypeEligibility.consecutiveCleanStreak} / ${subtypeEligibility.requiredStreak}</strong> &bull; Eligible: ${subtypeEligibility.eligible ? "Yes" : "No"} &bull; Auto-Send Active: ${subtypeEligibility.state.autoSendEnabled ? "Yes" : "No"}</div>` : ""}
    `
    : `<div class="row-between"><span class="muted">Not classified yet.</span><button id="classify-btn" class="btn btn-primary btn-sm">Classify Email</button></div>`;

  const kbHtml = kbLookups.length
    ? kbLookups
        .map((kb) => {
          const citHtml = kb.citations.length
            ? `<div class="citation-list">${kb.citations
                .map(
                  (c) => `
                  <div class="citation-item">
                    <div><strong>${escapeHtml(c.title || "Help Article")}</strong> ${c.sectionHeading ? `— ${escapeHtml(c.sectionHeading)}` : ""}</div>
                    <div><a href="${escapeHtml(c.sourceUrl)}" target="_blank" rel="noopener noreferrer">${escapeHtml(c.sourceUrl)}</a></div>
                  </div>`,
                )
                .join("")}</div>`
            : `<div class="small-meta muted">No citations attached.</div>`;

          const statusBanner = kb.abstained || kb.status !== "ANSWERED"
            ? `<div class="alert alert-warn">KB ${escapeHtml(kb.status)}: ${escapeHtml(kb.abstentionReason || kb.errorMessage || "Escalated to human review.")}</div>`
            : "";

          return `
            <div style="margin-bottom:10px;">
              <div class="small-meta"><strong>Query:</strong> ${escapeHtml(kb.question)} <span class="pill pill-neutral">${escapeHtml(kb.status)}</span></div>
              ${statusBanner}
              ${kb.answer ? `<div class="email-body-box" style="margin-top:6px;">${escapeHtml(kb.answer)}</div>` : ""}
              ${citHtml}
            </div>
          `;
        })
        .join("")
    : `<div class="muted small-meta">No Knowledge Brain queries run yet (click Generate Draft to retrieve KB facts &amp; draft reply).</div>`;

  const draftSelectorHtml = drafts.length > 1
    ? `<select id="draft-version-select" style="width:auto;">${drafts
        .map(
          (dr, i) =>
            `<option value="${escapeHtml(dr.draftId)}" ${dr.draftId === activeDraft?.draftId ? "selected" : ""}>Draft v${drafts.length - i} (${escapeHtml(dr.status)})</option>`,
        )
        .join("")}</select>`
    : "";

  const isFallbackDraft =
    activeDraft &&
    (activeDraft.modelName.startsWith("none:fallback") ||
      (!activeDraft.safetyPassed &&
        /^Draft generation error:/i.test(activeDraft.reasoningSummary || "")));

  const draftOriginBadge = activeDraft
    ? isFallbackDraft
      ? `<span class="pill pill-danger">Fallback Holding Template (Not AI Generated)</span>`
      : activeDraft.modelName.startsWith("none:kb")
        ? `<span class="pill pill-warn">KB Escalation Holding Template</span>`
        : activeDraft.status === "EDITED_SENT"
          ? `<span class="pill pill-info">Claude Draft (Human Edited)</span>`
          : activeDraft.status === "SUPERSEDED_BY_CUSTOM"
            ? `<span class="pill pill-neutral">Superseded by Custom Human Reply</span>`
            : `<span class="pill pill-success">Claude AI Draft (${escapeHtml(activeDraft.modelName)})</span>`
    : "";

  const draftHtml = activeDraft
    ? `
      <div class="row-between">
        <div>
          <span class="pill ${statusPillClass(activeDraft.status)}">${escapeHtml(statusDisplayLabel(activeDraft.status))}</span>
          ${draftOriginBadge}
          <span class="pill pill-neutral">${escapeHtml(activeDraft.replyType)}</span>
          <span class="pill ${activeDraft.safetyPassed ? "pill-success" : "pill-danger"}">${activeDraft.safetyPassed ? "Safety Passed" : "Safety Flagged"}</span>
        </div>
        ${draftSelectorHtml}
      </div>
      ${
        activeDraft.requiresHumanReview
          ? `<div class="alert alert-warn"><strong>Human Review Required:</strong> ${escapeHtml(activeDraft.humanReviewReasons.join(" | "))}</div>`
          : `<div class="alert alert-success">Safety policy checks passed.</div>`
      }
      <p class="small-meta"><strong>Reviewer Explanation:</strong> ${escapeHtml(activeDraft.reasoningSummary)}</p>
      <p class="small-meta muted"><strong>Generator Model:</strong> ${escapeHtml(activeDraft.modelName)}</p>
      <label class="small-meta">Suggested Subject</label>
      <input id="draft-subject-input" type="text" value="${escapeHtml(activeDraft.suggestedSubject)}" />
      <label class="small-meta" style="display:block;margin-top:8px;">Reply Body</label>
      <textarea id="draft-body-input">${escapeHtml(activeDraft.replyBody)}</textarea>
      <div class="actions-row">
        <button id="regenerate-btn" class="btn btn-secondary">Regenerate Draft</button>
        <button id="approve-btn" class="btn btn-success" ${activeDraft.status !== "PENDING_REVIEW" ? "disabled" : ""}>Approve &amp; Send Unchanged</button>
        <button id="edit-btn" class="btn btn-primary" ${activeDraft.status !== "PENDING_REVIEW" ? "disabled" : ""}>Save Edit &amp; Send</button>
        <button id="custom-btn" class="btn btn-warn">Write Own Reply &amp; Send</button>
        <button id="autosend-test-btn" class="btn btn-secondary" ${activeDraft.status !== "PENDING_REVIEW" ? "disabled" : ""}>Test Auto-Send Gate</button>
      </div>
    `
    : `
      <p class="muted small-meta">No draft generated yet.</p>
      <div class="actions-row">
        <button id="generate-draft-btn" class="btn btn-primary">Generate Grounded Draft</button>
      </div>
    `;

  const sendsHtml = outboundSends.length
    ? outboundSends
        .map(
          (s) => `
          <div class="citation-item">
            <span class="pill ${s.sendMode === "AUTO_SENT" ? "pill-info" : "pill-success"}">${escapeHtml(s.sendMode)} (Simulated Only)</span>
            <span class="small-meta muted">${escapeHtml(s.sentAt)}</span>
            <div class="small-meta" style="margin-top:4px;"><strong>Subject:</strong> ${escapeHtml(s.subject)}</div>
          </div>`,
        )
        .join("")
    : `<div class="muted small-meta">No simulated sends recorded for this email.</div>`;

  pane.innerHTML = `
    <div class="card">
      <div class="row-between">
        <div>
          <h2 style="margin:0;">${escapeHtml(email.subject)}</h2>
          <div class="small-meta muted">From: ${escapeHtml(email.senderName)} &lt;${escapeHtml(email.senderEmail)}&gt; &bull; ${escapeHtml(email.receivedAt)}</div>
        </div>
        <span class="pill ${statusPillClass(email.processingStatus)}">${escapeHtml(statusDisplayLabel(email.processingStatus))}</span>
      </div>
      ${attachmentsHtml}
      <div class="email-body-box" style="margin-top:10px;">${escapeHtml(email.body)}</div>
      ${threadHtml}
    </div>

    <div class="card">
      <h3>Classification</h3>
      ${classHtml}
    </div>

    <div class="card">
      <h3>Knowledge Brain Facts &amp; Citations</h3>
      ${kbHtml}
    </div>

    <div class="card">
      <h3>Draft Editor &amp; Human Review</h3>
      ${draftHtml}
    </div>

    <div class="card">
      <h3>Simulated Outbound Send Log</h3>
      ${sendsHtml}
    </div>
  `;

  document.getElementById("classify-btn")?.addEventListener("click", async (ev) => {
    await withButtonLoading(ev.currentTarget, "Classifying...", async () => {
      try {
        const res = await api(`/api/emails/${encodeURIComponent(email.emailId)}/classify`, {
          method: "POST",
          body: "{}",
        });
        showToast(
          res.fallbackUsed
            ? `Fallback applied: ${res.errorMessage || "Claude unavailable"}`
            : `Classified as ${res.classification.category} / ${res.classification.subtype}.`,
        );
        await selectEmail(email.emailId);
      } catch (err) {
        showToast(err.message);
      }
    });
  });

  document.getElementById("generate-draft-btn")?.addEventListener("click", async (ev) => {
    await withButtonLoading(ev.currentTarget, "Generating Draft...", async () => {
      try {
        const res = await api(`/api/emails/${encodeURIComponent(email.emailId)}/draft`, {
          method: "POST",
          body: JSON.stringify({ actor: "dashboard_reviewer" }),
        });
        showToast(
          res.fallbackUsed
            ? `Fallback holding template created: ${res.errorMessage || "Claude unavailable"}`
            : "Grounded draft generated.",
        );
        await selectEmail(email.emailId);
      } catch (err) {
        showToast(err.message);
      }
    });
  });

  document.getElementById("regenerate-btn")?.addEventListener("click", async (ev) => {
    await withButtonLoading(ev.currentTarget, "Regenerating...", async () => {
      try {
        const res = await api(`/api/emails/${encodeURIComponent(email.emailId)}/regenerate`, {
          method: "POST",
          body: JSON.stringify({ actor: "dashboard_reviewer" }),
        });
        showToast(
          res.fallbackUsed
            ? `Fallback holding template created: ${res.errorMessage || "Claude unavailable"}`
            : "Regenerated new draft (previous draft preserved).",
        );
        await selectEmail(email.emailId);
      } catch (err) {
        showToast(err.message);
      }
    });
  });

  document.getElementById("draft-version-select")?.addEventListener("change", (ev) => {
    state.selectedDraftId = ev.target.value;
    renderEmailDetail();
  });

  document.getElementById("approve-btn")?.addEventListener("click", async () => {
    try {
      const res = await api(`/api/emails/${encodeURIComponent(email.emailId)}/approve`, {
        method: "POST",
        body: JSON.stringify({
          draftId: activeDraft.draftId,
          actor: "dashboard_reviewer",
        }),
      });
      showToast(`Approved unchanged (Simulated). Subtype streak: ${res.subtypeStreak}`);
      await selectEmail(email.emailId);
    } catch (err) {
      showToast(err.message);
    }
  });

  document.getElementById("edit-btn")?.addEventListener("click", async () => {
    try {
      const editedSubject = document.getElementById("draft-subject-input").value;
      const editedBody = document.getElementById("draft-body-input").value;
      const res = await api(`/api/emails/${encodeURIComponent(email.emailId)}/edit`, {
        method: "POST",
        body: JSON.stringify({
          draftId: activeDraft.draftId,
          editedSubject,
          editedBody,
          actor: "dashboard_reviewer",
        }),
      });
      showToast(`Saved edited reply (Simulated). Streak reset to ${res.subtypeStreak}.`);
      await selectEmail(email.emailId);
    } catch (err) {
      showToast(err.message);
    }
  });

  document.getElementById("custom-btn")?.addEventListener("click", async () => {
    try {
      const subject = document.getElementById("draft-subject-input").value;
      const replyBody = document.getElementById("draft-body-input").value;
      const res = await api(`/api/emails/${encodeURIComponent(email.emailId)}/custom-reply`, {
        method: "POST",
        body: JSON.stringify({
          subject,
          replyBody,
          actor: "dashboard_reviewer",
        }),
      });
      showToast(`Sent custom human reply (Simulated). Streak reset to ${res.subtypeStreak}.`);
      await selectEmail(email.emailId);
    } catch (err) {
      showToast(err.message);
    }
  });

  document.getElementById("autosend-test-btn")?.addEventListener("click", async () => {
    try {
      const res = await api(`/api/emails/${encodeURIComponent(email.emailId)}/auto-send`, {
        method: "POST",
        body: JSON.stringify({ draftId: activeDraft.draftId }),
      });
      if (res.sent) {
        showToast("Simulated automatic send executed!");
      } else {
        showToast(`Auto-send blocked: ${res.blockedReasons[0] || "Policy gate"}`);
      }
      await selectEmail(email.emailId);
    } catch (err) {
      showToast(err.message);
    }
  });
}

async function loadLearningDashboard() {
  const data = await api("/api/learning/metrics");
  document.getElementById("learning-kpis").innerHTML = [
    ["Emails in Inbox", data.totalEmailsInInbox],
    ["Processed", data.totalEmailsProcessed],
    ["Drafts Generated", data.totalDraftsGenerated],
    ["Valid Unchanged Approvals", data.unchangedApprovals],
    ["Unsafe / Fallback Approvals", data.unsafeOrFallbackApprovals ?? 0],
    ["Edited Drafts", data.editedDrafts],
    ["Custom Replies", data.humanWrittenReplies],
    ["Stored Preferences", data.storedPreferencesCount],
    ["Valid AI Unchanged Rate", `${(data.acceptanceRate * 100).toFixed(1)}%`],
  ]
    .map(
      ([label, val]) => `
      <div class="kpi-card">
        <div class="kpi-value">${escapeHtml(val)}</div>
        <div class="kpi-label">${escapeHtml(label)}</div>
      </div>`,
    )
    .join("");

  document.getElementById("learning-streaks-table").innerHTML = data.subtypeStreaks.length
    ? `<table><thead><tr><th>Category / Subtype</th><th>Clean Streak</th></tr></thead><tbody>${data.subtypeStreaks
        .map(
          (s) =>
            `<tr><td>${escapeHtml(s.category)} / ${escapeHtml(s.subtype)}</td><td><strong>${s.consecutiveUnchangedCount}</strong> / 20</td></tr>`,
        )
        .join("")}</tbody></table>`
    : `<div class="muted small-meta">No subtype streaks recorded yet.</div>`;

  document.getElementById("learning-events-table").innerHTML = data.recentEvents.length
    ? `<table><thead><tr><th>Subtype</th><th>Action</th><th>Preferences / Diff</th></tr></thead><tbody>${data.recentEvents
        .map(
          (ev) => `
          <tr>
            <td>${escapeHtml(ev.category)} / ${escapeHtml(ev.subtype)}</td>
            <td><span class="pill pill-neutral">${escapeHtml(ev.actionType)}</span></td>
            <td class="small-meta">${escapeHtml(ev.diffSummary || ev.extractedPreferences.join("; ") || "Approved unchanged")}</td>
          </tr>`,
        )
        .join("")}</tbody></table>`
    : `<div class="muted small-meta">No learning events recorded yet.</div>`;
}

async function loadAutomationDashboard() {
  const data = await api("/api/automation/status");
  state.globalSettings = data.globalSettings;
  renderKillSwitchBanner(data.globalSettings.globalKillSwitch);

  const g = data.globalSettings;
  document.getElementById("global-automation-summary").innerHTML = `
    <div class="row-between">
      <div>
        <div>Global Kill Switch: <strong>${g.globalKillSwitch ? "ACTIVE (Blocking All)" : "Inactive"}</strong></div>
        <div>Global Auto-Send Enabled: <strong>${g.autoSendEnabled ? "Yes" : "No (Disabled)"}</strong></div>
        <div class="small-meta muted">Last updated by ${escapeHtml(g.updatedBy)}: ${escapeHtml(g.reason)}</div>
      </div>
      <div class="actions-row">
        <button id="enable-global-auto-btn" class="btn btn-primary btn-sm" ${g.autoSendEnabled && !g.globalKillSwitch ? "disabled" : ""}>
          Enable Global Auto-Send
        </button>
        <button id="disable-global-auto-btn" class="btn btn-danger btn-sm" ${!g.autoSendEnabled ? "disabled" : ""}>
          Disable Global Auto-Send
        </button>
      </div>
    </div>
  `;

  document.getElementById("enable-global-auto-btn")?.addEventListener("click", async () => {
    const ok = await openConfirmModal(
      "Enable Global Automatic Sending?",
      "This turns off the global kill switch and allows eligible, explicitly activated subtypes to execute simulated automatic sends. Proceed?",
    );
    if (!ok) return;
    try {
      await api("/api/automation/global", {
        method: "POST",
        body: JSON.stringify({
          enabled: true,
          confirmed: true,
          actor: "dashboard_admin",
          reason: "Confirmed via Automation Dashboard",
        }),
      });
      showToast("Global auto-send enabled (simulated mode only).");
      await loadAutomationDashboard();
    } catch (err) {
      showToast(err.message);
    }
  });

  document.getElementById("disable-global-auto-btn")?.addEventListener("click", async () => {
    try {
      await api("/api/automation/global", {
        method: "POST",
        body: JSON.stringify({
          enabled: false,
          confirmed: true,
          actor: "dashboard_admin",
          reason: "Disabled via Automation Dashboard",
        }),
      });
      showToast("Global auto-send disabled.");
      await loadAutomationDashboard();
    } catch (err) {
      showToast(err.message);
    }
  });

  document.getElementById("automation-subtypes-table").innerHTML = data.subtypes.length
    ? `<table><thead><tr><th>Email Subtype</th><th>Streak</th><th>Quality</th><th>Eligible</th><th>Status</th><th>Reason</th><th>Actions</th></tr></thead><tbody>${data.subtypes
        .map(
          (s) => `
          <tr>
            <td><strong>${escapeHtml(s.subtypeKey)}</strong></td>
            <td>${s.consecutiveCleanStreak} / ${s.requiredStreak}</td>
            <td>${(s.qualityAssessment.qualityScore * 100).toFixed(0)}%</td>
            <td><span class="pill ${s.eligible ? "pill-success" : "pill-neutral"}">${s.eligible ? "Eligible" : "Ineligible"}</span></td>
            <td><span class="pill ${s.state.autoSendEnabled ? "pill-info" : "pill-warn"}">${s.state.autoSendEnabled ? "Enabled" : "Disabled"}</span></td>
            <td class="small-meta">${escapeHtml(s.state.lastStatusReason)}</td>
            <td>
              <button class="btn btn-primary btn-sm enable-sub-btn" data-cat="${escapeHtml(s.category)}" data-sub="${escapeHtml(s.subtype)}" ${!s.eligible || s.state.autoSendEnabled ? "disabled" : ""}>Enable</button>
              <button class="btn btn-danger btn-sm revoke-sub-btn" data-cat="${escapeHtml(s.category)}" data-sub="${escapeHtml(s.subtype)}" ${!s.state.autoSendEnabled ? "disabled" : ""}>Revoke</button>
            </td>
          </tr>`,
        )
        .join("")}</tbody></table>`
    : `<div class="muted small-meta">No subtype streaks tracked yet.</div>`;

  for (const btn of document.querySelectorAll(".enable-sub-btn")) {
    btn.addEventListener("click", async () => {
      const cat = btn.getAttribute("data-cat");
      const sub = btn.getAttribute("data-sub");
      const ok = await openConfirmModal(
        `Enable Auto-Send for ${cat}/${sub}?`,
        `Are you sure you want to enable automatic sending for ${cat}/${sub}? Safety checks will still run before every simulated send.`,
      );
      if (!ok) return;
      try {
        await api(`/api/automation/subtypes/${cat}/${sub}/enable`, {
          method: "POST",
          body: JSON.stringify({
            confirmed: true,
            actor: "dashboard_admin",
            reason: "Explicit confirmation in UI",
          }),
        });
        showToast(`Enabled auto-send for ${cat}/${sub}.`);
        await loadAutomationDashboard();
      } catch (err) {
        showToast(err.message);
      }
    });
  }

  for (const btn of document.querySelectorAll(".revoke-sub-btn")) {
    btn.addEventListener("click", async () => {
      const cat = btn.getAttribute("data-cat");
      const sub = btn.getAttribute("data-sub");
      try {
        await api(`/api/automation/subtypes/${cat}/${sub}/revoke`, {
          method: "POST",
          body: JSON.stringify({
            actor: "dashboard_admin",
            reason: "Revoked via Automation Dashboard",
          }),
        });
        showToast(`Revoked auto-send for ${cat}/${sub}.`);
        await loadAutomationDashboard();
      } catch (err) {
        showToast(err.message);
      }
    });
  }

  document.getElementById("audit-logs-table").innerHTML = data.auditLogs.length
    ? `<table><thead><tr><th>Time</th><th>Action</th><th>Actor</th><th>Target</th></tr></thead><tbody>${data.auditLogs
        .slice(0, 20)
        .map(
          (a) => `
          <tr>
            <td class="small-meta muted">${escapeHtml(a.createdAt)}</td>
            <td><span class="pill pill-neutral">${escapeHtml(a.action)}</span></td>
            <td class="small-meta">${escapeHtml(a.actor)}</td>
            <td class="small-meta">${escapeHtml(a.subtypeKey || a.emailId || "global")}</td>
          </tr>`,
        )
        .join("")}</tbody></table>`
    : `<div class="muted small-meta">No audit entries yet.</div>`;
}

// Navigation & Global Controls Wiring
for (const tabBtn of document.querySelectorAll(".tab-btn")) {
  tabBtn.addEventListener("click", async () => {
    const tab = tabBtn.getAttribute("data-tab");
    for (const b of document.querySelectorAll(".tab-btn")) b.classList.remove("active");
    for (const p of document.querySelectorAll(".tab-panel")) p.classList.remove("active");
    tabBtn.classList.add("active");
    document.getElementById(`tab-${tab}`).classList.add("active");

    if (tab === "learning") await loadLearningDashboard();
    if (tab === "automation") await loadAutomationDashboard();
  });
}

document.getElementById("seed-fixtures-btn").addEventListener("click", async (ev) => {
  await withButtonLoading(ev.currentTarget, "Loading...", async () => {
    try {
      const res = await api("/api/emails/seed-fixtures", { method: "POST", body: "{}" });
      if (res.seededCount > 0) {
        showToast(
          `Loaded ${res.seededCount} new sample email(s) (${res.totalFixturesAvailable} total fixtures).`,
        );
      } else {
        showToast(
          `All ${res.totalFixturesAvailable} sample emails are already loaded in the inbox.`,
        );
      }
      await loadEmails();
    } catch (err) {
      showToast(err.message);
    }
  });
});

document.getElementById("toggle-kill-switch-btn").addEventListener("click", async () => {
  const status = await api("/api/automation/status");
  const currentlyActive = status.globalSettings.globalKillSwitch;
  if (currentlyActive) {
    const ok = await openConfirmModal(
      "Deactivate Global Kill Switch?",
      "Deactivating the kill switch allows automatic sending ONLY if global auto-send and specific eligible subtypes are also enabled. Proceed?",
    );
    if (!ok) return;
  }
  await api("/api/automation/kill-switch", {
    method: "POST",
    body: JSON.stringify({
      enabled: !currentlyActive,
      actor: "dashboard_admin",
      reason: currentlyActive ? "Deactivated from topbar" : "Activated emergency kill switch",
    }),
  });
  await refreshHealth();
  if (document.getElementById("tab-automation").classList.contains("active")) {
    await loadAutomationDashboard();
  }
  showToast(currentlyActive ? "Global kill switch deactivated." : "Global kill switch ACTIVATED.");
});

document.getElementById("search-input").addEventListener("input", () => loadEmails());
document.getElementById("category-filter").addEventListener("change", () => loadEmails());
document.getElementById("status-filter").addEventListener("change", () => loadEmails());
document.getElementById("refresh-learning-btn").addEventListener("click", () => loadLearningDashboard());
document.getElementById("refresh-automation-btn").addEventListener("click", () => loadAutomationDashboard());

(async function init() {
  await refreshHealth();
  await loadEmails();
})();
