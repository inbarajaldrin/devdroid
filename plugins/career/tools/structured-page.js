({root=document, queryAll=(css, scope=root)=>Array.from(scope.querySelectorAll(css)), visible, selector, label, humanOnly=()=>false}) => {
  // Discovery only: consumed elements stay as DOM identities for the native reader.
  const all=(css, scope=root)=>Array.from(queryAll(css, scope));
  const text=el=>(el?.innerText || el?.textContent || '').replace(/\s+/g,' ').trim();
  const named=el=>String(label(el) || '').trim();
  const human=/\b(?:password|passphrase|passcode|captcha|authenticator|otp|totp|2fa|mfa|two factor|one time|security question)\b|\b(?:verification|authentication|confirmation|security|login|access|email|sms|sign in|\d+ digit)\s+(?:code|token)\b|\bverification number\b|\bcode\b.{0,80}\b(?:sent|emailed|texted)\b|\bcode\s+from\s+your\b|^(?:code|pin)$/i;
  const authenticationText=value=>human.test(String(value || '').replace(/[_-]/g,' ').replace(/\s+/g,' ').replace(/^[\s*?!.:]+|[\s*?!.:]+$/g,''));
  const controls='input:not([type=hidden]),select,textarea,[contenteditable=true]';
  const groupName=el=>{
    const aria=el.getAttribute('aria-label');
    const refs=(el.getAttribute('aria-labelledby') || '').split(/\s+/).filter(Boolean);
    const referenced=refs.map(id=>el.ownerDocument.getElementById(id));
    if(aria)return aria.trim();
    if(refs.length && referenced.every(n=>n && visible(n)))return referenced.map(text).join(' ');
    const children=Array.from(el.children).filter(n=>visible(n) && !n.querySelector(controls));
    for(const kind of ['legend','h2,h3,h4,[role=heading]','label']){
      const names=children.filter(n=>n.matches(kind));
      if(names.length)return names.length===1?text(names[0]):'';
    }
    return '';
  };
  const unit=el=>{
    if(!el.matches('input') || !['text','tel','number'].includes(el.type))return null;
    const hints=[named(el),el.getAttribute('placeholder'),el.getAttribute('autocomplete')].filter(Boolean).map(s=>s.trim().replace(/\s*\*\s*$/,'').toLowerCase());
    const units=new Set(hints.map(s=>({month:'month',mm:'month','bday-month':'month',day:'day',dd:'day','bday-day':'day',year:'year',yyyy:'year','bday-year':'year'})[s]).filter(Boolean));
    return units.size===1?[...units][0]:null;
  };
  const fields=[],handled=new Set(),repeaters=[];
  const inputs=all('input').filter(visible);
  for(const input of inputs){
    if(handled.has(input) || !unit(input))continue;
    for(let group=input.parentElement;group && group!==root && !group.matches('form,body,html');group=group.parentElement){
      const members=all(controls,group);
      if(members.length>3)break;
      if(members.length<2 || members.some(el=>!visible(el) || !unit(el) || handled.has(el)))continue;
      const units=members.map(unit);
      if(new Set(units).size!==members.length || !units.includes('month') || !units.includes('year') || members.length===3 && !units.includes('day'))continue;
      if(new Set(members.map(el=>el.form)).size!==1)continue;
      const name=groupName(group);
      if(!name)continue;
      const sectionNode=group.parentElement?.closest('fieldset,[role=group],section,article');
      const section=sectionNode?groupName(sectionNode):'';
      const surrounding=[];
      for(let node=group;node && !node.matches('form,body,html');node=node.parentElement){
        const previous=node.previousElementSibling;
        if(previous && visible(previous) && !previous.matches(controls) && !previous.querySelector(controls+',button'))surrounding.push(text(previous));
      }
      const context=[section,name,...surrounding,...all('p,small',group).filter(visible).map(text)].filter(Boolean).join(' ');
      const parts=members.map(el=>({unit:unit(el),selector:selector(el),command:el.type==='number'?'type':'fill'}));
      const stopped=humanOnly(group) || authenticationText(context) || members.some(el=>humanOnly(el) || el.disabled || el.readOnly || [named(el),...Array.from(el.labels || []).map(text),el.autocomplete].some(authenticationText));
      const values=Object.fromEntries(members.map(el=>[unit(el),el.value]));
      const empty=members.every(el=>!el.value);
      const y=Number(values.year),m=Number(values.month),d=values.day===undefined?1:Number(values.day);
      const leap=y%4===0 && (y%100!==0 || y%400===0);
      const days=[31,leap?29:28,31,30,31,30,31,31,30,31,30,31];
      const valid=/^\d{4}$/.test(values.year) && y>=1 && /^\d{1,2}$/.test(values.month) && m>=1 && m<=12 && (values.day===undefined || /^\d{1,2}$/.test(values.day)) && d>=1 && d<=days[m-1];
      const value=empty?'':valid?`${values.year}-${String(m).padStart(2,'0')}${values.day===undefined?'':'-'+String(d).padStart(2,'0')}`:null;
      fields.push({name,visible_name:name,selector:selector(group),form:members[0].form?selector(members[0].form):null,type:'date-parts',section,context,required:members.some(el=>el.required || el.getAttribute('aria-required')==='true') || group.getAttribute('aria-required')==='true',human_only:stopped,value:stopped?'':value,date_parts_valid:empty || valid,part_values:members.map(el=>stopped?'':el.value),write:{command:'date-parts',parts},compare:{mode:'exact'}});
      members.forEach(el=>handled.add(el));
      break;
    }
  }
  // Names identify candidates, never evidence of non-submission.
  const control=el=>({name:named(el) || text(el),visible_name:text(el),accessible_name:el.getAttribute('aria-label') || text(el),selector:selector(el),form:el.form?selector(el.form):null,tag:el.tagName.toLowerCase(),type:el.type || null,enabled:!el.disabled && el.getAttribute('aria-disabled')!=='true',non_submitting:false,evidence:''});
  const scopedButtons=scope=>all('button,input[type=button],input[type=submit]',scope).filter(visible);
  const containers=all('fieldset,[role=group],section,article');
  for(const scope of containers){
    const name=groupName(scope);
    if(!name || !visible(scope))continue;
    const adds=scopedButtons(scope).filter(el=>/^add (?:another|more)(?:\s|$)/i.test(named(el) || text(el)));
    if(adds.length!==1 || adds[0].closest('fieldset,[role=group],section,article')!==scope)continue;
    const entries=containers.filter(el=>el!==scope && scope.contains(el) && el.parentElement.closest('fieldset,[role=group],section,article')===scope && visible(el) && groupName(el) && all(controls,el).some(visible)).map(el=>{
      const saves=scopedButtons(el).filter(button=>/^save(?:\s+(?:entry|changes))?$/i.test(named(button) || text(button)));
      return {name:groupName(el),selector:selector(el),field_selectors:all(controls,el).filter(visible).map(selector),save_control:saves.length===1?control(saves[0]):null};
    });
    if(entries.length && new Set(entries.map(e=>e.name)).size===entries.length)repeaters.push({name,selector:selector(scope),entries,add_control:control(adds[0])});
  }
  return {fields,handled:[...handled],repeaters};
}
