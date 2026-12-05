(async (hashFiles = true) => {
  const visible = el => {
    if (!el || !el.getClientRects().length || el.closest('details:not([open])')) return false;
    for (let node=el;node;node=node.parentElement) {
      const style=getComputedStyle(node);
      if (style.visibility==='hidden' || style.display==='none' || Number(style.opacity)===0) return false;
    }
    const r=el.getBoundingClientRect();
    return r.right+scrollX>0 && r.bottom+scrollY>0 && r.left+scrollX<Math.max(document.documentElement.scrollWidth,innerWidth);
  };
  const text=el=>(el?.innerText || el?.textContent || '').replace(/\s+/g,' ').trim();
  const humanAction=/\b(?:password|passphrase|passcode|captcha|authenticator|otp|totp|2fa|mfa|one[- ]time|signature|consent|certification|declaration|agree|accept|acknowledge|certify|terms|verification|authentication)\b/i;
  const labelText=el=>{
    const read=node=>{
      if(node.nodeType===Node.TEXT_NODE)return node.textContent;
      if(node.nodeType!==Node.ELEMENT_NODE || node.matches('input,select,textarea,button,svg,script,style') || node.matches('a[href]') && node.querySelector('input,select,textarea'))return '';
      const style=getComputedStyle(node);
      if(node.hidden || style.display==='none' || style.visibility==='hidden' || Number(style.opacity)===0)return '';
      return Array.from(node.childNodes).map(read).join(' ');
    };
    return el?read(el).replace(/\s+/g,' ').trim():'';
  };
  const name=el=>el.getAttribute('aria-label') || (el.getAttribute('aria-labelledby') || '').split(/\s+/).map(id=>text(document.getElementById(id))).join(' ').trim() || Array.from(el.labels || []).map(labelText).join(' ').trim() || el.getAttribute('placeholder') || el.name || text(el);
  const selector=el=>{
    if(el.id && document.querySelectorAll('#'+CSS.escape(el.id)).length===1)return '#'+CSS.escape(el.id);
    const parts=[];
    while(el && el.nodeType===1){const tag=el.tagName.toLowerCase(),peers=el.parentElement?Array.from(el.parentElement.children).filter(p=>p.tagName===el.tagName):[el];parts.unshift(`${tag}:nth-of-type(${peers.indexOf(el)+1})`);el=el.parentElement;}
    return parts.join(' > ');
  };
  const formOf=el=>el.form || el.closest('form');
  const forms=Array.from(document.forms).filter(el=>visible(el) && !el.closest('footer,nav'));
  const activeForm=forms.length===1?forms[0]:null;
  const belongs=el=>!el.closest('footer,nav') && (!formOf(el) || formOf(el)===activeForm);
  const formKey=el=>formOf(el)?selector(formOf(el)):null;
  const questionLabel=(el,group=[el])=>{
    for(let node=el;node?.parentElement && node.parentElement!==formOf(el) && node.parentElement!==document.body;node=node.parentElement){
      const container=node.parentElement;
      // A question owns one native field or one complete named choice group.
      const controls=Array.from(container.querySelectorAll('input,select,textarea')).filter(c=>c.type!=='hidden');
      if(controls.some(c=>!group.includes(c)))break;
      if(!group.every(c=>container.contains(c)))continue;
      const previous=node.previousElementSibling;
      if(previous && visible(previous) && !previous.matches('input,select,textarea') && !previous.querySelector('input,select,textarea,button')){
        const label=labelText(previous);if(label)return label;
      }
    }
    return '';
  };
  const precedingContext=el=>{
    const parts=[];
    for(let node=el.closest('label') || el;node && node!==formOf(el) && node!==document.body;node=node.parentElement){
      const previous=node.previousElementSibling;
      if(previous && !previous.matches('input,select,textarea') && !previous.querySelector('input,select,textarea,button'))parts.push(text(previous));
    }
    return parts.join(' ');
  };
  const choiceVisible=el=>visible(el) || Array.from(el.labels || []).some(visible);
  const nativeUpload=el=>el.type==='file' && formOf(el)===activeForm && !el.disabled && !el.parentElement.closest('[hidden],[aria-hidden=true]') && (Array.from(el.labels || []).some(visible) || el.getAttribute('aria-label'));
  const widgetHelper=el=>{
    if(humanAction.test([name(el),questionLabel(el),precedingContext(el)].join(' ')))return false;
    // A hidden validity proxy belongs to its sole labelled combobox, not another answer.
    if(el.matches('input[aria-hidden=true][required][tabindex="-1"]') && !visible(el) && !name(el)){
      const primary=el.parentElement.querySelectorAll('input[role=combobox][aria-required=true]');
      if(primary.length===1 && visible(primary[0]) && name(primary[0]) && Array.from(el.parentElement.querySelectorAll('input,select,textarea')).every(node=>node===el || node===primary[0]))return true;
    }
    // A collapsed, explicitly owned list search is a buffer inside an inactive popup.
    if(el.matches('input[type=search][role=combobox][aria-controls]') && !visible(el)){
      const popup=el.closest('[role=dialog][id]'),list=document.getElementById(el.getAttribute('aria-controls'));
      if(popup && !visible(popup) && list?.getAttribute('role')==='listbox' && popup.contains(list) &&
        Array.from(document.querySelectorAll('[aria-controls][aria-expanded=false]')).some(control=>visible(control) && control.getAttribute('aria-controls')===popup.id))return true;
    }
    return false;
  };
  const unreadable=[],unknown=[],fields=[],radios=new Set(),groups=new Set();
  const unread=(el,reason)=>{unreadable.push(reason);unknown.push({selector:selector(el),reason});};
  const checkboxGroup=el=>{
    if(el.type!=='checkbox' || !el.name)return null;
    const group=Array.from(document.querySelectorAll('input[type=checkbox]')).filter(r=>r.name===el.name && r.form===el.form && !r.disabled && choiceVisible(r));
    if(group.length<2)return null;
    let container=el.parentElement;while(container && !group.every(r=>container.contains(r)))container=container.parentElement;
    const label=Array.from(document.querySelectorAll('label')).find(l=>[el.name,el.name.replace(/\[\]$/,'')].includes(l.htmlFor) && !group.some(r=>Array.from(r.labels || []).includes(l))) || container?.querySelector('legend,[role=heading]');
    const options=group.map(name);
    return label && text(label) && options.every(Boolean) && new Set(options).size===options.length?{group,label,container,options}:null;
  };
  for(const el of document.querySelectorAll('input,select,textarea')){
    if(!belongs(el) || widgetHelper(el) || ['hidden','submit','button','reset','image'].includes(el.type))continue;
    const multi=checkboxGroup(el);
    if(!visible(el) && !nativeUpload(el) && !(multi && choiceVisible(el))){
      if(!el.parentElement.closest('[hidden],[aria-hidden=true]') || el.closest('details:not([open])'))unread(el,'Unread native field: '+name(el));
      continue;
    }
    const type=el.tagName==='TEXTAREA'?'textarea':el.tagName==='SELECT'?'select':el.type || 'text';
    if(el.getAttribute('role')==='combobox' && el.tagName!=='SELECT')unread(el,'Unread combobox: '+name(el));
    if(el.tagName==='SELECT' && el.multiple)unread(el,'Unread multiple selection: '+name(el));
    const legend=el.closest('fieldset')?.querySelector('legend');
    const associated=Array.from(el.labels || []).map(labelText).join(' ').trim();
    const inferred=associated?'':questionLabel(el);
    let field={name:el.getAttribute('aria-label') || (el.getAttribute('aria-labelledby') || '').split(/\s+/).map(id=>text(document.getElementById(id))).join(' ').trim() || associated || inferred || name(el),visible_name:associated || inferred,selector:selector(el),form:formKey(el),type,required:el.required || el.getAttribute('aria-required')==='true',value:el.value || '',section:text(legend),context:text(legend),human_only:type==='password' || /password|one-time-code/.test(el.autocomplete || '')};
    if(field.human_only && type!=='checkbox')field.value='';
    if(multi){
      const key=formKey(el)+':'+el.name;if(groups.has(key))continue;groups.add(key);
      field={...field,name:text(multi.label),visible_name:text(multi.label),context:text(multi.label),type:'multiselect',human_only:false,options:multi.options,value:multi.group.filter(r=>r.checked).map(name).join('; '),required:multi.group.some(r=>r.required) || multi.container?.getAttribute('aria-required')==='true' || /\*/.test(text(multi.label)),option_selectors:Object.fromEntries(multi.group.map(r=>[name(r),selector(r)]))};
      field.write={command:'toggle-options'};
    }else if(type==='radio'){
      const key=formKey(el)+':'+el.name;if(radios.has(key))continue;radios.add(key);
      const group=Array.from(document.querySelectorAll('input[type=radio]')).filter(r=>r.name===el.name && r.form===el.form && choiceVisible(r));
      const groupName=el.closest('[role=radiogroup]');
      const question=text(legend) || (groupName && name(groupName)) || questionLabel(el,group);
      if(!question || group.some(r=>!name(r)) || new Set(group.map(name)).size!==group.length)unread(el,'Ambiguous radio question: '+el.name);
      field={...field,name:question || el.name,visible_name:question || '',context:question || '',options:group.map(name),option_selectors:Object.fromEntries(group.map(r=>[name(r),selector(r)])),value:group.some(r=>r.checked)?name(group.find(r=>r.checked)):'',required:group.some(r=>r.required)};
      field.write={command:'check',option:true};
    }else if(type==='select'){
      field.options=Array.from(el.options).map(text);field.value=el.value?text(el.selectedOptions[0]):'';field.write={command:'select'};
    }else if(type==='file'){
      field.upload_native=true;field.value=el.files?.[0]?.name || '';field.write={command:'upload'};
      if(hashFiles && el.files?.length===1)field.sha256=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',await el.files[0].arrayBuffer()))).map(b=>b.toString(16).padStart(2,'0')).join('');
    }else if(type==='checkbox'){field.value=el.checked?'Yes':'No';field.write={command:'check'};}
    else field.write={command:['date','month','number','time','datetime-local','week','color','range'].includes(type)?'type':'fill'};
    field.compare={mode:type==='tel'?'digits':'exact'};
    field.context+=' '+precedingContext(el);
    const accessible=el.getAttribute('aria-label');
    if(accessible && field.visible_name && accessible.replace(/[\s*]+/g,' ').trim().toLowerCase()!==field.visible_name.replace(/[\s*]+/g,' ').trim().toLowerCase())unread(el,'Visible and accessible labels disagree: '+field.visible_name);
    field.human_only ||= humanAction.test([field.name,field.visible_name,field.context].join(' '));
    fields.push(field);
  }
  for(const el of document.querySelectorAll('[role=combobox],[role=listbox],[role=checkbox],[role=switch],[role=textbox],[role=searchbox],[role=radio],[role=slider],[role=spinbutton],[contenteditable],[aria-required=true],iframe')){
    if(belongs(el) && visible(el) && !el.matches('input,select,textarea') && !el.querySelector('input,select,textarea') && (el.tagName==='IFRAME' || el.isContentEditable || !el.hasAttribute('contenteditable')))unread(el,'Unread widget: '+name(el));
  }
  for(const el of document.querySelectorAll('[aria-pressed]'))if(belongs(el) && visible(el))unread(el,'Unread button answer: '+name(el));
  for(const el of (activeForm || document.body).querySelectorAll('*'))if(belongs(el) && visible(el) && (el.shadowRoot?.querySelector('input,select,textarea,button,[role=combobox],[role=listbox],[contenteditable=true]') || el.tagName.includes('-') && el.matches('[tabindex]:not([tabindex="-1"]),[role=button]')))unread(el,'Custom or shadow control requires a workspace reader');
  const repeated=new Set(fields.filter(field=>fields.filter(other=>other.name===field.name).length>1).map(field=>field.name));
  for(const field of fields)if(repeated.has(field.name) && field.section)field.name=field.section+' / '+field.name;
  const controls=Array.from(document.querySelectorAll('button,input[type=submit],a[href]')).filter(el=>visible(el) && belongs(el)).map(el=>{
    const label=el.tagName==='INPUT'?el.value || '':text(el);
    return {name:label,visible_name:label,accessible_name:el.getAttribute('aria-label') || label,selector:selector(el),form:formKey(el),enabled:!el.matches(':disabled') && el.getAttribute('aria-disabled')!=='true',tag:el.tagName.toLowerCase(),in_form:!!formOf(el),href:el.href || null,blocking:!!el.closest('dialog,[aria-modal=true],[role=alertdialog]')};
  });
  for(const c of controls)if(c.visible_name && c.visible_name.toLowerCase()!==c.accessible_name.toLowerCase())unreadable.push('Visible and accessible control names disagree');
  const body=document.body?.innerText || '',heading=text(Array.from(document.querySelectorAll('h1,h2,legend,[aria-current=step]')).find(visible)) || document.title || 'Application';
  const agreement=value=>/\bby\s+(?:submitting|applying|clicking|selecting|sending|continuing)\b/i.test(value) && /\b(?:agree|accept|consent|acknowledge|authori[sz]e|certif(?:y|ication)|terms|privacy|arbitration|policy)\b/i.test(value);
  const submission_terms=Array.from(document.querySelectorAll('p,small,div,span,label,section')).filter(el=>visible(el) && !el.closest('footer,nav') && agreement(text(el)) && !Array.from(el.children).some(c=>agreement(text(c)))).map(text).filter((v,i,a)=>a.indexOf(v)===i).join('\n');
  const errors=Array.from(document.querySelectorAll('[aria-invalid=true]')).filter(visible).map(text).filter(Boolean);
  const candidates=controls.filter(c=>c.tag!=='a');
  return {url:location.href,text:body,fields,controls,errors,confirmation:null,ready:document.readyState==='complete',busy:Array.from(document.querySelectorAll('[aria-busy=true],[role=progressbar]')).some(visible),blocked:Array.from(document.querySelectorAll('dialog,[aria-modal=true]')).some(visible),heading,submission_terms,
    unreadable:forms.length>1?unreadable.concat('Choose the application form explicitly'):unreadable,unknown,
    account_creation:Array.from(document.querySelectorAll('h1,h2,form legend')).some(el=>visible(el) && !el.closest('footer,nav') && /create (?:your |an? )?(?:candidate |careers? )?(?:account|profile)|\bsign\s*up\b|\bregister(?: to apply)?\b/i.test(text(el))),
    challenge:/verify (?:that )?you are human|security (?:challenge|check)|device check|solve (?:the |this )?captcha/i.test(body) || Array.from(document.querySelectorAll('iframe')).some(el=>visible(el) && /captcha|challenge|verification|(?:device|security) check/i.test(el.title+' '+el.getAttribute('aria-label')+' '+el.getAttribute('src'))),
    signed_out:fields.some(f=>f.type==='password'),step:{id:location.pathname+location.search+'#'+heading,label:heading},next_control:null,previous_control:null,apply_control:null,submit_control:candidates.length===1?candidates[0]:null};
})()
