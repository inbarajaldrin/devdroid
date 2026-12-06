// TEST-ONLY observation of declared REF-format fixture DATA. Never a production normalizer or port.
// Independently validates a narrow source domain; it does not execute captured source code.
(request => {
  const unsupported=reason=>({supported:false,reason});
  const keys=(value,names)=>value && typeof value==='object' && !Array.isArray(value) &&
    JSON.stringify(Object.keys(value).sort())===JSON.stringify([...names].sort());
  const text=node=>String(node?.innerText || node?.textContent || '').replace(/\s+/g,' ').trim();
  const field=request.source_field,core=request.core_field;
  if(location.href!==request.url || !field || !core || core.type!=='checkbox' ||
      typeof core.selector!=='string' || typeof core.form!=='string')return unsupported('DOCUMENT_OR_CORE_DOMAIN');
  if(field.widget!=='checkbox' || !field.aid || field.aidNth!==0 || field.key!==0 || field.visible!==true ||
      !Array.isArray(field.options) || field.options.length!==1 || !field.refs)return unsupported('SOURCE_FIELD_DOMAIN');
  // The fixture has exactly one leaf source field container and no source fallback-container widgets.
  const containers=Array.from(document.querySelectorAll('[data-automation-id^="formField-"]'))
    .filter(node=>!node.querySelector('[data-automation-id^="formField-"]'));
  if(containers.length!==1 || containers[0].getAttribute('data-automation-id')!==field.aid ||
      document.querySelector('button[aria-haspopup="listbox"],input[type="radio"],textarea'))return unsupported('SOURCE_READ_DOMAIN');
  const container=containers[0],boxes=Array.from(container.querySelectorAll('input[type="checkbox"]'));
  if(boxes.length!==1)return unsupported('SOURCE_SINGLE_CHECKBOX_REQUIRED');
  const primary=field.refs.box,chosen=primary || field.options[0].ref;
  if(!keys(chosen,['sel','nth','facts']) || typeof chosen.sel!=='string' || !chosen.sel ||
      chosen.nth!==null && (!Number.isSafeInteger(chosen.nth) || chosen.nth<0))return unsupported('REF_SHAPE');
  let all,coreNodes,forms;
  try {all=Array.from(document.querySelectorAll(chosen.sel));coreNodes=Array.from(document.querySelectorAll(core.selector));
    forms=Array.from(document.querySelectorAll(core.form));}catch{return unsupported('INVALID_SELECTOR');}
  if(chosen.nth===null && all.length!==1 || chosen.nth!==null && chosen.nth>=all.length)return unsupported('REF_INDEX');
  const target=all[chosen.nth ?? 0];
  if(!target || coreNodes.length!==1 || target!==coreNodes[0] || target!==boxes[0] || !target.isConnected ||
      target.ownerDocument!==document || target.getRootNode()!==document || target.tagName!=='INPUT' || target.type!=='checkbox' ||
      forms.length!==1 || forms[0]!==target.form || container.closest('form')!==target.form || !target.form?.contains(container))
    return unsupported('NATIVE_TARGET_OR_FORM_MISMATCH');
  const aid=target.getAttribute('data-automation-id');
  let expectedSelector,branch;
  if(target.id && document.querySelectorAll('#'+CSS.escape(target.id)).length===1){
    expectedSelector='#'+CSS.escape(target.id);branch='unique-id';
  }else {expectedSelector=aid?'[data-automation-id="'+aid+'"]':target.tagName.toLowerCase();branch=aid?'aid-nth':'tag-nth';}
  let expectedNodes;
  try {expectedNodes=Array.from(document.querySelectorAll(expectedSelector));}catch{return unsupported('SOURCE_REF_SELECTOR');}
  const expectedNth=branch==='unique-id'?null:expectedNodes.length>1?expectedNodes.indexOf(target):null;
  if(expectedNth===-1 || chosen.sel!==expectedSelector || chosen.nth!==expectedNth)return unsupported('SOURCE_REF_RULE');
  const facts={tag:target.tagName.toLowerCase(),type:target.getAttribute('type'),role:target.getAttribute('role'),
    in_form:!!target.closest('form'),aria:target.getAttribute('aria-label'),placeholder:target.getAttribute('placeholder'),
    text:text(target).slice(0,160),value:null,title:target.getAttribute('title'),alt:target.getAttribute('alt'),aid};
  if(!keys(chosen.facts,Object.keys(facts)) || Object.keys(facts).some(key=>chosen.facts[key]!==facts[key]))return unsupported('REF_FACTS');
  const option=field.options[0],label=target.id?document.querySelector('label[for="'+CSS.escape(target.id)+'"]'):null;
  const optionText=label?text(label):'',sourceValue=target.checked?(optionText || 'checked'):'';
  if(!option.ref || JSON.stringify(option.ref)!==JSON.stringify(chosen) || option.text!==optionText || option.checked!==target.checked ||
      field.value!==sourceValue || field.required!==false || field.label!=='Product updates' || core.name!==field.label ||
      container.querySelector('[aria-required="true"],abbr[title="required"],.requiredAsterisk'))return unsupported('SOURCE_VALUE_OR_OPTION_DATA');
  const names=['text','aria','value','title','alt','placeholder'].map(key=>String(facts[key] || ''));
  // Captured Page.guard + apply._clickable/is_submit_control permit this exact non-clickable shape.
  // No claim is made for other roles/types or names: they require another source-binding proof.
  const clickable=facts.tag==='button' || facts.tag==='a' || ['button','link'].includes(facts.role) ||
    facts.tag==='input' && ['button','submit','reset','image'].includes(facts.type);
  if(facts.type!=='checkbox' || !facts.in_form || clickable || names.some(name=>/\bsubmit\b/i.test(name)))return unsupported('SOURCE_GUARD_DOMAIN');
  const rect=container.getBoundingClientRect(),style=getComputedStyle(container);
  if(!rect.width || !rect.height || style.visibility==='hidden' || style.display==='none')return unsupported('SOURCE_VISIBILITY');
  return {supported:true,source_field:field,chosen_ref:chosen,
    source_target_argv:[chosen.sel,...(chosen.nth===null?[]:['--nth',String(chosen.nth)])],
    ref_branch:branch,core_locator:core.selector,core_form_locator:core.form,source_container:{aid:field.aid,key:0,aidNth:0},
    native:{same_element:true,same_form:true,same_container:true,connected:true,document_url:location.href,
      tag:facts.tag,type:facts.type,checked:target.checked,fixture_key:target.getAttribute('data-fixture-key')},
    guard_domain:{tag:facts.tag,authored_type:facts.type,role:facts.role,in_form:true,names,clickable:false,
      submit_word_matches:false,source_guard_permits_this_domain:true,scope:'captured-guard-structure-only; no original execution'}};
})
