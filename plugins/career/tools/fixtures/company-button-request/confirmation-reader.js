(async (hashFiles, catalog, core) => {
  const page = await (__CAREER_BUTTON_READER__)(hashFiles, catalog, core);
  const markers = document.querySelectorAll('[data-fixture-confirmation="button-request"]');
  if (markers.length === 1 && !document.querySelector('form') &&
      markers[0].textContent === 'Local application received. Reference BUTTON-1.') {
    return {...page, confirmation: markers[0].textContent};
  }
  return page;
})
