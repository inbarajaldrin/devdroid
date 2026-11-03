'use strict';
let blocked = false;
async function api(method = 'GET', body) {
  if (blocked) throw new Error('Pair again in the Inbox before reconnecting.');
  const token = localStorage.getItem('careerapp.token');
  if (!token) throw new Error('Pair this browser in the Inbox first.');
  const response = await fetch('/web/api/chat', {method, cache:'no-store',
    headers:{Authorization:'Bearer ' + token, 'Content-Type':'application/json'}, body:body && JSON.stringify(body)});
  const data = await response.json();
  if ([401,429].includes(response.status)) blocked = true;
  if (!response.ok) throw new Error(data.error || 'Could not reach your agent.');
  return data;
}
async function refresh() {
  try {
    const messages = await api();
    document.querySelector('#error').textContent = '';
    document.querySelector('#messages').replaceChildren(...messages.map(message => {
      const article = document.createElement('article');
      const name = document.createElement('h2');
      name.textContent = message.from === 'user' ? 'You' : 'Your agent';
      const text = document.createElement('p');
      text.textContent = message.text;
      article.append(name, text);
      if (message.delivery_error) {
        const error = document.createElement('p');
        error.className = 'warn';
        error.textContent = 'Saved; delivery failed: ' + message.delivery_error.error;
        article.append(error);
      }
      return article;
    }));
  } catch (error) { document.querySelector('#error').textContent = error.message; }
}
document.querySelector('#compose').addEventListener('submit', async event => {
  event.preventDefault();
  const button = event.currentTarget.querySelector('[type=submit]');
  const input = document.querySelector('#text');
  button.disabled = true;
  try {
    await api('POST', {text:input.value, by:'web'});
    input.value = '';
    await refresh();
  } catch (error) { document.querySelector('#error').textContent = error.message; }
  finally { button.disabled = false; }
});
document.querySelector('#refresh').addEventListener('click', refresh);
document.querySelector('#text').addEventListener('keydown', event => {
  if(event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    if(!document.querySelector('#compose [type=submit]').disabled) document.querySelector('#compose').requestSubmit();
  }
});
setInterval(()=>{if(document.visibilityState==='visible'&&!blocked)refresh();},4000);
refresh();
