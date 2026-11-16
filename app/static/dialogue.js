/* Dynamic interview UI. The server owns stopping rules, revisions, and risk locks. */
const dialogueStatuses = {
  active: "问诊进行中",
  ready: "信息可供复核",
  needs_review: "已停止 · 待人工接管",
  red_flag: "危险信号 · 已停止",
  reviewed: "摘要已确认",
};
const riskLabels = {
  present: "有",
  absent: "未见",
  unknown: "不确定",
  unasked: "尚未核实",
};

function dialogueLocked() {
  if (
    state.view?.dialogue?.status === "needs_review" &&
    state.view?.patient.dialogue_guard?.status !== "red_flag"
  )
    return false;
  return ["active", "ready", "needs_review", "red_flag"].includes(
    state.view?.patient.dialogue_guard?.status,
  );
}

function dialogueBlocked() {
  return ["active", "ready", "needs_review"].includes(
    state.view?.patient.dialogue_guard?.status,
  );
}

function applicableRisks() {
  const session = state.view?.dialogue;
  const keys = session?.required_risks || Object.keys(session?.safety || {});
  return state.data.dialogue_policy.red_flags.filter((flag) =>
    keys.includes(flag.id),
  );
}

function riskFields(prefix, values = {}) {
  return applicableRisks()
    .map(
      (flag) =>
        `<label class="risk-screen-row" for="${prefix}-${flag.id}"><span>${h(flag.label)}</span><select id="${prefix}-${flag.id}" data-risk="${flag.id}" required><option value="">请选择</option>${["present", "absent", "unknown"].map((value) => `<option value="${value}" ${values[flag.id] === value ? "selected" : ""}>${riskLabels[value]}</option>`).join("")}</select></label>`,
    )
    .join("");
}

function riskEvidenceLabel(hit) {
  if (hit.id === "clinical_assessment") return "需要医生现场评估的症状";
  if (hit.id === "clinician_priority") return "医生已选择急救协调";
  return state.data.dialogue_policy.red_flags.find((flag) => flag.id === hit.id)?.label || "待核实的风险线索";
}

function renderDialogue() {
  const policy = state.data.dialogue_policy;
  if (!policy) return "";
  const session = state.view?.dialogue;
  const stale =
    session &&
    (session.legacy_policy ||
      session.base_revision !== state.view.patient.revision);
  const rules = `<details class="dialogue-rules"><summary>停止规则与 危险信号</summary>${policy.stop_rules.map((rule) => `<p><strong>${h(rule.label)}</strong>：${h(rule.action)}</p>`).join("")}<p class="hint">${h(policy.note)}</p><div class="source-links">${policy.red_flags.map((flag) => `<a href="${h(flag.source)}" target="_blank" rel="noreferrer">${h(flag.label)} ↗</a>`).join("")}</div></details>`;
  if (!session)
    return `<section class="panel dialogue-panel"><div class="panel-head"><h2>动态问诊</h2><span class="chip blue">多科室接诊</span></div><div class="panel-body"><p>${h(policy.scope_notice)}</p><p>先核实主诉与危险信号，再根据原话和检索线索补问；可随时纠正主诉，由医生复核摘要。</p><div class="dialogue-actions"><button class="button primary" data-action="dialogue-start" ${busy() ? "disabled" : ""}>开始动态问诊</button></div>${rules}</div></section>`;
  const fields = Object.entries(session.fields || policy.fields);
  const routing = session.routing;
  const routeNames = (routing?.specialties || []).map(
    (id) =>
      (state.data.specialty_packs || []).find((p) => p.id === id)?.name || id,
  );
  const scopeBlocked = session.stop_reason === "scope_mismatch";
  const count = fields.filter(
    ([key]) => session.facts[key]?.status === "known",
  ).length;
  const active = session.status === "active" && !stale;
  const stopped = ["ready", "needs_review", "red_flag", "reviewed"].includes(
    session.status,
  );
  const reason =
    policy.stop_rules.find((rule) => rule.id === session.stop_reason)?.label ||
    session.stop_reason;
  const screen = applicableRisks().some(
    (flag) => session.safety[flag.id] === "unasked",
  );
  return `<section class="panel dialogue-panel ${session.status === "red_flag" ? "critical-dialogue" : ""}">
    <div class="panel-head"><h2>动态问诊</h2><span class="chip ${session.status === "red_flag" ? "danger-chip" : "blue"}">${dialogueStatuses[session.status]}</span></div>
    <div class="dialogue-meta"><span>${session.mode === "live" ? "DeepSeek · 非思考" : "本地规则回放"}</span><span>${scopeBlocked ? "主诉范围待核实" : `回答 ${session.rounds}/${policy.max_rounds} 轮 · 已知 ${count}/${fields.length} 类信息`}</span></div>
    <div class="dialogue-routing"><strong>当前问诊方向</strong> ${routeNames.length ? routeNames.map((name) => `<span class="chip blue">${h(name)}</span>`).join(" ") : '<span class="chip">通用主诉澄清</span>'}<p class="hint">${h(policy.scope_notice)}</p>${session.routing_history?.length ? `<small>已根据新信息调整 ${session.routing_history.length} 次；原始回答和被替换的信息均保留。</small>` : ""}</div>
    ${stale ? '<div class="stale">病历或问诊规则已有新版本。原始记录保留，请基于当前资料重新开启问诊。</div>' : ""}
    <div class="dialogue-log" role="log" aria-live="polite">${session.messages.map((message) => `<article class="chat-message ${message.role}"><span class="chat-role">${message.role === "user" ? "患者 / 医生录入" : "问诊助手"}</span><p>${h(message.text)}</p></article>`).join("")}${session.pending_turn ? '<div class="chat-pending" role="status">正在理解本轮回答并选择下一问题… 危险信号可立即停止。</div>' : ""}</div>
    <div class="panel-body dialogue-controls">
    ${
      active
        ? `${screen ? `<div class="risk-screen"><h3>请逐项核实危险信号</h3>${riskFields("screen", { ...session.safety, ...(state.safetyDraft || {}) })}</div>` : '<p class="hint">风险状态会持续复查；可直接说明“我说的是……”来纠正主诉。</p>'}
      <label class="label" for="dialogueText">${screen ? "补充说明（可选）" : "本轮回答"}</label><textarea id="dialogueText" maxlength="1500" placeholder="填写患者原话，可回答不清楚；不要为了结束问诊猜测答案。" ${session.pending_turn ? "disabled" : ""}>${h(state.chatDraft || "")}</textarea>
      <div class="dialogue-actions"><button class="button primary" data-action="dialogue-send" ${session.pending_turn ? "disabled" : ""}>${session.pending_turn ? "等待本轮回复…" : screen ? "提交风险排查" : "回答并继续"}</button><button class="button secondary" data-action="dialogue-stop">结束问诊 / 医生接管</button></div>`
        : ""
    }
    ${!stale && session.status !== "red_flag" ? `<div class="redflag-override"><label class="label" for="instantRedFlag">新发现危险信号</label><div class="dialogue-actions"><select id="instantRedFlag"><option value="">选择需要立即处理的信号</option>${policy.red_flags.map((flag) => `<option value="${flag.id}">${h(flag.label)}</option>`).join("")}</select><button class="button danger-button" data-action="dialogue-redflag">立即停止</button></div></div>` : ""}
    ${stopped ? `<div class="dialogue-stop ${session.status === "red_flag" ? "critical" : ""}"><strong>${session.status === "reviewed" ? "问诊摘要已写入病历" : "停止原因：" + h(reason)}</strong>${session.status === "red_flag" ? '<p>停止常规问诊，立即由现场医护评估并联系当地急救服务。无需等待模型或继续填写普通转诊资料。</p><button class="button danger-button" data-action="run">生成急救协调记录</button>' : ""}</div>` : ""}
    ${session.red_flags.length ? `<div class="risk-evidence"><strong>触发依据</strong>${session.red_flags.map((hit) => `<p>${h(riskEvidenceLabel(hit))}<br><small>记录：${h(hit.quote)}</small></p>`).join("")}</div>` : ""}
    ${scopeBlocked ? '<p class="hint">主诉需由医生重新核实。原话已保留；如录入有误，可修改患者信息后重新开始问诊。</p>' : `<details class="dialogue-facts" ${stopped ? "open" : ""}><summary>已收集信息与未知项（${count}/${fields.length}）</summary><dl>${fields.map(([key, field]) => `<div><dt>${h(field.label)}</dt><dd>${h(session.facts[key]?.status === "known" ? session.facts[key].quote : "未知 / 未确认")}</dd></div>`).join("")}</dl></details>`}
    ${session.summary ? `<details class="dialogue-summary"><summary>查看待复核摘要</summary><pre>${h(session.summary)}</pre></details>` : ""}
    ${session.retrieval_preview?.candidates?.length && session.status !== "red_flag" ? `<details class="dialogue-facts"><summary>本轮检索线索（非诊断）</summary><p>${session.retrieval_preview.candidates.map((c) => h(c.name)).join("、")}</p><p class="hint">仅帮助规划下一问题；最终候选须在医生复核后重新研判。</p></details>` : ""}
    <div class="dialogue-actions">${!scopeBlocked && !stale && ["ready", "needs_review"].includes(session.status) ? `<button class="button primary" data-action="dialogue-review">${session.status === "ready" ? "医生复核摘要并写入病历" : "记录人工接管与复核"}</button>` : ""}${session.status !== "red_flag" && (stale || ["reviewed", "needs_review"].includes(session.status)) ? '<button class="button secondary" data-action="dialogue-start">基于当前病历重新问诊</button>' : ""}</div>${rules}
    </div></section>`;
}

async function refreshDialogue(encounterId) {
  const view = await api("/encounters/" + encounterId);
  if (state.view?.patient.id !== encounterId) return;
  state.view = view;
  state.draft = { ...view.patient };
  await refreshData();
  render();
  const log = $(".dialogue-log");
  if (log) log.scrollTop = log.scrollHeight;
  if (view.dialogue?.pending_turn) pollDialogue();
}

function pollDialogue() {
  clearTimeout(state.dialoguePoll);
  const encounter = state.view?.patient.id;
  const session = state.view?.dialogue?.id;
  if (!session || !state.view.dialogue.pending_turn) return;
  state.dialoguePoll = setTimeout(async () => {
    if (state.view?.dialogue?.id !== session) return;
    try {
      await refreshDialogue(encounter);
    } catch (error) {
      toast(error.message, true);
    }
  }, 1400);
}

function openDialogueReview() {
  const session = state.view.dialogue;
  const manual = session.status === "needs_review";
  const corrected = Boolean(session.retired_facts?.length);
  const needs = [
    ...new Set([
      ...(state.view.patient.needs || []),
      ...(session.suggested_needs || []),
    ]),
  ];
  const needChoices = needs
    .map(
      (id) =>
        `<label class="check"><input type="checkbox" name="reviewNeed" value="${h(id)}" ${!corrected && state.view.patient.needs.includes(id) ? "checked" : ""}>${h(state.data.resources.find((r) => r.id === id)?.name || id)}</label>`,
    )
    .join("");
  $("#dialogTitle").textContent = manual ? "医生接管并复核" : "复核问诊摘要";
  const needsHint = corrected
    ? "主诉已经纠正，原检查需求需重新确认；所有选项均未默认勾选。"
    : "根据当前问诊方向列出可选项；新增建议不会自动勾选，是否需要由医生决定。";
  $("#dialogFields").innerHTML =
    `<p class="dialog-note">确认后把摘要写入当前病历，并保留完整原始对话。未知信息仍会标记为未知。</p><pre class="review-summary">${h(session.summary)}</pre>${manual ? `<div class="risk-screen"><h3>医生重新核实危险信号</h3>${riskFields("review")}</div>` : ""}<h3>确认检查与服务需求</h3><p class="hint">${needsHint}</p><div class="needs">${needChoices}</div><label class="label" for="dialogueReviewNote">医生复核记录${manual ? "（必填）" : ""}</label><textarea id="dialogueReviewNote" maxlength="1000" ${manual ? 'required minlength="5"' : ""}></textarea><label class="review-confirm"><input id="dialogueReviewConfirm" type="checkbox" required>我已复核原始回答、未知项、风险状态及服务需求</label>`;
  dialogAction = async () => {
    const risk_review = {};
    if (manual)
      applicableRisks().forEach((flag) => {
        risk_review[flag.id] = $("#review-" + flag.id).value;
      });
    await api(`/dialogues/${session.id}/review`, {
      expected_version: session.version,
      expected_revision: state.view.patient.revision,
      confirmed: $("#dialogueReviewConfirm").checked,
      note: $("#dialogueReviewNote").value,
      risk_review,
      confirmed_needs: [
        ...document.querySelectorAll('input[name="reviewNeed"]:checked'),
      ].map((input) => input.value),
    });
    await refreshDialogue(state.view.patient.id);
  };
  $("#actionDialog").showModal();
}

async function handleDialogue(action) {
  if (action === "dialogue-start") {
    if (busy()) throw new Error("请等待当前研判结束。");
    const patient = await savePatient();
    await api(`/encounters/${patient.id}/dialogue`, {
      expected_revision: patient.revision,
      mode: state.mode,
    });
    state.chatDraft = "";
    state.safetyDraft = {};
    await refreshDialogue(patient.id);
    return;
  }
  const session = state.view.dialogue;
  const encounter = state.view.patient.id;
  if (action === "dialogue-review") {
    openDialogueReview();
    return;
  }
  if (action === "dialogue-send") {
    const safety = {};
    document
      .querySelectorAll('.risk-screen select[id^="screen-"]')
      .forEach((input) => {
        if (input.value) safety[input.dataset.risk] = input.value;
      });
    const text =
      $("#dialogueText").value.trim() ||
      (Object.keys(safety).length ? "已按选项回答危险信号排查。" : "");
    if (!text) throw new Error("请填写回答，或完成危险信号排查。");
    await api(`/dialogues/${session.id}/messages`, {
      expected_version: session.version,
      text,
      safety,
    });
    state.chatDraft = "";
    state.safetyDraft = {};
  } else {
    const critical = action === "dialogue-redflag";
    const flag = critical ? $("#instantRedFlag").value : null;
    if (critical && !flag) throw new Error("请选择发现的危险信号。");
    await api(`/dialogues/${session.id}/stop`, {
      expected_version: session.version,
      reason: critical ? "red_flag" : "user_stop",
      flag_id: flag,
      note: critical
        ? "医生报告：" +
          state.data.dialogue_policy.red_flags.find((item) => item.id === flag)
            .label
        : "用户结束问诊，转医生接管。",
    });
  }
  await refreshDialogue(encounter);
}

document.addEventListener("input", (event) => {
  if (event.target.id === "dialogueText") state.chatDraft = event.target.value;
});
document.addEventListener("change", (event) => {
  if (event.target.id.startsWith("screen-")) {
    state.safetyDraft ||= {};
    state.safetyDraft[event.target.dataset.risk] = event.target.value;
  }
});
