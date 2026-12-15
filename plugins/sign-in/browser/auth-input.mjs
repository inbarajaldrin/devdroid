// Self-contained so the same field evidence can run in the page observer and input guard.
export function authInput(el) {
  if(!el||el.tagName!=='INPUT')return false;
  const attr=name=>el.getAttribute(name)||'';
  if(el.type==='password'||attr('type')==='password'||el.autocomplete==='one-time-code'||attr('autocomplete')==='one-time-code')return true;
  if(['hidden','checkbox','radio','submit','button'].includes(el.type||attr('type')))return false;
  const names=[attr('id'),attr('name')].join(' ');
  const labels=[attr('aria-label'),attr('placeholder'),...Array.from(el.labels||[],label=>label.innerText||'')].join(' ');
  return /\b(?:otp|mfa|2fa)\b|(?:verification|security|authentication|one[\s_-]*time)[\s_-]*code/i.test(names+' '+labels);
}
