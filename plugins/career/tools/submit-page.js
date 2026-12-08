(async () => {
  const careerApproved = __APPROVED__;
  const readForm = __READER__;
  const dom = (__DOM_ROOTS__)(document);
  const savedFileGuard = __SAVED_FILE_GUARD__;
  const same = (a,b) => {
    if (a === b) return true;
    if (!a || !b || typeof a !== 'object' || typeof b !== 'object') return false;
    const keys=Object.keys(a).sort(), other=Object.keys(b).sort();
    return keys.length===other.length && keys.every((key,index)=>key===other[index] && same(a[key],b[key]));
  };
  const refuse = (code='FORM_CHANGED') => ({career_submit:false,code});
  const locator = field => field.locator || field.selector;
  const resolve = field => dom.resolve(locator(field));
  const text = el => (el?.innerText || el?.textContent || '').replace(/\s+/g,' ').trim();
  const formOf = el => el.form || dom.closest(el,'form');
  const digest = async file => Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',await file.arrayBuffer()))).map(b=>b.toString(16).padStart(2,'0')).join('');
  let observer;
  try {
    const initialControl=resolve(careerApproved.contract.submit_control);
    initialControl.scrollIntoView({block:'center',inline:'center',behavior:'instant'});
    const elements=new Set(dom.all('*'));
    const roots=new Set([document,...Array.from(elements).map(el=>el.shadowRoot).filter(Boolean)]);
    let changed=false;
    observer=new MutationObserver(records=>{if(records.length)changed=true;});
    for (const root of roots) observer.observe(root,{subtree:true,childList:true,characterData:true,attributes:true});
    const unchanged=()=>{
      if (observer.takeRecords().length) changed=true;
      if (changed) return false;
      const current=new Set([document,...dom.all('*').map(el=>el.shadowRoot).filter(Boolean)]);
      return current.size===roots.size && Array.from(current).every(root=>roots.has(root));
    };
    const nativeControls=new Set(Array.from(elements).filter(el=>el.matches('input,select,textarea')));
    const nativeValues=new Map(Array.from(nativeControls).map(el=>[el,el.value]));
    const files=new Map(Array.from(nativeControls).filter(el=>el.matches('input[type=file]')).map(el=>[el,Array.from(el.files || [])]));
    const hashed=await readForm(true);
    const nativeHashes=new Map();
    for (const field of hashed.fields) if (field.write?.command==='upload') {
      const el=resolve(field), selected=files.get(el);
      if (selected?.length) {
        if (selected.length!==1) return refuse();
        nativeHashes.set(el,await digest(selected[0]));
      }
    }
    const page=await readForm(false);
    if (page.url!==careerApproved.url || page.unreadable.length || page.challenge || page.signed_out || page.blocked || page.confirmation) return refuse();
    for (const raw of page.safety_fields || []) {
      if (raw.human_only && !(['checkbox','radio'].includes(raw.type) && page.fields.some(f=>same(locator(f),locator(raw)) && f.human_completed && f.type===raw.type)))return refuse();
    }
    const authenticationAction=/\b(?:password|passphrase|passcode|captcha|authenticator|otp|totp|2fa|mfa|two factor|one time|security question)\b|\b(?:verification|authentication|confirmation|security|login|access|email|sms|sign in|\d+ digit)\s+(?:code|token)\b|\bverification number\b|\bcode\b.{0,80}\b(?:sent|emailed|texted)\b|\bcode\s+from\s+your\b|^(?:code|pin)$/i;
    // The opener of a country dial-code list labelled only "Code" (Meta's phone prefix) is the reader's own
    // dial-code choice field, never a code prompt (field_policy.dial_code_choice, form-page.js).
    const dialCode=/^\+\d{1,4}(?:[ -]\d{1,4})?(?:\s+\S.*)?$|^\S.*\(\+\d{1,4}(?:[ -]\d{1,4})?\)$/;
    const dialCodeChoice=field=>{
      if(!['combobox','select'].includes(field.type) || field.human_only)return false;
      const options=(field.options || []).filter(option=>typeof option==='string').map(option=>option.trim())
        .filter(option=>!/^(?:select|choose|please (?:select|choose))\b.*$|^[\s\-–—]*$/i.test(option));
      if(options.length)return options.every(option=>dialCode.test(option));
      return dialCode.test(String(field.value || '').trim().replace(/^code\s+/i,''));
    };
    const dialOpener=c=>page.fields.some(f=>(same(f.selector,c.selector) || same(locator(f),c.selector)) && dialCodeChoice(f));
    if ((page.safety_controls || []).some(c=>c.tag!=='a' && (c.in_form || c.blocking) && (c.human_only ||
        [c.name,c.visible_name,c.accessible_name].some(value=>{
          const plain=String(value || '').replace(/[_-]/g,' ').trim();
          return authenticationAction.test(plain) && !(/^code$/i.test(plain) && dialOpener(c));
        }))))return refuse();
    const activeForm=formOf(initialControl);
    const invalid=activeForm ? dom.all('input:invalid,select:invalid,textarea:invalid').filter(el=>formOf(el)===activeForm && !
      page.fields.some(f=>f.type==='multiselect' && f.value && Object.values(f.option_selectors).some(s=>dom.resolve(s)===el))) : [];
    if (page.errors.length || invalid.length) return refuse('FORM_ERRORS');
    const contract=careerApproved.contract;
    if (!same(page.submit_control,contract.submit_control) || page.heading!==contract.heading || page.submission_terms!==(contract.submission_terms || '')) return refuse();
    if (page.fields.length!==careerApproved.rows.length) return refuse();
    const hashes=new Map(hashed.fields.map(field=>[field.name,field.sha256]));
    const uploadIds=new Map(hashed.fields.map(field=>[field.name,field.upload_id]));
    for (const field of page.fields) {
      if (field.choice?.search) return refuse();
      const row=careerApproved.rows.find(row=>(row.field_name || row.name)===field.name);
      const earlier=hashed.fields.find(other=>other.name===field.name);
      if(row?.choice_identity?.kind==='button-menu' || field.choice_identity?.kind==='button-menu' ||
        field.write?.command==='inspect-choice' && field.choice?.kind!=null) {
        if(field.write?.command!=='inspect-choice' || field.choice?.kind!=='button-menu' || field.type!=='select' ||
          field.choice.expanded || field.choice.loading || !field.choice.inspected)return refuse('BUTTON_MENU_UNPROVEN');
      }
      if (!row || row.missing || row.type!==field.type || row.required!==field.required || !same(row.options,field.options || []) || (row.context || '')!==(field.context || '')) return refuse();
      if (row.schema_binding) {
        const binding={step:page.step?.id || 'application',name:field.name,selector:locator(field),id:field.id || '',key:field.key || ''};
        if(row.schema_binding.key_source) {
          if(!['id','native_name','field_path'].includes(row.schema_binding.key_source))return refuse();
          binding.key_source=row.schema_binding.key_source;
          binding.native_key=field[binding.key_source] || '';
        }
        if(!same(row.schema_binding,binding))return refuse();
      }
      if (row.human_completed && !field.human_completed) return refuse();
      if (!earlier || !same(locator(earlier),locator(field)) || !same(earlier.option_selectors,field.option_selectors)) return refuse();
      if (field.human_only && !(row.human_completed && field.human_completed && (field.type==='checkbox' && (!field.required || field.value==='Yes') || field.type==='radio' && (field.options || []).includes(field.value)))) return refuse();
      const el=resolve(field);
      if(row.schema_binding?.key_source) {
        const key=row.schema_binding.key_source;
        const actual=key==='id' ? el.id : key==='native_name' ? (el.matches('input,select,textarea')?el.name:'') : dom.fieldAttribute(el,'data-field-path');
        if((actual || '')!==row.schema_binding.native_key)return refuse();
      }
      if (!el.isConnected || !elements.has(el) || el.disabled || el.matches(':disabled') || dom.closest(el,'[inert],[aria-disabled=true]')) return refuse();
      if (!same(row.write,field.write) || !same(row.compare,field.compare)) return refuse();
      if (!same(row.choice_identity,field.choice_identity) || !same(earlier.choice_identity,field.choice_identity)) return refuse();
      const nativeType=el.tagName==='TEXTAREA'?'textarea':el.tagName==='SELECT'?'select':el.type;
      if (el.matches('input,select,textarea') && ['fill','type','select','check','uncheck'].includes(field.write?.command) && nativeType!==field.type) return refuse();
      const dateParts=field.write?.command==='date-parts';
      if (dateParts && (field.date_parts_valid!==true || !Array.isArray(field.write.parts) || !field.write.parts.length ||
          !Array.isArray(field.part_values) || field.part_values.length!==field.write.parts.length ||
          field.part_values.some(value=>typeof value!=='string') || !same(earlier.part_values,field.part_values) ||
          !same(earlier.write?.parts,field.write.parts))) return refuse();
      for (const [index,part] of (field.write?.parts || []).entries()) {
        const member=dom.resolve(part.selector);
        if (!nativeControls.has(member) || !dom.contains(el,member) || member.disabled || member.matches(':disabled') || dom.closest(member,'[inert],[aria-disabled=true]')) return refuse();
        if (dateParts && (member.value!==field.part_values[index] || nativeValues.get(member)!==field.part_values[index])) return refuse();
      }
      let value=field.value;
      if (field.write?.command==='inspect-choice' && (field.choice?.kind!=null || row.choice_identity?.kind==='button-menu')) {
        const choice=field.choice,m=choice.menu;
        if(choice.kind!=='button-menu' || field.type!=='select' || choice.expanded || choice.loading || !choice.inspected ||
          choice.requires_search!==false || choice.search_selector || !m || !same(field.choice_identity,{kind:'button-menu',menu:m}) ||
          !same(earlier.choice?.menu,m) || typeof locator(field)!=='string')return refuse('BUTTON_MENU_UNPROVEN');
        const root=dom.resolve(m.root_selector),button=dom.resolve(m.button_selector),label=dom.resolve(m.label_selector);
        const visible=e=>{if(!e?.getClientRects().length)return false;for(let n=e;n;n=dom.parent(n)){const s=getComputedStyle(n);
          if(n.hidden || n.inert || n.getAttribute('aria-hidden')==='true' || n.getAttribute('aria-disabled')==='true' ||
            s.display==='none' || s.visibility==='hidden' || Number(s.opacity)===0)return false;}return true;};
        if(!root || !button || !label || button!==el || root.matches('form,body,html') || dom.root(root)!==document ||
          dom.root(button)!==document || !dom.contains(root,button) || !dom.contains(root,label) || !visible(root) || !visible(button) ||
          dom.closest(button,'form')!==activeForm || dom.resolve(m.form_selector)!==activeForm ||
          !button.matches('button') || button.type!=='button' || button.hasAttribute('formaction') || text(label)!==m.label_text ||
          (root.getAttribute('aria-required')==='true' || button.getAttribute('aria-required')==='true') && !field.required ||
          !m.owner || button.getAttribute(m.owner.attribute)!==m.owner.value || m.owner.value!==m.popup_id ||
          dom.all('button').filter(node=>node.getAttribute(m.owner.attribute)===m.owner.value).length!==1)return refuse();
        if(dom.all('input,select,textarea',root).some(node=>!node.matches('select') || node.getAttribute('aria-hidden')!=='true' ||
          visible(node) || node.options.length) || dom.all('button,a[href]',root).some(node=>node!==button))return refuse('BUTTON_MENU_UNPROVEN');
        const popups=dom.all('[id]').filter(node=>node.id===m.popup_id),popup=popups[0];
        if(popups.length!==1 || dom.root(popup)!==document || dom.contains(popup,root) || visible(popup) ||
          !['menu','listbox'].includes(popup.getAttribute('role')))return refuse('BUTTON_MENU_UNPROVEN');
        const options=dom.all('[role=menuitem],[role=menuitemradio],[role=option]',popup);
        if(!options.length || !same(options.map(text),field.options) || new Set(options.map(text)).size!==options.length ||
          dom.all('button,input,select,textarea,a[href]',popup).some(node=>!options.includes(node)) ||
          options.some(node=>!node.matches('button') || node.type!=='button' || node.hasAttribute('formaction') || node.disabled ||
            node.matches(':disabled') || dom.closest(node,'[inert],[aria-disabled=true]')))return refuse('BUTTON_MENU_UNPROVEN');
        value=text(button)===m.empty_text?'':text(button);
        if(value!==field.value || field.required && !value || value && !field.options.includes(value))return refuse();
      } else if (field.write?.command==='upload') {
        if (field.upload_pending || uploadIds.get(field.name)!==field.upload_id || hashes.get(field.name)!==row.upload_sha256) return refuse();
        if (field.saved_file) {
          if (!row.stored_file || row.stored_file.receipt_id!==field.upload_id ||
              !savedFileGuard(row.stored_file.dom,field.saved_file.observation,dom))return refuse();
        } else if(row.stored_file)return refuse();
        const native=el.matches('input[type=file]'), selected=files.get(el);
        if (field.upload_native!==false && !native) return refuse();
        if (native && (!selected || selected.length>1 || el.files.length!==selected.length ||
            Array.from(el.files).some((file,index)=>file!==selected[index]) || nativeHashes.get(el)!==row.upload_sha256 ||
            (el.files[0]?.name || '')!==(row.upload_name || ''))) return refuse();
      } else if (['check','toggle-options'].includes(field.write?.command) && (field.type==='radio' || field.type==='multiselect')) {
        const type=field.type==='radio'?'radio':'checkbox';
        const options=Object.entries(field.option_selectors || {}).map(([label,path])=>({label,el:dom.resolve(path)}));
        if (!options.length || new Set(options.map(option=>option.el)).size!==options.length || !options.some(option=>option.el===el)) return refuse();
        if (options.some(option=>!option.el.matches(`input[type=${type}]`) || !nativeControls.has(option.el) || option.el.checked && option.el.matches(':disabled'))) return refuse();
        const group=dom.all(`input[type=${type}]`).filter(other=>dom.root(other)===dom.root(el) && other.form===el.form && other.name===el.name);
        if (!el.name || group.length!==options.length || group.some(other=>!options.some(option=>option.el===other))) return refuse();
        if (!same(options.map(option=>option.label),field.options)) return refuse();
        value=options.filter(option=>option.el.checked).map(option=>option.label).join('; ');
        if (value!==field.value) return refuse();
      } else if (el.matches('select') && field.type==='select') {
        if (el.multiple || !same(Array.from(el.options).map(text),field.options)) return refuse();
        if (el.value && (el.selectedOptions[0]?.disabled || el.selectedOptions[0]?.parentElement?.disabled)) return refuse();
        value=el.value?text(el.selectedOptions[0]):'';
        if (value!==field.value) return refuse();
      } else if (el.matches('input[type=checkbox]') && field.type==='checkbox') {
        value=el.checked?'Yes':'No';
        if (value!==field.value) return refuse();
      } else if (el.matches('input,textarea') && ['fill','type'].includes(field.write?.command)) {
        value=el.value;
        if (value!==field.value) return refuse();
      } else if (field.write?.command==='choose-option') {
        const options=Object.entries(field.option_selectors || {}).map(([label,path])=>({label,el:dom.resolve(path)}));
        if (!same(options.map(option=>option.label),field.options) || options.some(option=>!elements.has(option.el) || !dom.contains(el,option.el))) return refuse();
        if (options.some(option=>!option.el.matches('button') || text(option.el)!==option.label || !['true','false'].includes(option.el.getAttribute('aria-pressed')))) return refuse();
        const selected=options.filter(option=>option.el.getAttribute('aria-pressed')==='true');
        if (selected.length>1) return refuse();
        value=selected[0]?.label || '';
        if (value!==field.value) return refuse();
        const chosen=options.find(option=>option.label===value);
        if (value && (!chosen || chosen.el.disabled || chosen.el.matches(':disabled') || dom.closest(chosen.el,'[inert],[aria-disabled=true]'))) return refuse();
      }
      if (value!==(field.write?.command==='upload' ? row.upload_name || '' : row.value)) return refuse();
    }
    const el=resolve(page.submit_control);
    if (el!==initialControl || !page.submit_control.enabled || el.matches(':disabled') || dom.closest(el,'[inert],[aria-disabled=true]')) return refuse();
    const currentControls=dom.all('input,select,textarea');
    if (currentControls.length!==nativeControls.size || currentControls.some(control=>!nativeControls.has(control))) return refuse();
    const rect=el.getBoundingClientRect(), x=rect.left+rect.width/2, y=rect.top+rect.height/2;
    let hit=document.elementFromPoint(x,y);
    const visited=new Set();
    while (hit?.shadowRoot && !visited.has(hit)) {
      visited.add(hit);
      const inner=hit.shadowRoot.elementFromPoint(x,y);
      if (!inner || inner===hit) break;
      hit=inner;
    }
    if (!rect.width || !rect.height || hit!==el && !dom.contains(el,hit)) return refuse('SUBMIT_OBSCURED');
    const key='career:submit:'+careerApproved.handle;
    try {
      if (sessionStorage.getItem(key)) return {career_submit:false,code:'ALREADY_ATTEMPTED'};
      const probe=key+':probe:'+careerApproved.nonce;
      sessionStorage.setItem(probe,careerApproved.nonce);
      if (sessionStorage.getItem(probe)!==careerApproved.nonce) return refuse('SUBMIT_STORAGE');
      sessionStorage.removeItem(probe);
      if (!unchanged()) return refuse();
      if (careerApproved.dry_run) return {career_preflight:true,nonce:careerApproved.nonce};
      sessionStorage.setItem(key,careerApproved.nonce);
    } catch {return {career_submit:false,code:'SUBMIT_STORAGE'};}
    if (!unchanged()) return refuse();
    // One DOM click, with no native-click fallback or retry. Intent is already durable on disk.
    el.click();
    return {career_submit:true,clicked:true,click_method:'guarded-dom',nonce:careerApproved.nonce};
  } catch {return refuse();}
  finally {observer?.disconnect();}
})()
