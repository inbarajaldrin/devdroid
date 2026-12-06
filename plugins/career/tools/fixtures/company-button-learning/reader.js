(async (hashFiles,catalog,core) => {
  // This local fixture contract covers one light-DOM answer group only.
  const groups=document.querySelectorAll('#sponsorship');
  if(groups.length!==1)return core;
  const group=groups[0], children=Array.from(group.children);
  const prompt=children[0], buttons=children.slice(1);
  const name='Do you require sponsorship?';
  const labels=['Yes','No'], selectors=['#sponsorship-yes','#sponsorship-no'];
  const text=element=>(element?.innerText || element?.textContent || '').replace(/\s+/g,' ').trim();
  if(group.getRootNode()!==document || group.closest('form')?.id!=='application' ||
      document.querySelectorAll('#application').length!==1 || children.length!==3 ||
      prompt?.id!=='sponsorship-question' || text(prompt)!==name || !prompt.getClientRects().length ||
      getComputedStyle(prompt).visibility!=='visible' || Number(getComputedStyle(prompt).opacity)===0 ||
      group.querySelector('input,select,textarea,[contenteditable],iframe'))return core;
  if(buttons.some((button,index)=>button.tagName!=='BUTTON' || button.type!=='button' ||
      button.id!==selectors[index].slice(1) || text(button)!==labels[index] ||
      document.querySelectorAll(selectors[index]).length!==1 || button.form!==group.closest('form') ||
      button.disabled || button.matches(':disabled') || button.closest('[inert],[aria-disabled=true]') ||
      button.hasAttribute('aria-labelledby') ||
      button.hasAttribute('aria-label') && button.getAttribute('aria-label')!==labels[index] ||
      !['true','false'].includes(button.getAttribute('aria-pressed')) ||
      !(core.unknown || []).some(item=>item.selector===selectors[index])))return core;
  const selected=buttons.filter(button=>button.getAttribute('aria-pressed')==='true');
  if(selected.length>1)return core;
  const field={name,visible_name:name,selector:'#sponsorship',form:'#application',
    type:'radio',required:false,options:labels,
    option_selectors:Object.fromEntries(labels.map((label,index)=>[label,selectors[index]])),
    value:selected.length?text(selected[0]):'',context:name,
    write:{command:'choose-option',option:true},compare:{mode:'exact'}};
  const explained=new Set((core.unknown || []).filter(item=>selectors.includes(item.selector)).map(item=>item.reason));
  return {...core, fields:[...core.fields,field],
    unreadable:(core.unreadable || []).filter(reason=>!explained.has(reason)),
    handled_selectors:[...(core.handled_selectors || []),...selectors.map(selector=>({selector,field:name}))]};
})
