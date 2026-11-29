/* 用户主动选择的回答与会话草稿；不代替服务端事实提取或风险判断。 */
function inputKey(kind, session = state.view?.dialogue) {
  if (!session) return null;
  const question = [...session.messages].reverse().find(m => m.role === "assistant");
  const turn = kind === "review" ? session.version : question?.id;
  return `ruraldocInput:${state.view.patient.id}:${session.id}:${session.base_revision}:${kind}:${turn}`;
}

function readInputDraft(key) {
  try {
    const saved = JSON.parse(sessionStorage.getItem(key) || "null");
    if (saved?.value && typeof saved.value === "object" && !Array.isArray(saved.value)) {
      // 原话和备注继续保留；较早的风险点选需重新核实。
      return Date.now() - saved.at < 30 * 60 * 1000 ? saved.value : {...saved.value, safety: {}};
    }
  } catch { /* 草稿损坏时继续显示服务端记录。 */ }
  return null;
}

function writeInputDraft(key, value) {
  if (!key) return;
  try { sessionStorage.setItem(key, JSON.stringify({at: Date.now(), value})); }
  catch { /* 会话存储不可用时仍允许当前页继续填写。 */ }
  if (typeof queueCareDraft === "function") queueCareDraft(key, {at: Date.now(), value});
}

function replyDraft() {
  const key = inputKey("reply");
  if (state.replyKey !== key) {
    state.replyKey = key;
    state.reply = readInputDraft(key) || {text: "", choices: {}, safety: {}};
  }
  return state.reply;
}

function composeReply(draft = replyDraft()) {
  return [...Object.values(draft.choices || {}), draft.text?.trim()].filter(Boolean).join("；");
}

function answerGroups(session) {
  const question = [...session.messages].reverse().find(m => m.role === "assistant")?.text || "";
  const groups = [];
  const add = (id, label, items) => groups.push({id, label, items});
  // 只针对当前问题明确询问的维度提供选项，避免用一个“没有”回答复合问题。
  if (session.current_field === "course") {
    if (/什么时候开始|何时开始|多久|起病|几天/.test(question)) add("onset", "开始时间", ["今天开始", "大约3天前开始", "大约1周前开始", "大约1个月前开始"]);
    if (/持续还是|间歇|一直|反复/.test(question)) add("pattern", "出现方式", ["一直持续", "间歇出现"]);
    if (/变化|加重|减轻|进展/.test(question)) add("change", "最近变化", ["最近有所减轻", "最近没有明显变化", "最近有所加重"]);
  }
  if (session.current_field === "features_respiratory" && /干咳|有痰/.test(question)) add("cough", "咳嗽情况", ["干咳，没有痰", "咳嗽有痰"]);
  if (session.current_field === "features_digestive" && /吃饭前|吃饭后|饭前|饭后/.test(question)) add("meal", "出现时间", ["吃饭前出现", "吃饭后出现", "其他时候出现"]);
  if (session.current_field === "contacts" && /正在做什么/.test(question)) add("activity", "当时在做什么", ["当时在休息", "当时在走路", "当时在吃饭", "当时正在睡觉"]);
  if (session.current_field === "medications" && /用了哪些药|用过哪些药|新增|外用过/.test(question)) add("medicine", "近期用药", ["近期没有用药", "近期用过药，药名记不清"]);
  if (session.current_field === "medications" && /药物过敏|过敏史/.test(question)) add("allergy", "药物过敏史", ["没有已知药物过敏", "药物过敏史不清楚"]);
  if (session.current_field === "history" && /类似/.test(question)) add("similar", "类似经历", ["以前有过类似不适", "以前没有类似不适"]);
  return groups;
}

function previousAnswer(session) {
  const start = session.active_from ? session.messages.findIndex(m => m.id === session.active_from) : 0;
  if (start < 0 || session.deferred_fields?.[session.current_field]) return null;
  const messages = session.messages.slice(start).filter(m => m.role === "user" && !m.event);
  const sameField = [...messages].reverse().find(m => m.answers_field === session.current_field && m.text.length <= 1500);
  if (sameField) return {text: sameField.text, label: "这项之前回答过"};
  const patterns = {
    course: /[0-9一二两三四五六七八九十半]+(?:个)?(?:小时|天|周|月|年)|今天|昨天|前天|开始|加重|减轻/,
    medications: /用药|药膏|过敏|服用|口服|外用/,
    history: /既往|慢性病|以前|曾经/,
    contacts: /接触|洗护|宠物|同住/,
    skin: /皮疹|皮损|红斑|脱屑|丘疹/,
  };
  const initial = messages.find(m => m.initial || m.id === session.active_from);
  if (!initial) return null;
  if (session.current_field === "complaint" && initial.text.length <= 350) return {text: initial.text, label: "接诊时已记录"};
  const pattern = patterns[session.current_field];
  if (!pattern) return null;
  const quote = [...messages].reverse()
    .filter(message => message.answers_field !== "safety" && !message.text.startsWith("动态问诊摘要（"))
    .flatMap(message => message.text.split(/[。！？\n]/))
    .find(text => text.length <= 350 && pattern.test(text));
  return quote ? {text: quote, label: "之前已记录的相关原话"} : null;
}

function renderReplyInput(session, screen) {
  const draft = replyDraft();
  const groups = !screen && !session.pending_turn ? answerGroups(session) : [];
  const previous = !screen && !session.pending_turn ? previousAnswer(session) : null;
  return `${previous ? `<details class="previous-answer" ${draft.choices.reuse ? "open" : ""}><summary>${h(previous.label)} · 可直接带入</summary><p>${h(previous.text)}</p><button class="answer-chip" type="button" data-reuse-answer aria-pressed="${Boolean(draft.choices.reuse)}">${draft.choices.reuse ? "已带入 · 点击取消" : "这段回答仍适用"}</button></details>` : ""}${groups.length ? `<div class="answer-groups">${groups.map(group => `<div class="answer-group" role="group" aria-label="${h(group.label)}"><span>${h(group.label)}</span><div>${group.items.map((text, index) => `<button type="button" class="answer-chip" data-answer-group="${group.id}" data-answer-index="${index}" aria-pressed="${draft.choices[group.id] === text}">${h(text)}</button>`).join("")}</div></div>`).join("")}</div>` : ""}${!screen && !session.pending_turn ? `<button type="button" class="answer-chip unknown-answer" data-answer-unknown aria-pressed="${draft.choices.unknown === "不清楚"}">不清楚 / 想不起来</button>` : ""}<label class="label" for="dialogueText">${screen ? "补充说明（可选）" : groups.length || previous ? "其他情况或补充说明（可选）" : "记录患者的回答"}</label><textarea id="dialogueText" maxlength="1500" placeholder="可以直接点选，也可以输入或粘贴患者原话。" ${session.pending_turn ? "disabled" : ""}>${h(draft.text || "")}</textarea>${Object.keys(draft.choices).length ? `<p class="selected-answer"><strong>本次回答：</strong>${h(composeReply(draft))}</p>` : ""}`;
}

function chooseReply(button) {
  const session = state.view?.dialogue;
  if (!session || session.status !== "active" || session.pending_turn) return;
  const draft = replyDraft();
  if (button.hasAttribute("data-answer-unknown")) {
    draft.choices = draft.choices.unknown ? {} : {unknown: "不清楚"};
  } else if (button.hasAttribute("data-reuse-answer")) {
    const previous = previousAnswer(session);
    if (!previous) return;
    draft.choices = draft.choices.reuse ? {} : {reuse: previous.text};
  } else {
    const group = answerGroups(session).find(item => item.id === button.dataset.answerGroup);
    const value = group?.items[Number(button.dataset.answerIndex)];
    if (!value) return;
    delete draft.choices.unknown;
    delete draft.choices.reuse;
    if (draft.choices[group.id] === value) delete draft.choices[group.id];
    else draft.choices[group.id] = value;
  }
  writeInputDraft(state.replyKey, draft);
  // 只重画输入区，保留当前问题、滚动位置和风险排查值。
  $("#replyInput").innerHTML = renderReplyInput(session, false);
  const selector = button.hasAttribute("data-answer-unknown") ? "[data-answer-unknown]" : button.hasAttribute("data-reuse-answer") ? "[data-reuse-answer]" : `[data-answer-group="${button.dataset.answerGroup}"][data-answer-index="${button.dataset.answerIndex}"]`;
  $(selector)?.focus?.({preventScroll: true});
}

function saveReviewDraft() {
  const form = $("#reviewForm");
  if (!form) return;
  const safety = {};
  form.querySelectorAll('input[data-risk]:checked').forEach(input => { safety[input.dataset.risk] = input.value; });
  writeInputDraft(inputKey("review"), {
    note: $("#dialogueReviewNote").value,
    needs: [...form.querySelectorAll('input[name="reviewNeed"]:checked')].map(input => input.value), safety,
  });
}

document.addEventListener("click", event => {
  const button = event.target.closest('[data-answer-group],[data-answer-unknown],[data-reuse-answer]');
  if (button) chooseReply(button);
});
document.addEventListener("input", event => {
  if (event.target.id === "dialogueText") {
    const draft = replyDraft();
    draft.text = event.target.value;
    writeInputDraft(state.replyKey, draft);
    const preview = $(".selected-answer");
    if (preview) preview.innerHTML = `<strong>本次回答：</strong>${h(composeReply(draft))}`;
  }
  if (event.target.closest("#reviewForm")) saveReviewDraft();
});
document.addEventListener("change", event => {
  if (event.target.matches('input[data-risk][name^="screen-"]')) {
    const draft = replyDraft();
    draft.safety[event.target.dataset.risk] = event.target.value;
    writeInputDraft(state.replyKey, draft);
  }
  if (event.target.closest("#reviewForm")) saveReviewDraft();
});
