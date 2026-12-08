(async (hashFiles = true, choiceCatalog = {}, humanStops = []) => {
  const dom=(__DOM_ROOTS__)(document);
  const ref=(el,id)=>dom.root(el).getElementById(id);
  const visible = el => {
    if (!el || !el.getClientRects().length || dom.closest(el,'details:not([open]),[inert],[aria-hidden=true]')) return false;
    for (let node=el;node;node=dom.parent(node)) {
      const style=getComputedStyle(node);
      if (style.visibility==='hidden' || style.display==='none' || Number(style.opacity)===0) return false;
    }
    const r=el.getBoundingClientRect();
    return r.right+scrollX>0 && r.bottom+scrollY>0 && r.left+scrollX<Math.max(document.documentElement.scrollWidth,innerWidth);
  };
  const text=el=>(el?.innerText || el?.textContent || '').replace(/\s+/g,' ').trim();
  const humanAction=/\b(?:password|passphrase|passcode|captcha|authenticator|otp|totp|2fa|mfa|two factor|one time|security question)\b|\b(?:verification|authentication|confirmation|security|login|access|email|sms|sign in|\d+ digit)\s+(?:code|token)\b|\bverification number\b|\bcode\b.{0,80}\b(?:sent|emailed|texted)\b|\bcode\s+from\s+your\b|^(?:code|pin)$/i;
  const authenticationText=value=>humanAction.test(String(value || '').replace(/[_-]/g,' ').replace(/\s+/g,' ').replace(/^[\s*?!.:]+|[\s*?!.:]+$/g,''));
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
  const outerLabels=el=>{
    const labels=[];let ambiguous=false;
    for(let scope=dom.root(el);scope.host;scope=dom.root(scope.host)){
      const host=scope.host,parent=dom.root(host);
      const found=Array.from(parent.querySelectorAll('label')).filter(label=>visible(label) &&
        (host.id && label.htmlFor===host.id || dom.contains(label,host)) && labelText(label));
      if(found.length && dom.all('input,select,textarea',host).filter(input=>input.type!=='hidden').length!==1)ambiguous=true;
      labels.push(...found);
    }
    return {labels:[...new Set(labels)],ambiguous};
  };
  const name=el=>el.getAttribute('aria-label') || (el.getAttribute('aria-labelledby') || '').split(/\s+/).map(id=>text(ref(el,id))).join(' ').trim() ||
    (el.matches('button,input[type=button],input[type=submit]') ? text(el) || el.value || el.name : '') ||
    Array.from(el.labels || []).map(labelText).join(' ').trim() || outerLabels(el).labels.map(labelText).join(' ') || questionLabel(el) || el.getAttribute('placeholder') || el.name || text(el);
  const selector=el=>{
    if(dom.root(el)!==document)return dom.locator(el);
    if(el.id && dom.all('#'+CSS.escape(el.id)).length===1)return '#'+CSS.escape(el.id);
    const parts=[];
    while(el && el.nodeType===1){const tag=el.tagName.toLowerCase(),peers=el.parentElement?Array.from(el.parentElement.children).filter(p=>p.tagName===el.tagName):[el];parts.unshift(`${tag}:nth-of-type(${peers.indexOf(el)+1})`);el=el.parentElement;}
    return parts.join(' > ');
  };
  const formOf=el=>el.form || dom.closest(el,'form');
  const userStopped=el=>humanStops.includes(name(el)) || humanStops.includes('selector:'+location.origin+'|'+(typeof selector(el)==='string'?selector(el):JSON.stringify(selector(el))));
  // Page chrome is a footer or nav outside any dialog or form; a dialog's own footer (LinkedIn's Next,
  // Review and Submit application) belongs to the application.
  const chrome=el=>{const node=dom.closest(el,'footer,nav');return !!node && !dom.closest(dom.parent(node),'dialog,[role=dialog],[aria-modal=true],form');};
  const forms=dom.all('form').filter(el=>visible(el) && !chrome(el));
  const activeForm=forms.length===1?forms[0]:null;
  const belongs=el=>!chrome(el) && (!formOf(el) || formOf(el)===activeForm);
  const formKey=el=>formOf(el)?selector(formOf(el)):null;
  const questionLabel=(el,group=[el])=>{
    for(let node=el;dom.parent(node) && dom.parent(node)!==formOf(el) && dom.parent(node)!==document.body;node=dom.parent(node)){
      const container=dom.parent(node);
      // A question owns one native field or one complete named choice group.
      const controls=dom.all('input,select,textarea',container).filter(c=>c.type!=='hidden');
      if(controls.some(c=>!group.includes(c)))break;
      if(!group.every(c=>dom.contains(container,c)))continue;
      const labels=Array.from(container.querySelectorAll('label')).filter(label=>visible(label) && !label.querySelector('input,select,textarea') && !group.some(control=>Array.from(control.labels || []).includes(label)));
      if(labels.length===1 && labelText(labels[0]))return labelText(labels[0]);
      const previous=node.previousElementSibling;
      if(previous && visible(previous) && !previous.matches('input,select,textarea') && !previous.querySelector('input,select,textarea,button')){
        const label=labelText(previous);if(label)return label;
      }
    }
    return '';
  };
  const precedingContext=el=>{
    const parts=[];
    for(let node=dom.closest(el,'label') || el;node && node!==formOf(el) && node!==document.body;node=dom.parent(node)){
      const previous=node.previousElementSibling;
      if(previous && visible(previous) && !previous.matches('input,select,textarea') && !dom.all('input,select,textarea,button',previous).length)parts.push(text(previous));
    }
    return parts.join(' ');
  };
  const choiceVisible=el=>visible(el) || Array.from(el.labels || []).some(visible);
  // A drawn box: the native input is hidden and its only labels are empty visible boxes (LinkedIn's checkboxes).
  const drawnBox=el=>el.type==='checkbox' && !visible(el) && el.labels?.length>0 &&
    Array.from(el.labels).every(label=>!labelText(label) && !label.querySelector('input,select,textarea')) && Array.from(el.labels).some(visible);
  const nativeUpload=el=>el.type==='file' && formOf(el)===activeForm && !el.disabled && !dom.closest(dom.parent(el),'[hidden],[aria-hidden=true]') && (Array.from(el.labels || []).some(visible) || el.getAttribute('aria-label'));
  const adjacentQuestion=el=>{
    for(let container=el.parentElement;container && container!==formOf(el) && container!==document.body;container=container.parentElement){
      const inputs=Array.from(container.querySelectorAll('input,select,textarea')).filter(input=>input.type!=='hidden');
      if(inputs.length!==1 || inputs[0]!==el)return null;
      const labels=Array.from(container.querySelectorAll('label')).filter(label=>visible(label) && !label.querySelector('input,select,textarea'));
      if(labels.length>1)return null;
      if(labels.length===1 && labelText(labels[0])){
        const label=labels[0],parts=Array.from(container.children).filter(node=>!node.contains(el) && !node.matches('input,select,textarea,button') && !node.querySelector('input,select,textarea,button')).map(labelText).filter(Boolean);
        return {container,label,name:labelText(label),context:parts.join(' ')};
      }
    }
    return null;
  };
  const adjacentAutocomplete=el=>{
    if(!el.matches('input[role=combobox][aria-autocomplete=list][aria-haspopup=listbox][aria-expanded]'))return null;
    const container=el.parentElement,question=adjacentQuestion(el);
    return question && container.querySelectorAll('input,select,textarea').length===1 && container.querySelectorAll('button').length<=1 && !container.querySelector('[aria-pressed]') ? {container,question} : null;
  };
  const selectShell=el=>{
    if(!el.matches('input.select__input[role=combobox][aria-autocomplete=list][aria-expanded]') || !el.id)return null;
    const shell=el.closest('.select-shell');
    return shell?.querySelectorAll('input[role=combobox]').length===1 && shell.querySelectorAll('.select__control').length===1 ? shell : null;
  };
  const choiceList=el=>{
    const ids=(el.getAttribute('aria-controls') || '').trim().split(/\s+/);
    if(ids.length!==1 || !ids[0])return null;
    const list=ref(el,ids[0]);
    return list?.getAttribute('role')==='listbox' && belongs(list) ? list : null;
  };
  const ownedMenus=new Set(Array.from(dom.all('input[role=combobox]')).filter(el=>belongs(el) && visible(el) && (selectShell(el) || adjacentAutocomplete(el))).map(choiceList).filter(Boolean));
  const captchaStorage=el=>{
    if(!el.matches('textarea[name="g-recaptcha-response"]') || el.required || el.autofocus || el.labels?.length || ['aria-label','aria-labelledby','placeholder','role','contenteditable'].some(attribute=>el.hasAttribute(attribute)))return false;
    if(el.id && !/^g-recaptcha-response(?:-\d+)?$/.test(el.id))return false;
    let hidden=false;
    for(let node=el;node;node=node.parentElement)if(node.hidden || getComputedStyle(node).display==='none'){hidden=true;break;}
    if(!hidden)return false;
    const container=el.parentElement;
    if(!container || container===document.body || container.querySelectorAll('input,select,textarea').length!==1)return false;
    return Array.from(container.querySelectorAll('iframe[src]')).some(frame=>{
      try{
        const url=new URL(frame.getAttribute('src'),location.href);
        return url.protocol==='https:' && /^(?:www\.)?(?:google\.com|recaptcha\.net)$/.test(url.hostname) && /^\/recaptcha\/(?:api2|enterprise)\/(?:anchor|bframe)(?:\/|$)/.test(url.pathname);
      }catch{return false;}
    });
  };
  const widgetHelper=el=>{
    if([name(el),el.name,el.id,el.autocomplete,questionLabel(el),precedingContext(el)].some(authenticationText) || userStopped(el))return false;
    // An optional resume parser is a separate opt-in tool, never an application answer.
    if(el.matches('input[type=file][tabindex="-1"]') && !el.required && !name(el) && !el.files?.length){
      const panel=el.parentElement;
      const headings=Array.from(panel?.querySelectorAll('h1,h2,h3,h4,[role=heading]') || []).filter(visible);
      const uploads=Array.from(panel?.querySelectorAll('button') || []).filter(visible);
      if(panel?.getAttribute('role')==='presentation' && panel.querySelectorAll('input,select,textarea').length===1 &&
        headings.length===1 && /^autofill from (?:your )?resum[eé]$/i.test(text(headings[0])) &&
        uploads.length===1 && /^upload file$/i.test(text(uploads[0])))return true;
    }
    // A hidden validity proxy belongs to its sole labelled combobox, not another answer.
    if(el.matches('input[aria-hidden=true][required][tabindex="-1"]') && !visible(el) && !name(el)){
      const primary=el.parentElement.querySelectorAll('input[role=combobox][aria-required=true]');
      if(primary.length===1 && visible(primary[0]) && name(primary[0]) && Array.from(el.parentElement.querySelectorAll('input,select,textarea')).every(node=>node===el || node===primary[0]))return true;
    }
    // A collapsed, explicitly owned list search is a buffer inside an inactive popup.
    if(el.matches('input[type=search][role=combobox][aria-controls]') && !visible(el)){
      const popup=el.closest('[role=dialog][id]'),list=ref(el,el.getAttribute('aria-controls'));
      if(popup && !visible(popup) && list?.getAttribute('role')==='listbox' && popup.contains(list) &&
        Array.from(dom.all('[aria-controls][aria-expanded=false]')).some(control=>visible(control) && control.getAttribute('aria-controls')===popup.id))return true;
    }
    return false;
  };
  const unreadable=[],unknown=[],fields=[],radios=new Set(),groups=new Set();
  const structured=(__STRUCTURED_FIELDS__)({queryAll:dom.all,visible,selector,label:name,
    humanOnly:el=>el.type==='password' || [name(el),el.name,el.id,el.autocomplete,precedingContext(el)].some(authenticationText) || userStopped(el)});
  const dateParts=new Set(structured.handled.filter(belongs));
  for(const field of structured.fields)if(dateParts.size && field.write.parts.every(part=>{
    try{return dateParts.has(dom.resolve(part.selector));}catch{return false;}
  }))fields.push(field);
  let responseChallenge=false;
  const unread=(el,reason)=>{unreadable.push(reason);unknown.push({selector:selector(el),reason});};
  // A popup select: a button or non-input combobox that opens a list of role=option items (Workday's "Select One"
  // buttons, Indeed's single-select whose popup is a dialog with a filter box). Its popup is the one element it
  // names in aria-controls. Without that, a visible listbox that no control names and that holds no field of its own
  // belongs to the one opener that says it is expanded, or (with no expanded state at all) the focused opener.
  const popupSelects=[],popupOwned=new Set(),popupInputs=new Set();
  {
    const placeholder=/^[\s\-–—]*(?:select|select one|select an? (?:option|answer)|choose(?: one| an? option)?|please (?:select|choose)(?: one| an? option)?|none selected)?[\s\-–—.]*$/i;
    const controlled=el=>{const ids=(el.getAttribute('aria-controls') || '').trim().split(/\s+/).filter(Boolean);return ids.length===1?ref(el,ids[0]):null;};
    const named=new Set(dom.all('[aria-controls]').flatMap(el=>(el.getAttribute('aria-controls') || '').trim().split(/\s+/).filter(Boolean).map(id=>ref(el,id))).filter(Boolean));
    const openers=dom.all('button[aria-haspopup=listbox],[role=combobox][aria-haspopup=listbox],[role=combobox][aria-controls]').filter(el=>!el.matches('input,select,textarea') && belongs(el) && visible(el) && !el.querySelector('input,select,textarea') && !dom.closest(dom.parent(el),'[role=listbox],[role=option]'));
    const loose=dom.all('[role=listbox]').filter(list=>{
      if(!visible(list) || named.has(list))return false;
      for(let node=dom.parent(list);node && node!==document.body && node!==document.documentElement;node=dom.parent(node)){
        if(named.has(node) || dom.all('input,select,textarea,button,[role=combobox]',node).some(control=>!dom.contains(list,control)))return false;
      }
      return true;
    });
    const focused=el=>dom.root(el).activeElement===el;
    const claimants=openers.filter(el=>!controlled(el) && (el.getAttribute('aria-expanded')==='true' || !el.hasAttribute('aria-expanded') && focused(el)));
    const openerName=el=>{
      const by=(el.getAttribute('aria-labelledby') || '').split(/\s+/).filter(id=>id && id!==el.id).map(id=>labelText(ref(el,id))).filter(Boolean).join(' ');
      const forLabel=el.id?dom.all('label').filter(label=>dom.root(label)===dom.root(el) && label.htmlFor===el.id && visible(label)).map(labelText).filter(Boolean).join(' '):'';
      return (by || forLabel || el.getAttribute('aria-label') || '').replace(/\s+/g,' ').trim();
    };
    for(const el of openers){
      const popup=controlled(el);
      let list=null,problem='';
      if(popup){
        list=popup.getAttribute('role')==='listbox'?popup:null;
        if(!list){const lists=dom.all('[role=listbox]',popup);list=lists.length===1?lists[0]:null;if(lists.length>1)problem='Ambiguous popup list: ';}
        if(!list && !problem && popup.getAttribute('role')!=='dialog')problem='Unowned popup list: ';
      }else if(claimants.includes(el) && loose.length){
        if(claimants.length===1 && loose.length===1)list=loose[0];
        else problem='Ambiguous popup list owner: ';
      }
      const raw=openerName(el),stripped=raw.replace(/\s*\*\s*required$/i,' *').trim(),name=stripped;
      if(!name)problem ||= 'Unnamed popup select: ';
      const open=!!list && visible(list);
      const searches=popup && popup!==list?dom.all('input',popup).filter(input=>input.type!=='hidden'):[];
      searches.forEach(input=>popupInputs.add(input));
      const search=searches.length===1 && searches[0].matches('input[type=text],input[type=search],input:not([type])')?searches[0]:null;
      if(searches.length && !search)problem ||= 'Unread popup search: ';
      [el,popup,list].filter(Boolean).forEach(node=>{popupOwned.add(node);ownedMenus.add(node);});
      if(list)dom.all('[role=listbox]',list).forEach(node=>{popupOwned.add(node);ownedMenus.add(node);});
      // Option clicks are stock OpenCLI clicks, which take document selectors only.
      if(!problem && dom.root(el)!==document)problem='Popup select inside a shadow root: ';
      if(problem){unreadable.push(problem+(name || text(el)));unknown.push({selector:selector(el),reason:problem+(name || text(el))});continue;}
      const live=open?dom.all('[role=option]',list).filter(option=>visible(option) && option.getAttribute('aria-disabled')!=='true').map(option=>({label:text(option),selector:selector(option),key:''})):[];
      if(live.some(option=>!option.label) || new Set(live.map(option=>option.label)).size!==live.length){unread(el,'Ambiguous dropdown options: '+name);continue;}
      const key=selector(el),cached=choiceCatalog[key];
      const inspected=!!(cached?.label===name && Array.isArray(cached.options) && cached.options.length);
      const catalog=inspected?cached.options:live;
      const shown=text(el),empty=placeholder.test(shown);
      const marked=open?dom.all('[role=option][aria-selected=true]',list).filter(visible).map(text):[];
      const value=empty?'':shown;
      const known=!(marked.length>1 || marked.length===1 && marked[0]!==value || inspected && value && !catalog.some(option=>option.label===value));
      if(!known)unread(el,'Unread selected dropdown identity: '+name);
      const loading=[el,popup,list].some(node=>node && visible(node) && (node.getAttribute('aria-busy')==='true' || dom.all('[aria-busy=true],[role=progressbar]',node).some(visible)));
      const legend=dom.closest(el,'fieldset')?.querySelector('legend');
      const field={name,visible_name:name,id:el.id || '',aid:el.getAttribute('data-automation-id') || '',selector:key,form:formKey(el),type:'combobox',
        required:el.getAttribute('aria-required')==='true' || /[✱*]\s*$/.test(name) || stripped!==raw,value,section:text(legend),
        context:[text(legend),precedingContext(el)].filter(Boolean).join(' '),human_only:userStopped(el),native_name:'',field_path:'',
        options:catalog.map(option=>option.label),write:{command:'inspect-choice'},compare:{mode:'exact'},
        choice:{label:name,open_selector:key,search_selector:search?selector(search):null,clear_selector:null,requires_search:false,
          search:open && search?search.value || '':'',query:'',expanded:open,live,loading,ready:open && !loading,inspected,selected_key:'',selection_known:known,
          popup:popup && popup!==list?'dialog':'listbox',close:popup && popup!==list?'toggle':'escape'}};
      const authentication=authenticationFor(field,[field.name,field.context,...field.options]);
      field.human_only ||= authentication || humanStops.includes(field.name);
      popupSelects.push(field);
    }
  }
  // The invisible reCAPTCHA badge asks nothing of anyone; a challenge it raises is a separate frame outside it.
  const passiveBadge=el=>{
    if(el.tagName!=='IFRAME' || !dom.closest(el,'.grecaptcha-badge'))return false;
    try{
      const url=new URL(el.getAttribute('src') || '',location.href);
      return url.protocol==='https:' && /^(?:www\.)?(?:google\.com|recaptcha\.net)$/.test(url.hostname) && /^\/recaptcha\/(?:api2|enterprise)\/anchor(?:\/|$)/.test(url.pathname);
    }catch{return false;}
  };
  const checkboxGroup=el=>{
    if(el.type!=='checkbox' || !el.name)return null;
    const group=Array.from(dom.all('input[type=checkbox]')).filter(r=>dom.root(r)===dom.root(el) && r.name===el.name && r.form===el.form && !r.disabled && choiceVisible(r));
    if(group.length<2)return null;
    let container=el.parentElement;while(container && !group.every(r=>container.contains(r)))container=container.parentElement;
    const label=Array.from(dom.all('label')).find(l=>[el.name,el.name.replace(/\[\]$/,'')].includes(l.htmlFor) && !group.some(r=>Array.from(r.labels || []).includes(l))) || container?.querySelector('legend,[role=heading]');
    const options=group.map(name);
    return label && text(label) && options.every(Boolean) && new Set(options).size===options.length?{group,label,container,options}:null;
  };
  const buttonAnswer=el=>{
    if(!el.matches('input[type=checkbox][tabindex="-1"]') || visible(el) || el.disabled)return null;
    const container=el.parentElement,buttons=Array.from(container.querySelectorAll('button'));
    if(container.querySelectorAll('input,select,textarea').length!==1 || buttons.length!==2 || buttons.some(button=>button.parentElement!==container || !visible(button) || button.disabled || !['true','false'].includes(button.getAttribute('aria-pressed'))))return null;
    const options=buttons.map(text);
    if(new Set(options.map(option=>option.toLowerCase())).size!==2 || !options.every(option=>/^(yes|no)$/i.test(option)))return null;
    const question=adjacentQuestion(el);
    if(!question)return null;
    const explicit=el.getAttribute('aria-label') || (el.getAttribute('aria-labelledby') || '').split(/\s+/).map(id=>text(ref(el,id))).join(' ').trim() || Array.from(el.labels || []).map(labelText).join(' ');
    if(explicit && explicit.toLowerCase()!==question.name.toLowerCase())return null;
    return {container,buttons,options,question};
  };
  const buttonAnswers=new Map(Array.from(dom.all('input[type=checkbox]')).filter(belongs).map(el=>[el,buttonAnswer(el)]).filter(([,answer])=>answer));
  const ownedButtons=new Set(Array.from(buttonAnswers.values()).flatMap(answer=>answer.buttons));
  for(const el of dom.all('input,select,textarea')){
    if(!belongs(el) || dateParts.has(el))continue;
    if(el.matches('textarea[name="g-recaptcha-response"]')){
      if(!captchaStorage(el)){unread(el,'Unread CAPTCHA response control: '+name(el));responseChallenge ||= visible(el);}
      continue;
    }
    if(widgetHelper(el) || popupInputs.has(el) || ['hidden','submit','button','reset','image'].includes(el.type))continue;
    const multi=checkboxGroup(el),answer=buttonAnswers.get(el);
    if(!visible(el) && !nativeUpload(el) && !answer && !((multi || el.type==='radio') && choiceVisible(el)) && !drawnBox(el)){
      if(!dom.closest(dom.parent(el),'[hidden],[aria-hidden=true]') || dom.closest(el,'details:not([open])'))unread(el,'Unread native field: '+name(el));
      continue;
    }
    const type=el.tagName==='TEXTAREA'?'textarea':el.tagName==='SELECT'?'select':el.type || 'text';
    const nativeShell=selectShell(el),autocomplete=nativeShell?null:adjacentAutocomplete(el),shell=nativeShell || autocomplete?.container;
    if(el.getAttribute('role')==='combobox' && el.tagName!=='SELECT' && !shell)unread(el,'Unread combobox: '+name(el));
    if(el.tagName==='SELECT' && el.multiple)unread(el,'Unread multiple selection: '+name(el));
    const legend=dom.closest(el,'fieldset')?.querySelector('legend');
    const outer=outerLabels(el);
    const associated=[...new Set([...Array.from(el.labels || []),...outer.labels].map(labelText).filter(Boolean))].join(' ').trim();
    if(outer.ambiguous)unread(el,'Ambiguous outer component label: '+associated);
    // A drawn box's visible name is the nearest text beside it that no other control shares.
    const besideText=box=>{for(let n=dom.parent(box);n && n!==document.body && dom.all('input,select,textarea',n).filter(c=>c.type!=='hidden').length===1;n=dom.parent(n)){const t=labelText(n);if(t)return t;}return '';};
    const inferred=associated?'':drawnBox(el)?besideText(el):questionLabel(el);
    let field={name:el.getAttribute('aria-label') || (el.getAttribute('aria-labelledby') || '').split(/\s+/).map(id=>text(ref(el,id))).join(' ').trim() || associated || inferred || name(el),visible_name:associated || inferred,id:el.id || '',aid:el.getAttribute('data-automation-id') || '',selector:selector(el),form:formKey(el),type,required:el.required || el.getAttribute('aria-required')==='true',value:el.value || '',section:text(legend),context:text(legend),human_only:type==='password' || /password|one-time-code/.test(el.autocomplete || '')};
    field.native_name=el.name || '';
    field.field_path=dom.fieldAttribute(el,'data-field-path',false);
    field.required ||= /[✱*]\s*$/.test(field.visible_name || field.name);
    if(field.human_only && type!=='checkbox')field.value='';
    if(shell){
      const list=choiceList(el),key=selector(el),label=field.name,rawSearch=el.value || '';
      const selectedOptions=autocomplete?Array.from(list?.querySelectorAll('[role=option][aria-selected=true]') || []).filter(visible):[];
      const search=autocomplete && selectedOptions.length===1 && rawSearch===text(selectedOptions[0]) ? '' : rawSearch;
      if(shell.querySelector('.select__multi-value,.select__value-container--is-multi') || list?.getAttribute('aria-multiselectable')==='true')unread(el,'Unread multiple selection: '+label);
      const optionKey=node=>node?.getAttribute('data-value') || Array.from(node?.querySelector('.iti__flag')?.classList || []).find(c=>/^iti__[a-z]{2}$/.test(c)) || '';
      const live=Array.from(list?.querySelectorAll('[role=option]') || []).filter(option=>visible(option) && option.getAttribute('aria-disabled')!=='true').map(option=>({label:text(option),selector:selector(option),key:optionKey(option)}));
      if(live.some(option=>!option.label) || new Set(live.map(option=>option.label)).size!==live.length)unread(el,'Ambiguous dropdown options: '+label);
      const toggles=Array.from(shell.querySelectorAll('.select__indicators button[aria-label]')).filter(button=>!button.closest('.select__clear-indicator'));
      const requires_search=toggles.length===0;
      const cached=choiceCatalog[key],cachedQuery=cached?.query || '';
      const inspected=!!(cached?.label===label && Array.isArray(cached.options) && cached.options.length && (search ? cachedQuery===search : !requires_search || cachedQuery));
      const catalog=inspected?cached.options:live;
      const selected=autocomplete?selectedOptions.length===1?selectedOptions[0]:null:shell.querySelector('.select__single-value'),selected_key=optionKey(selected),selectedText=text(selected);
      const keyed=selected_key && catalog.filter(option=>option.key===selected_key);
      const value=selected_key ? keyed.length===1?keyed[0].label:'' : selectedText;
      const emptyProxy=Array.from(shell.querySelectorAll('input[aria-hidden=true][required][tabindex="-1"]')).some(proxy=>!proxy.value);
      const selection_known=autocomplete ? selectedOptions.length===1 && !!value && selectedText===value || selectedOptions.length===0 && !search : shell.querySelectorAll('.select__single-value').length>1 ? false : selected ? !!value && (!selectedText || selectedText===value) : emptyProxy || !!shell.querySelector('.select__placeholder');
      if(!selection_known)unread(el,'Unread selected dropdown identity: '+label);
      const loading=[shell,list].some(root=>root && visible(root) && (root.getAttribute('aria-busy')==='true' || Array.from(root.querySelectorAll('[aria-busy=true],.select__loading-indicator,.select__menu-notice--loading')).some(visible)));
      field={...field,type:'combobox',value,context:autocomplete?autocomplete.question.context:field.context,options:catalog.map(option=>option.label),choice:{label,open_selector:autocomplete?key:selector(shell.querySelector('.select__control')),search_selector:key,clear_selector:shell.querySelector('.select__clear-indicator')?selector(shell.querySelector('.select__clear-indicator')):null,
        requires_search,search,query:search || (inspected?cachedQuery:''),expanded:el.getAttribute('aria-expanded')==='true',live,loading,ready:!!list && visible(list) && !loading,inspected,selected_key,selection_known},write:{command:'inspect-choice'}};
    }else if(answer){
      const selected=answer.buttons.filter(button=>button.getAttribute('aria-pressed')==='true');
      if(selected.length>1)unread(el,'Ambiguous button selection: '+answer.question.name);
      field={...field,name:answer.question.name,visible_name:answer.question.name,context:answer.question.context,selector:selector(answer.container),proxy_selector:selector(el),type:'radio',value:selected.length===1?text(selected[0]):'',options:answer.options,option_selectors:Object.fromEntries(answer.buttons.map(button=>[text(button),selector(button)])),required:el.required || answer.container.getAttribute('aria-required')==='true' || answer.question.container.getAttribute('aria-required')==='true',write:{command:'choose-option',option:true}};
    }else if(multi){
      const key=JSON.stringify(dom.locator(el).roots)+':'+JSON.stringify(formKey(el))+':'+el.name;if(groups.has(key))continue;groups.add(key);
      field={...field,name:text(multi.label),visible_name:text(multi.label),context:text(multi.label),type:'multiselect',human_only:multi.group.some(r=>userStopped(r) || [name(r),r.name,r.id,r.autocomplete].some(authenticationText)),options:multi.options,value:multi.group.filter(r=>r.checked).map(name).join('; '),required:multi.group.some(r=>r.required) || multi.container?.getAttribute('aria-required')==='true' || /\*/.test(text(multi.label)),option_selectors:Object.fromEntries(multi.group.map(r=>[name(r),selector(r)]))};
      field.write={command:'toggle-options'};
    }else if(type==='radio'){
      const key=JSON.stringify(dom.locator(el).roots)+':'+JSON.stringify(formKey(el))+':'+el.name;if(radios.has(key))continue;radios.add(key);
      const group=Array.from(dom.all('input[type=radio]')).filter(r=>dom.root(r)===dom.root(el) && r.name===el.name && r.form===el.form && choiceVisible(r));
      const groupName=el.closest('[role=radiogroup]');
      // Drawn radios (LinkedIn): each input carries the question as its aria-label, its own label is an empty
      // drawn circle, and the option text sits beside it inside that option's own container.
      const ownLabel=r=>Array.from(r.labels || []).map(labelText).join(' ').trim();
      const drawn=group.length>1 && group.every(r=>!ownLabel(r) && !r.getAttribute('aria-labelledby')) &&
        new Set(group.map(r=>r.getAttribute('aria-label') || '')).size===1;
      const beside=r=>{let box=r;for(let n=dom.parent(r);n && n!==groupName && !group.some(o=>o!==r && dom.contains(n,o));n=dom.parent(n))box=n;return box===r?'':labelText(box);};
      const optionName=r=>drawn?beside(r):name(r);
      // A radiogroup names the question only explicitly; its text content is the options, not the question.
      const groupLabel=groupName && (groupName.getAttribute('aria-label') || (groupName.getAttribute('aria-labelledby') || '').split(/\s+/).map(id=>text(ref(groupName,id))).join(' ').trim());
      const question=text(legend) || groupLabel || questionLabel(el,group);
      if(!question || group.some(r=>!optionName(r)) || new Set(group.map(optionName)).size!==group.length)unread(el,'Ambiguous radio question: '+el.name);
      field={...field,name:question || el.name,visible_name:question || '',context:question || '',options:group.map(optionName),option_selectors:Object.fromEntries(group.map(r=>[optionName(r),selector(r)])),value:group.some(r=>r.checked)?optionName(group.find(r=>r.checked)):'',required:group.some(r=>r.required) || /[✱*]\s*$/.test(question)};
      field.human_only ||= group.some(r=>userStopped(r) || [name(r),r.name,r.id,r.autocomplete].some(authenticationText));
      field.write={command:'check',option:true};
    }else if(type==='select'){
      field.options=Array.from(el.options).map(text);field.value=el.value?text(el.selectedOptions[0]):'';field.write={command:'select'};
    }else if(type==='file'){
      field.upload_native=true;field.value=el.files?.[0]?.name || '';field.write={command:'upload'};
      if(hashFiles && el.files?.length===1)field.sha256=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',await el.files[0].arrayBuffer()))).map(b=>b.toString(16).padStart(2,'0')).join('');
    }else if(type==='checkbox'){field.value=el.checked?'Yes':'No';field.write={command:'check'};}
    else field.write={command:['date','month','number','time','datetime-local','week','color','range'].includes(type)?'type':'fill'};
    field.compare={mode:type==='tel'?'digits':'exact'};
    field.context+=' '+precedingContext(answer?answer.question.container:autocomplete?autocomplete.question.container:shell || el);
    const accessible=el.getAttribute('aria-label') || (el.getAttribute('aria-labelledby') || '').split(/\s+/).map(id=>text(ref(el,id))).join(' ').trim();
    if(accessible && field.visible_name && accessible.replace(/[\s*]+/g,' ').trim().toLowerCase()!==field.visible_name.replace(/[\s*]+/g,' ').trim().toLowerCase())unread(el,'Visible and accessible labels disagree: '+field.visible_name);
    const authentication=authenticationFor(field,[field.name,field.visible_name,field.context,...(field.options || []),el.name,el.id,el.autocomplete]);
    field.human_only ||= authentication || userStopped(el) || humanStops.includes(field.name);
    if(authentication && !['checkbox','radio','multiselect'].includes(field.type)){
      field.value='';
      if(field.choice)field.choice.search='';
    }
    if(!field.human_only && ['text','textarea','email','tel','url','search'].includes(field.type) &&
        field.write.command==='fill')field.text_limit=dom.textLimit(el);
    fields.push(field);
  }
  fields.push(...popupSelects);
  for(const el of dom.all('[role=combobox],[role=listbox],[role=checkbox],[role=switch],[role=textbox],[role=searchbox],[role=radio],[role=slider],[role=spinbutton],[contenteditable],[aria-required=true],iframe')){
    if(belongs(el) && visible(el) && !ownedMenus.has(el) && !passiveBadge(el) && !el.matches('input,select,textarea') && !el.querySelector('input,select,textarea') && (el.tagName==='IFRAME' || el.isContentEditable || !el.hasAttribute('contenteditable')))unread(el,'Unread widget: '+name(el));
  }
  for(const el of dom.all('[aria-pressed]'))if(belongs(el) && visible(el) && !ownedButtons.has(el))unread(el,'Unread button answer: '+name(el));
  for(const el of dom.all('*',activeForm || document.body))if(belongs(el) && visible(el) && el.tagName.includes('-') && el.matches('[tabindex]:not([tabindex="-1"]),[role=button]') && !dom.all('input,select,textarea,button,[role=combobox],[role=listbox],[contenteditable=true]',el).length)unread(el,'Custom or shadow control requires a workspace reader');
  const repeated=new Set(fields.filter(field=>fields.filter(other=>other.name===field.name).length>1).map(field=>field.name));
  for(const field of fields)if(repeated.has(field.name) && field.section)field.name=field.section+' / '+field.name;
  const controls=Array.from(dom.all('button,input[type=submit],a[href]')).filter(el=>visible(el) && belongs(el)).map(el=>{
    const label=el.tagName==='INPUT'?el.value || '':text(el);
    const accessible=el.getAttribute('aria-label') || (el.getAttribute('aria-labelledby') || '').split(/\s+/).map(id=>text(ref(el,id))).join(' ').trim() || label;
    return {name:label || accessible,visible_name:label,accessible_name:accessible,selector:selector(el),form:formKey(el),enabled:!el.matches(':disabled') && el.getAttribute('aria-disabled')!=='true',tag:el.tagName.toLowerCase(),type:el.matches('button,input')?el.type:null,in_form:!!formOf(el),href:el.href || null,blocking:!!el.closest('dialog,[aria-modal=true],[role=alertdialog]')};
  });
  // A disagreeing name matters when either name could steer the application (navigation or a final action).
  // Other disagreeing buttons (icon toggles, "Add" with a fuller label) are never chosen as a final control.
  const steering=/\b(?:submit|send|apply|next|continue|review|save|finish|confirm|done|proceed|complete)\b/i;
  for(const c of controls)if(c.visible_name && c.visible_name.toLowerCase()!==c.accessible_name.toLowerCase()){
    if(steering.test(c.visible_name+' '+c.accessible_name))unreadable.push('Visible and accessible control names disagree');
    else c.names_disagree=true;
  }
  const body=document.body?.innerText || '',heading=text(Array.from(dom.all('h1,h2,legend,[aria-current=step]')).find(visible)) || document.title || 'Application';
  const agreement=value=>/\bby\s+(?:submitting|applying|clicking|selecting|sending|continuing)\b/i.test(value) && /\b(?:agree|accept|consent|acknowledge|authori[sz]e|certif(?:y|ication)|terms|privacy|arbitration|policy)\b/i.test(value);
  const submission_terms=Array.from(dom.all('p,small,div,span,label,section')).filter(el=>visible(el) && !chrome(el) && agreement(text(el)) && !Array.from(el.children).some(c=>agreement(text(c)))).map(text).filter((v,i,a)=>a.indexOf(v)===i).join('\n');
  const errors=[...new Set([
    ...dom.all('[aria-invalid=true]').filter(el=>belongs(el) && visible(el)).map(el=>
      (el.getAttribute('aria-errormessage') || el.getAttribute('aria-describedby') || '').split(/\s+/)
        .map(id=>id && ref(el,id)).filter(node=>node && visible(node)).map(text).filter(Boolean).join(' ') || text(el) || 'Invalid field: '+name(el)),
    ...dom.all('[role=alert],[aria-live=assertive]').filter(el=>belongs(el) && visible(el) && formOf(el)===activeForm).map(text)
  ].filter(Boolean))];
  // Without one form element, a dialog that holds every visible application control (LinkedIn Easy Apply)
  // is the application surface itself; any other open dialog still blocks.
  const applicationControls=dom.all('input,select,textarea,[role=combobox],[role=radiogroup],[contenteditable=true]').filter(el=>el.type!=='hidden' && belongs(el) && (visible(el) || el.matches('input[type=radio],input[type=checkbox]') && choiceVisible(el)));
  const holdsApplication=modal=>activeForm ? dom.contains(modal,activeForm) :
    applicationControls.length>0 && applicationControls.every(el=>dom.contains(modal,el));
  const blockingSurfaces=dom.all('dialog,[aria-modal=true],[role=alertdialog]').filter(visible).filter(modal=>!holdsApplication(modal));
  const blockingModal=blockingSurfaces.length>0;
  const candidates=controls.filter(c=>c.tag!=='a' && !c.names_disagree);
  const namedFinal=candidates.filter(c=>/^(?:submit|send)(?: (?:my|your|this))? application$/i.test(c.name));
  return {url:location.href,text:body,fields,controls,errors,repeaters:structured.repeaters,confirmation:null,ready:document.readyState==='complete',busy:dom.all('[aria-busy=true],[role=progressbar]').some(el=>visible(el) && (el.getAttribute('role')!=='progressbar' || !el.hasAttribute('aria-valuenow'))),progress:dom.all('[role=progressbar][aria-valuenow]').filter(visible).map(el=>el.getAttribute('aria-valuenow')),blocked:blockingModal,blocking_surfaces:blockingSurfaces.map(selector),heading,submission_terms,
    unreadable:forms.length>1?unreadable.concat('Choose the application form explicitly'):unreadable,unknown,
    account_creation:Array.from(dom.all('h1,h2,form legend')).some(el=>visible(el) && !chrome(el) && /create (?:your |an? )?(?:candidate |careers? )?(?:account|profile)|\bsign\s*up\b|\bregister(?: to apply)?\b/i.test(text(el))),
    challenge:responseChallenge || /verify (?:that )?you are human|security (?:challenge|check)|device check|solve (?:the |this )?captcha/i.test(body) || Array.from(dom.all('iframe')).some(el=>visible(el) && !passiveBadge(el) && /captcha|challenge|verification|(?:device|security) check/i.test(el.title+' '+el.getAttribute('aria-label')+' '+el.getAttribute('src'))),
    signed_out:fields.some(f=>f.type==='password'),step:{id:location.pathname+location.search+'#'+heading,label:heading},next_control:null,previous_control:null,apply_control:null,submit_control:namedFinal.length===1?namedFinal[0]:candidates.length===1?candidates[0]:null};
})()
