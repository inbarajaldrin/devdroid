// Read only the rendered community UI; no cookies, tokens or private messages.
export async function grabcadRead(mode) {
  const text = (node) => node?.textContent?.replace(/\s+/g, ' ').trim() || '';
  const sleep = (ms) => new Promise(resolve => setTimeout(resolve, ms));
  const auth = () => ({
    authenticated: !!document.querySelector('.account.logged-in, #logoutForm'),
    login_required: !!document.querySelector('a[href*="/community/login"]') || /\/community\/login/.test(location.pathname),
    challenged: /just a moment|access denied|verify you are human|request could not be satisfied/i.test(document.title)
      || /^403 ERROR/.test(document.body?.innerText?.trim() || ''),
    url: location.href,
    title: document.title
  });
  if (mode === 'status') return auth();
  for (let i = 0; i < 30; i++) {
    if (auth().challenged || auth().login_required) return auth();
    const ready = mode === 'search'
      ? document.querySelector('.modelCard .modelName a, .noResults, .no-results')
      : document.querySelector('[ng-repeat="file in fileTree.files"], [ng-repeat="folder in fileTree.folders"]');
    if (ready) break;
    await sleep(500);
  }
  const state = auth();
  if (!state.authenticated) return state;
  if (mode === 'search') {
    const models = [...document.querySelectorAll('.modelCard')].map(card => {
      const link = card.querySelector('.modelName a');
      const author = card.querySelector('.title .author a');
      return {
        title: card.querySelector('img.previewImage')?.alt || text(link),
        url: link?.href,
        author: text(author), author_url: author?.href,
        software: text(card.querySelector('.softwares')),
        thumbnail: card.querySelector('img.previewImage')?.src
      };
    }).filter(model => model.url);
    return {...state, models, rendered_count: models.length,
      empty_message: text(document.querySelector('.noResults, .no-results')),
      pagination: [...document.querySelectorAll('.pagination a')].map(a => ({label: text(a), url: a.href}))};
  }
  const files = [...document.querySelectorAll('[ng-repeat="file in fileTree.files"]')].map((row, index) => {
    row.dataset.grabcadFile = index;
    return {index, name: text(row.querySelector('.label')), format: text(row.querySelector('.filetype')),
      date: text(row.querySelector('.date'))};
  });
  const folders = [...document.querySelectorAll('[ng-repeat="folder in fileTree.folders"]')].map((row, index) => {
    row.dataset.grabcadFolder = index;
    return {index, name: text(row.querySelector('.label'))};
  });
  const author = document.querySelector('a.content-author__name');
  return {...state, model_title: text(document.querySelector('h1')),
    description: text(document.querySelector('.description')),
    author: text(author), author_url: author?.href,
    files, folders,
    details: [...document.querySelectorAll('.modelDetails li, .modelDetails .row')].map(row => text(row)),
    breadcrumbs: [...document.querySelectorAll('[ng-repeat="folder in fileTree.folder_path"] > span')].map(row => text(row)),
    preview_images: [...new Set([...document.querySelectorAll('img.image-content')].map(img => img.src).filter(Boolean))]
  };
}
