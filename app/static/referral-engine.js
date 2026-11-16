/* Browser-local counterpart of ruraldoc.referral; validated against Python. */
(function (root, factory) {
  "use strict";
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.RuralDocReferral = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";
  const rad = n => n * Math.PI / 180;
  function distanceKm(a, b) {
    const lat1 = rad(a.lat), lat2 = rad(b.lat);
    const h = Math.sin((lat2-lat1)/2)**2 + Math.cos(lat1)*Math.cos(lat2)*Math.sin(rad(b.lng-a.lng)/2)**2;
    return 6371*2*Math.asin(Math.min(1,Math.sqrt(h)));
  }
  function roundEven(n) { const f=Math.floor(n); return n-f===0.5 ? f+(f%2) : Math.round(n); }
  function compare(a,b) {
    for(let i=0;i<a.length;i++) { if(a[i]<b[i]) return -1; if(a[i]>b[i]) return 1; }
    return 0;
  }
  function recommend(catalog, patient) {
    const {condition,origin_id,severity,age,pregnant=false}=patient;
    const conditions=Object.fromEntries(catalog.conditions.map(c=>[c.id,c]));
    const origins=Object.fromEntries(catalog.origins.map(o=>[o.id,o]));
    const flags=new Set(catalog.red_flags.map(f=>f.id));
    const owns=(object,key)=>Object.prototype.hasOwnProperty.call(object,key);
    if(!owns(conditions,condition) || !owns(origins,origin_id) || !["mild","moderate","severe","critical"].includes(severity))
      throw new Error("病情类别、所在地区或严重程度无效。");
    if(!Number.isInteger(age) || age<0 || age>120) throw new Error("年龄须为0至120岁的整数。");
    if(typeof pregnant!=="boolean") throw new Error("孕产期状态须为是或否。");
    if(!Array.isArray(patient.red_flags??[])) throw new Error("危险表现格式无效。");
    const red_flags=[...new Set(patient.red_flags||[])];
    if(red_flags.some(f=>!flags.has(f))) throw new Error("存在未知危险表现。");
    if(condition==="pediatrics" && age>=18) throw new Error("儿童疾病场景须使用18岁以下年龄。");
    if(condition==="obstetrics" && !pregnant) throw new Error("孕产期异常场景须勾选孕产期患者。");
    const origin=origins[origin_id], disease=conditions[condition], cap=disease.capability;
    const emergency=red_flags.length>0 || severity==="critical" || ["chest","stroke"].includes(condition)
      || (severity==="severe" && ["altitude","trauma","obstetrics","pediatrics"].includes(condition));
    const localMild=severity==="mild" && !emergency && ["skin","trauma","pediatrics"].includes(condition);
    const distances=Object.fromEntries(catalog.hospitals.map(h=>[h.id,distanceKm(origin,origins[h.origin_id])]));
    const supports=h=>Object.prototype.hasOwnProperty.call(h.capabilities,cap);
    const nearestKey=h=>[distances[h.id],-Number(supports(h)),h.tier,h.id];
    const nearest=[...catalog.hospitals].sort((a,b)=>compare(nearestKey(a),nearestKey(b)))[0];
    const eligible=localMild ? [...catalog.hospitals] : catalog.hospitals.filter(supports);
    const rank=h=>[severity!=="severe" || emergency || h.tier===3 ? 0 : 1,distances[h.id],h.id];
    const ordered=[...eligible].sort((a,b)=>compare(rank(a),rank(b)));
    const target=ordered[0]||null;
    const initial=(emergency || localMild || (target && distances[target.id]>50) ? nearest : target)||nearest;
    const needsTransfer=target!==null && initial.id!==target.id;
    function item(h) {
      const specialty=supports(h), d=distances[h.id], approx=roundEven(d/10)*10;
      return {hospital_id:h.id,specialty_documented:specialty,distance_km_approx:d>=10 ? approx : null,
        distance_label:d<10 ? "同一市 / 县城示意锚点" : `约${approx} km · 区域直线`,
        reasons:[specialty ? `公开资料列有${catalog.capability_labels[cap]}相关科室或中心。`
          : "公开资料支持综合门诊初评；未确认该病种的专科能力。",
          d<10 ? "与患者使用相同市 / 县城锚点，建议先确认当地实际首诊点。"
          : "按行政中心直线距离比较，实际道路与转运时长须另行核定。",
          "当前床位、人员、设备运行及接诊状态均待接收医院确认。"],
        evidence_source:specialty ? h.capabilities[cap] : h.capabilities.basic,status:"awaiting_confirmation"};
    }
    let urgency,headline,action;
    if(emergency) {
      urgency="立即急救"; headline="先就近急救，再由救治团队决定转运";
      action="立即拨打120，报告患者实际位置与危险表现；由急救调度确认首诊医院，不应自行长途转院。";
    } else if(localMild) {
      urgency="本地评估"; headline="先在本地评估，按需转专科";
      action="先由本地医生完成初诊；如治疗无改善或出现危险表现，应重新评估并升级转诊。";
    } else if(needsTransfer) {
      urgency="评估后上转"; headline="当地完成初评，确认接收后转专科";
      action="先完成当地检查与病情稳定性评估，必要时远程会诊；接收医院同意后再制定转运方案。";
    } else {
      urgency="专科评估"; headline="优先考虑本区域具备相关科室的医院";
      action="联系接收医院确认相应科室和就诊安排；病情变化时立即重新评估急救需求。";
    }
    const steps=[{kind:"initial",hospital_id:initial.id,
      title:emergency ? "就近急诊候选 · 由120核定" : "首诊 / 当地评估",
      description:emergency ? "核对实际位置、生命体征及当前救治能力。" : "由医生完成必要检查，确认病情及是否需要上转。"}];
    if(needsTransfer) {
      steps.push({kind:"consult",hospital_id:null,title:"会诊与接收确认",
        description:"核实专科人员、设备、床位及转运风险；联系接收医院。"});
      steps.push({kind:"transfer",hospital_id:target.id,title:"病情允许后 · 专科上转候选",
        description:"须由临床团队确认，连线仅为转诊关系示意。"});
    } else steps.push({kind:"confirm",hospital_id:null,title:"确认接诊与后续方案",
      description:"是否住院、治疗或跨区域转诊，由接诊医生进一步决定。"});
    const notes=["演示规则未经临床验证，输出是待确认的候选建议，不构成诊断、接收承诺或救护车调度。",
      "只比较当前收录的10家医院；附近可能有更合适、尚未收录的医疗机构。",catalog.position_note];
    if(condition==="altitude") notes.push("疑似重症高原病：由急救团队评估及时供氧及安全下降海拔，地图连线不代表下降海拔方案。");
    if(condition==="stroke") notes.push("记录最后正常时间；卒中中心建成不代表当日可溶栓或取栓，须急救团队即时确认。");
    if(pregnant && condition!=="obstetrics") notes.push("孕产期患者须共同确认产科支持、检查与转运安全性。");
    if(age<18) notes.push("未成年患者须确认儿科支持；新生儿及小婴儿需要单独的年龄分层评估。");
    if(red_flags.length && ["mild","moderate"].includes(severity)) notes.push("已因危险表现覆盖所选严重程度，升级为立即急救。");
    const eligibleIds=new Set(eligible.map(h=>h.id));
    const excluded=catalog.hospitals.filter(h=>!eligibleIds.has(h.id)).map(h=>({hospital_id:h.id,
      reason:"本轮资料未确认相应专科能力，未纳入专科候选；可承担的初评需另行确认。"}));
    return {rule_version:catalog.version,emergency,urgency,headline,action,condition:disease,origin,
      patient:{age,pregnant,severity,red_flags},initial:item(initial),target:target ? item(target) : null,
      needs_transfer:needsTransfer,candidates:ordered.slice(0,3).map(item),steps,notes,excluded,
      clinical_sources:condition==="altitude" ? ["altitude_guide"] : condition==="stroke" ? ["stroke_guide"] : [],
      logic:"危险表现优先 → 公开能力筛选 → 就近初评 → 核实接收与转运。距离仅为行政中心直线。"};
  }
  return {recommend,distanceKm};
});
