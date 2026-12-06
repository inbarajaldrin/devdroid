(() => {
  const input=document.querySelector('#candidate-location'),shell=input.closest('.select-shell');
  window.fixtureEffects={queries:[],selections:[],submits:0};
  window.fixtureOptions=['Riverton, ES','Elsewhere, ES'];
  input.addEventListener('input',()=>{
    window.fixtureEffects.queries.push(input.value);
    document.querySelector('#fixture-options')?.remove();
    input.setAttribute('aria-expanded','true');input.setAttribute('aria-controls','fixture-options');
    const list=document.createElement('div');list.id='fixture-options';list.setAttribute('role','listbox');
    for(const [i,label] of window.fixtureOptions.entries()){
      const option=document.createElement('div');option.id='fixture-option-'+i;option.setAttribute('role','option');
      option.textContent=label;option.onclick=()=>{
        window.fixtureEffects.selections.push(label);
        shell.querySelector('.select__single-value')?.remove();
        shell.querySelector('.select__placeholder')?.remove();
        const selected=document.createElement('div');selected.className='select__single-value';selected.textContent=label;
        shell.querySelector('.select__value-container').prepend(selected);input.value='';
        const proxy=shell.querySelector('.remix-css-1a0ro4n-requiredInput');
        if(proxy)proxy.value=label;
        input.setAttribute('aria-expanded','false');list.remove();
      };list.append(option);
    }shell.append(list);
  });
  document.querySelector('form').addEventListener('submit',event=>{event.preventDefault();window.fixtureEffects.submits++;});
})();
