({root, search, popup=null, chips, options, path, commit=null, searchTrigger=null, noResults=null,
  ownershipEvidence='', visible, selector, label, humanOnly=()=>false, context=''}) => {
  // The caller supplies observed DOM relationships, never a hostname recipe.
  const text=el=>(el?.innerText || el?.textContent || '').replace(/\s+/g,' ').trim();
  const named=el=>String(label(el) || '').trim();
  const human=/\b(?:password|passphrase|passcode|captcha|authenticator|otp|totp|2fa|mfa|two factor|one time|security question)\b|\b(?:verification|authentication|confirmation|security|login|access|email|sms|sign in|\d+ digit)\s+(?:code|token)\b|\bverification number\b|\bcode\b.{0,80}\b(?:sent|emailed|texted)\b|\bcode\s+from\s+your\b|^(?:code|pin)$/i;
  const authenticationText=value=>human.test(String(value || '').replace(/[_-]/g,' ').replace(/\s+/g,' ').replace(/^[\s*?!.:]+|[\s*?!.:]+$/g,''));
  // A list of country dial codes labelled only "Code" (Meta's phone prefix) is picked, never typed.
  // Same rule as field_policy.dial_code_choice: a combobox or select whose known options, or else
  // whose chosen value, are dial codes. A text box named "Code" stays a human step.
  const dialCode=/^\+\d{1,4}(?:[ -]\d{1,4})?(?:\s+\S.*)?$|^\S.*\(\+\d{1,4}(?:[ -]\d{1,4})?\)$/;
  const plainLabel=value=>String(value || '').replace(/[_-]/g,' ').replace(/\s+/g,' ').replace(/^[\s*?!.:]+|[\s*?!.:]+$/g,'');
  const dialCodeChoice=field=>{
    if(!['combobox','select'].includes(field.type))return false;
    const options=(field.options || []).filter(option=>typeof option==='string').map(option=>option.trim())
      .filter(option=>!/^(?:select|choose|please (?:select|choose))\b.*$|^[\s\-–—]*$/i.test(option));
    if(options.length)return options.every(option=>dialCode.test(option));
    return dialCode.test(String(field.value || '').trim().replace(/^code\s+/i,''));
  };
  const authenticationFor=(field,values)=>values.some(value=>authenticationText(value) && !(/^code$/i.test(plainLabel(value)) && dialCodeChoice(field)));
  const unknown=[],handled=[];
  const refuse=reason=>({field:null,handled:[],unknown:[{selector:root?selector(root):null,reason}]});
  const identity=item=>({key:item.key ?? null,label:item.label});
  const validIdentity=item=>item && typeof item.label==='string' && !!item.label.trim() && (item.key==null || typeof item.key==='string' && !!item.key.trim());
  if(!Array.isArray(chips) || !Array.isArray(options) || !Array.isArray(path))return refuse('Prompt chips, options and path must be explicitly observed');
  if(!root || !search || root.matches('form,body,html') || !root.contains(search) || !visible(root) || !visible(search) || !search.matches('input[type=text],input[type=search],input:not([type])'))return refuse('Unbounded prompt search');
  const name=named(root);
  if(!name || !path.every(validIdentity))return refuse('Unnamed prompt or unobserved branch path');
  const controls=(search.getAttribute('aria-controls') || '').split(/\s+/);
  const ownership=typeof ownershipEvidence==='string'?ownershipEvidence.trim():'';
  if(popup && !(popup.id && controls.includes(popup.id)) && !ownership)return refuse('Prompt popup has no observed owner');
  if(popup && popup.contains(root))return refuse('Prompt popup contains its field');
  const live=[];
  for(const item of options){
    const el=item.element;
    if(!popup || !el || !popup.contains(el) || chips.some(chip=>chip.element===el || chip.element?.contains(el)))return refuse('Prompt option is outside its owned popup');
    if(!visible(el))continue;
    if(!['branch','leaf'].includes(item.kind))return refuse('Prompt option needs an observed branch or leaf kind');
    const option={...identity({key:item.key,label:named(el)}),selector:selector(el),kind:item.kind,parent:path.map(identity),
      visible_name:text(el),accessible_name:el.getAttribute('aria-label') || text(el),
      enabled:!el.matches(':disabled') && el.getAttribute('aria-disabled')!=='true',
      human_only:!!item.human_only || humanOnly(el) || [named(el),text(el)].some(authenticationText),
      non_submitting:item.non_submitting===true,evidence:typeof item.evidence==='string'?item.evidence:''};
    if(!validIdentity(option) || !option.selector)return refuse('Prompt option lacks an exact identity');
    live.push(option);
  }
  if(new Set(live.map(o=>o.label)).size!==live.length || new Set(live.map(o=>o.selector)).size!==live.length || live.some(o=>o.key!==null && live.filter(other=>other.key===o.key).length!==1))return refuse('Ambiguous prompt option identities');
  const selected=[];
  for(const item of chips){
    const el=item.element;
    if(!el || !root.contains(el) || el.contains(search) || el.querySelector('input,select,textarea'))return refuse('Unbounded selected prompt chip');
    if(!visible(el))continue;
    const copy=el.cloneNode(true);
    copy.querySelectorAll('button,[role=button],svg').forEach(node=>node.remove());
    const chip=identity({key:item.key,label:text(copy)});
    if(!validIdentity(chip))return refuse('Selected chip has no exact visible label');
    selected.push(chip);
  }
  if(new Set(selected.map(c=>c.label)).size!==selected.length || selected.some(c=>c.key!==null && selected.filter(other=>other.key===c.key).length!==1))return refuse('Ambiguous selected prompt chips');
  const required=search.required || search.getAttribute('aria-required')==='true' || root.getAttribute('aria-required')==='true';
  const busy=[root,popup].filter(Boolean).some(el=>el.getAttribute('aria-busy')==='true' || Array.from(el.querySelectorAll('[aria-busy=true],[role=progressbar]')).some(visible));
  const no_results=!!(noResults && popup?.contains(noResults) && visible(noResults));
  const stopped=humanOnly(root) || humanOnly(search) || search.disabled || search.readOnly || /password|one-time-code/.test(search.autocomplete) ||
    authenticationFor({type:'combobox',options:live.filter(o=>o.kind==='leaf').map(o=>o.label),value:selected.map(c=>c.label).join('; ')},
      [name,context,...path.map(p=>p.label),...selected.map(c=>c.label)]) || live.some(o=>o.human_only) || chips.some(c=>humanOnly(c.element));
  // Chip nodes are selections, not live options, even if they carry role=option.
  handled.push(root,search,...chips.map(c=>c.element));
  if(popup)handled.push(popup,...options.map(o=>o.element));
  if(noResults)handled.push(noResults);
  const field={name,visible_name:name,selector:selector(root),form:search.form?selector(search.form):null,
    type:'combobox',required:!!required,human_only:!!stopped,context,value:selected.map(c=>c.label).join('; '),choice_identity:selected,
    options:live.filter(o=>o.kind==='leaf').map(o=>o.label),compare:{mode:'exact'},write:{command:'inspect-prompt'},
    choice:{label:name,open_selector:selector(search),search_selector:selector(search),requires_search:true,
      search:search.value || '',expanded:!!popup && visible(popup),live,loading:busy,
      ready:!!popup && visible(popup) && !busy,inspected:true,
      prompt:{root_selector:selector(root),page_url:root.ownerDocument.location.href,popup_selector:popup?selector(popup):null,path:path.map(identity),chips:selected,
        ownership_evidence:ownership,no_results,commit:commit?{...commit}:null,search_trigger:searchTrigger?{...searchTrigger}:null}}};
  return {field,handled:[...new Set(handled)],unknown};
}
