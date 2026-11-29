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
  return applicableRisks().map(flag => `<fieldset class="risk-choice-row"><legend>${h(flag.label)}</legend><div class="risk-options">${["present", "absent", "unknown"].map(value => `<label class="risk-option"><input type="radio" name="${prefix}-${flag.id}" data-risk="${flag.id}" value="${value}" ${values[flag.id] === value ? "checked" : ""} required><span>${riskLabels[value]}</span></label>`).join("")}</div></fieldset>`).join("");
}

function riskEvidenceLabel(hit) {
  if (hit.id === "clinical_assessment") return "需要医生现场评估的症状";
  if (hit.id === "clinician_priority") return "医生已选择急救协调";
  return state.data.dialogue_policy.red_flags.find((flag) => flag.id === hit.id)?.label || "待核实的风险线索";
}


function renderConversation() {
  const messages = state.view?.dialogue?.messages || [];
  return messages.length ? `<div class="conversation-history">${messages.map(message => `<article class="chat-message ${message.role}"><span class="chat-role">${message.role === "user" ? "患者 / 医生录入" : "问诊助手"}</span><p>${h(message.text)}</p></article>`).join("")}</div>` : '<p class="hint">尚无问答记录。</p>';
}

function renderInterviewInfo() {
  const policy = state.data.dialogue_policy;
  const session = state.view?.dialogue;
  const fields = Object.entries(session?.fields || policy.fields);
  return `${session ? `<h3>已收集信息与未知项</h3><dl class="fact-list">${fields.map(([key, field]) => `<div><dt>${h(field.label)}</dt><dd>${h(session.facts[key]?.status === "known" ? session.facts[key].quote : "未知 / 未确认")}</dd></div>`).join("")}</dl><p class="hint">${session.mode === "live" ? "DeepSeek 真实调用" : "本地回放"} · 已回答 ${session.rounds} 轮</p>` : ""}<h3>问诊停止规则</h3>${policy.stop_rules.map(rule => `<p><strong>${h(rule.label)}</strong>：${h(rule.action)}</p>`).join("")}<p class="hint">${h(policy.note)}</p><details><summary>危险信号依据</summary>${policy.red_flags.map(flag => `<p><a href="${h(flag.source)}" target="_blank" rel="noreferrer">${h(flag.label)} ↗</a></p>`).join("")}</details>`;
}

function renderDialogue() {
  const session = state.view?.dialogue;
  if (!session) return '<section class="task-card"><h2>接诊记录已保存</h2><p>先核实危险信号，再逐项补充患者情况。</p><div class="task-actions"><button class="button primary" data-action="dialogue-start">开始问诊</button></div></section>';
  const stale = session.legacy_policy || session.base_revision !== state.view.patient.revision;
  const critical = session.status === "red_flag";
  const active = session.status === "active" && !stale;
  const screen = applicableRisks().some(flag => session.safety[flag.id] === "unasked");
  const question = [...session.messages].reverse().find(message => message.role === "assistant")?.text;
  const reason = state.data.dialogue_policy.stop_rules.find(rule => rule.id === session.stop_reason)?.label || "本轮信息收集已结束";
  let body;
  if (critical) body = `<div class="notice critical"><h2>请立即由现场医护接管</h2><p>停止常规问诊，评估患者情况并联系当地急救服务，无需等待模型。</p>${session.red_flags.map(hit => `<p><strong>${h(riskEvidenceLabel(hit))}</strong><br>${h(hit.quote)}</p>`).join("")}</div><div class="task-actions"><button class="button danger-button" data-action="run" ${busy() ? "disabled" : ""}>生成急救协调记录</button></div>`;
  else if (stale) body = '<h2>请基于当前病历重新问诊</h2><p>病历或问诊规则已更新，原始问答记录仍然保留。</p><div class="task-actions"><button class="button primary" data-action="dialogue-start">重新开始问诊</button></div>';
  else if (active) body = `${screen ? `<h2>先核实以下危险信号</h2><p class="hint">请医生逐项核实；无法确认时选择“不确定”。</p><div class="risk-screen">${riskFields("screen", {...session.safety, ...replyDraft().safety})}</div>` : `<p class="question-counter">当前问题 · 已回答 ${session.rounds} 轮</p><h2 class="current-question">${h(session.pending_turn ? "正在整理本轮回答…" : question || "请补充患者目前的情况。")}</h2>`}<div id="replyInput">${renderReplyInput(session, screen)}</div>${session.pending_turn ? '<p class="pending-message" role="status">正在整理本轮回答…</p>' : ""}<div class="task-actions"><button class="text-button" data-action="dialogue-stop">结束问诊，交给医生</button><button class="button primary" data-action="dialogue-send" ${session.pending_turn ? "disabled" : ""}>${session.pending_turn ? "等待回复…" : screen ? "确认并继续" : "提交回答"}</button></div>`;
  else if (session.stop_reason === "scope_mismatch") body = '<h2>请医生重新核实主诉</h2><p>原话已保留。请核实录入内容，再基于当前资料开启问诊。</p><div class="task-actions"><button class="button primary" data-route="intake">返回接诊记录</button></div>';
  else body = `<span class="status-label">${dialogueStatuses[session.status]}</span><h2>${session.status === "reviewed" ? "问诊记录已确认" : "接下来由医生复核"}</h2><p>${h(session.status === "reviewed" ? "可以继续生成处置建议，也可以查阅完整问答。" : reason)}</p>${session.status === "needs_review" ? '<p class="notice">已停止自动追问。医生需重新核实风险和未知项，填写接管记录。</p>' : ""}<div class="task-actions"><button class="button primary" data-route="review">前往医生复核 →</button></div>`;
  return `<section class="task-card interview-card">${body}</section><div class="interview-tools"><div><button class="text-button" data-detail="conversation">完整问答</button><button class="text-button" data-detail="interviewInfo">已知信息与规则</button></div>${!critical && !stale ? '<button class="text-button risk-critical" data-action="report-risk">报告危险信号</button>' : ""}</div>`;
}

function openRiskReport() {
  $("#dialogTitle").textContent = "报告新发现的危险信号";
  $("#dialogFields").innerHTML = `<p class="dialog-note">提交后立即停止常规问诊，转由现场医护评估。</p><label class="label" for="instantRedFlag">已发现的信号</label><select id="instantRedFlag" required><option value="">请选择</option>${state.data.dialogue_policy.red_flags.map(flag => `<option value="${h(flag.id)}">${h(flag.label)}</option>`).join("")}</select>`;
  $("#confirmDialog").textContent = "报告并停止问诊";
  dialogAction = async () => { await handleDialogue("dialogue-redflag"); navigate("interview"); };
  $("#actionDialog").showModal();
}

async function refreshDialogue(encounterId) {
  const view = await api("/encounters/" + encounterId);
  if (state.view?.patient.id !== encounterId) return;
  state.view = view;
  state.draft = { ...view.patient };
  rememberDraft();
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

function dialogueReviewFields() {
  const session = state.view.dialogue;
  const manual = session.status === "needs_review";
  const corrected = Boolean(session.retired_facts?.length);
  const draft = readInputDraft(inputKey("review"));
  const needs = [
    ...new Set([
      ...(state.view.patient.needs || []),
      ...(session.suggested_needs || []),
    ]),
  ];
  const needChoices = needs
    .map(
      (id) =>
        `<label class="check"><input type="checkbox" name="reviewNeed" value="${h(id)}" ${(draft ? draft.needs.includes(id) : !corrected && state.view.patient.needs.includes(id)) ? "checked" : ""}>${h(state.data.resources.find((r) => r.id === id)?.name || id)}</label>`,
    )
    .join("");
  const needsHint = corrected
    ? "主诉已经纠正，原检查需求需重新确认；所有选项均未默认勾选。"
    : "根据当前问诊方向列出可选项；新增建议不会自动勾选，是否需要由医生决定。";
  return `<p class="dialog-note">确认后把摘要写入当前病历，并保留完整原始对话。未知信息仍会标记为未知。</p><pre class="review-summary">${h(session.summary)}</pre>${manual ? `<div class="risk-screen"><h3>医生重新核实危险信号</h3>${riskFields("review", draft?.safety || {})}</div>` : ""}<h3>确认检查与服务需求</h3><p class="hint">${needsHint}</p><div class="needs">${needChoices}</div><label class="label" for="dialogueReviewNote">医生复核记录${manual ? "（必填）" : ""}</label><textarea id="dialogueReviewNote" maxlength="1000" ${manual ? 'required minlength="5"' : ""}>${h(draft?.note || "")}</textarea><label class="review-confirm"><input id="dialogueReviewConfirm" type="checkbox" required>我已复核原始回答、未知项、风险状态及服务需求</label>`;

}

async function submitDialogueReview() {
  const encounter=state.view.patient.id;
  const session = state.view.dialogue;
  const reviewKey = inputKey("review");
  const risk_review = {};
  if (session.status === "needs_review") applicableRisks().forEach(flag => {
    risk_review[flag.id] = document.querySelector(`input[name="review-${flag.id}"]:checked`)?.value;
  });
  await api(`/dialogues/${session.id}/review`, {
    expected_version: session.version,
    expected_revision: state.view.patient.revision,
    confirmed: $("#dialogueReviewConfirm").checked,
    note: $("#dialogueReviewNote").value,
    risk_review,
    confirmed_needs: [...document.querySelectorAll('#reviewForm input[name="reviewNeed"]:checked')].map(input => input.value),
  });
  sessionStorage.removeItem(reviewKey);
  await refreshDialogue(encounter);
  return encounter;
}

async function handleDialogue(action) {
  if (action === "dialogue-start") {
    if (busy()) throw new Error("请等待当前研判结束。");
    const generation=state.loadGeneration || 0;
    const patient = await savePatient();
    if(state.view?.patient.id!==patient.id || generation!==(state.loadGeneration || 0)) return;
    await api(`/encounters/${patient.id}/dialogue`, {
      expected_revision: patient.revision,
      mode: state.mode,
    });
    if(state.view?.patient.id!==patient.id || generation!==(state.loadGeneration || 0)) return;
    state.chatDraft = "";
    state.safetyDraft = {};
    await refreshDialogue(patient.id);
    if(state.view?.patient.id===patient.id && generation===(state.loadGeneration || 0)) navigate("interview");
    return;
  }
  const session = state.view.dialogue;
  const encounter = state.view.patient.id;
  if (action === "dialogue-review") {
    navigate("review");
    return;
  }
  if (action === "dialogue-send") {
    const draft = replyDraft();
    const draftKey = state.replyKey;
    const safety = {...draft.safety};
    document.querySelectorAll('input[data-risk][name^="screen-"]:checked').forEach(input => { safety[input.dataset.risk] = input.value; });
    const screen = applicableRisks().some(flag => session.safety[flag.id] === "unasked");
    if (screen && !Object.values(safety).some(value => ["present", "unknown"].includes(value)) && applicableRisks().some(flag => !safety[flag.id] && session.safety[flag.id] === "unasked")) throw new Error("请逐项核实危险信号；无法确认时选择“不确定”。");
    const text = composeReply(draft) || (Object.keys(safety).length ? "已按选项回答危险信号排查。" : "");
    if (!text) throw new Error("请选择符合实际情况的回答，或填写患者原话。");
    if (text.length > 1500) throw new Error("本次回答超过 1500 字，请精简补充说明。");
    await api(`/dialogues/${session.id}/messages`, {
      expected_version: session.version,
      text,
      safety,
    });
    sessionStorage.removeItem(draftKey);
    if (state.replyKey === draftKey) { state.replyKey = null; state.reply = null; }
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
