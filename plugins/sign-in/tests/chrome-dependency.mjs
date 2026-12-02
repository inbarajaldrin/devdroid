import './environment.mjs';
import {discoverChrome} from './browser-dependencies.mjs';

export function chromeDependency(t){
  const result=discoverChrome(process.env.SIGN_IN_TEST_CHROME);
  if(result.reason){t.skip(result.reason);return null;}
  return result.chrome;
}
