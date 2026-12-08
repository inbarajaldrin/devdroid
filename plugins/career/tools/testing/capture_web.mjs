import {connect} from './web_driver.mjs';
const [endpoint, target, path] = process.argv.slice(2);
const ui = await connect(endpoint, target);
try { await ui.screenshot(path); } finally { ui.close(); }
