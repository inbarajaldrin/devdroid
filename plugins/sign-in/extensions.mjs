// Shipped site knowledge is composed here; the engine imports only neutral hooks.
import retired from './skills/sign-in/references/retired-identities.json' with {type:'json'};
export {default} from './google/index.mjs';
export const retiredKinds=new Set(retired);
export const runtimeFolders=['google'];
export const runtimeFiles=['extensions.mjs'];
