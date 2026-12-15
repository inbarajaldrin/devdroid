import { insist, machineId } from './core.mjs';
import { load } from './accounts.mjs';
import { remember } from './rulings.mjs';
import { promptOnScreen } from './approval.mjs';

// Machine IDs travel with the hand-off; SSH addresses are routes, not machine identities.
export async function loginPlacement(file, agent = machineId(), { screen = machineId(), ask = promptOnScreen } = {}) {
  insist(/^[a-f0-9]{64}$/.test(agent) && /^[a-f0-9]{64}$/.test(screen), 'MACHINE_ID_REQUIRED', 'Use the stable ID from sign-in machine for --agent-machine');
  if (agent === screen) return { machine: screen, location: 'screen' };
  const ruling = `placement.${agent}.${screen}`, data = load(file), prior = data.rulings[ruling];
  let choice = prior?.value;
  if (!['agent', 'screen'].includes(choice)) {
    const answer = await ask('Sign-in: where to keep this login', 'The agent and your sign-in screen are on different machines. Where should this pair keep logins?\n\nagent (recommended unless that machine is often off): sign in here, then carry the login to the agent’s machine.\nscreen: keep the login on this machine; agents reach it over SSH.\n\nThis choice is saved for these two machines and can be changed later.', { value: 'agent', label: 'agent or screen', accept: 'Save choice' });
    insist(answer.allowed && ['agent', 'screen'].includes(answer.value), 'LOGIN_LOCATION_REQUIRED', 'Choose agent or screen in the sign-in window');
    choice = answer.value;
    await remember(file, ruling, choice, {}, { expectedAll: JSON.stringify(data.rulings) });
  }
  return { machine: choice === 'agent' ? agent : screen, location: choice, agent, screen, ruling, carryRequired: choice === 'agent' };
}
