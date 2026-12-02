(async (hashFiles, catalog, core) => {
  const visible=el=>el && el.getClientRects().length && getComputedStyle(el).display!=='none';
  const text=el=>(el?.innerText || '').trim();
  for(const field of core.fields){
    const el=document.querySelector(field.selector);
    const headings=Array.from(document.querySelectorAll('h2,h3')).filter(h=>visible(h) && !h.closest('footer,nav') && (h.compareDocumentPosition(el)&Node.DOCUMENT_POSITION_FOLLOWING));
    const section=text(headings.at(-1));
    if(section){field.section=section;if(!document.getElementById('one') || !document.getElementById('two'))field.name=section+' / '+field.name;field.context+=' '+section;}
    if(field.type==='file')field.resume=true;
  }
  const receipt=text(document.querySelector('h1'));
  core.confirmation=!core.fields.length && ['Application received.','Application submitted.','Thanks for applying!','Your application was successfully submitted.'].includes(receipt)?receipt:null;
  const heading=text(document.querySelector('h2')) || receipt;
  core.heading=heading;
  core.step={id:location.pathname+location.search+'#'+heading,label:heading};
  const back=core.controls.find(c=>c.name==='Back');
  core.previous_control=back?{...back,non_submitting:true,evidence:'Owned fixture handler restores the first step without sending data'}:null;
  const next=core.controls.find(c=>c.name==='Next');
  if(next && document.getElementById('one') && document.getElementById('two')){
    if(document.getElementById('one').hidden){core.submit_control=next;core.next_control=null;}
    else {core.next_control={...next,non_submitting:true,evidence:'The owned fixture handler on this first step changes visibility and history only'};core.submit_control=null;}
  }
  // This fixture's labelled attachment button only opens its named input.
  const final=core.controls.find(c=>c.name==='Submit application');
  if(final)core.submit_control=final;
  return core;
})
