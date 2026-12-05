"""Recognized source rewrites onto sign-in's protected request interface."""
from runtime import Refused


COOKIE_BLOCK = '''    // Read JSESSIONID directly from the cookie store via CDP — zero page.evaluate round-trip
    const cookies = await page.getCookies({ url: 'https://www.linkedin.com' });
    const jsession = cookies.find((c) => c.name === 'JSESSIONID')?.value;
    if (!jsession) {
        throw new AuthRequiredError(LINKEDIN_DOMAIN, 'LinkedIn JSESSIONID cookie not found. Please sign in to LinkedIn in the browser.');
    }
    const csrf = jsession.replace(/^"|"$/g, '');
'''

FETCH_BLOCK = '''        const batch = await page.evaluate(`(async () => {
      const res = await fetch(${JSON.stringify(apiPath)}, {
        credentials: 'include',
        headers: { 'csrf-token': ${JSON.stringify(csrf)}, 'x-restli-protocol-version': '2.0.0' },
      });
      if (res.status === 401 || res.status === 403) {
        const text = await res.text();
        return {
          authRequired: true,
          error: 'LinkedIn API authentication failed: HTTP ' + res.status + ' ' + text.slice(0, 200)
        };
      }
      if (!res.ok) {
        const text = await res.text();
        return { error: 'LinkedIn API error: HTTP ' + res.status + ' ' + text.slice(0, 200) };
      }
      return res.json();
    })()`);
'''

PROTECTED_FETCH = '''        const response = await page.request(apiPath, {
            method: 'GET',
            headers: { 'x-restli-protocol-version': '2.0.0' },
            csrfCookie: { name: 'JSESSIONID', header: 'csrf-token', stripQuotes: true },
        });
        const batch = response.ok ? response.data : {
            authRequired: response.status === 401 || response.status === 403,
            error: 'LinkedIn API read failed: HTTP ' + response.status,
        };
'''


def protected_csrf_get(source):
    """Replace only the recognized cookie/fetch pair; preserve all other code."""
    if source.count(COOKIE_BLOCK) != 1 or source.count(FETCH_BLOCK) != 1:
        raise Refused('ADAPTER_REWRITE_REQUIRED', 'The private-cookie search code differs from its recognized format; port it explicitly before migration.')
    converted = source.replace(COOKIE_BLOCK, '').replace(FETCH_BLOCK, PROTECTED_FETCH)
    converted = converted.replace('// ── Voyager API fetch (runs inside page context for cookie access) ────',
                                  '// ── Voyager reads through sign-in’s protected same-origin request ────')
    if 'page.getCookies(' in converted or 'JSON.stringify(csrf)' in converted:
        raise Refused('ADAPTER_REWRITE_REQUIRED', 'Private cookie access remains in the search adapter.')
    return converted
