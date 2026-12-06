// Local fixture outcome only: no request, permission or page-completeness claim.
document.querySelector('#application').addEventListener('submit', event => {
  event.preventDefault();
  document.body.innerHTML = '<h1 data-fixture-confirmation="button-request">Local application received. Reference BUTTON-1.</h1>';
});
