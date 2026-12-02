// A known backlog must drain before its engine is restarted. A timeout leaves it running.
export async function waitForCatchup(ping, { timeoutMs = 120000, intervalMs = 1000, now = Date.now, wait = ms => new Promise(resolve => setTimeout(resolve, ms)), report = console.log } = {}) {
  const deadline = now() + timeoutMs;
  let announced = false;
  for (;;) {
    const remaining=Math.max(1,deadline-now());let timer,state;
    try {state=await Promise.race([ping(remaining),new Promise((_,reject)=>{timer=setTimeout(()=>reject(new Error('Text engine did not answer before the catch-up deadline; restart skipped')),remaining);})]);}
    finally {clearTimeout(timer);}
    if (!state?.ok) throw new Error('Cannot inspect text engine before restart');
    if (!state.catchingUp) return;
    if (!announced) {report('text engine is catching up; waiting up to '+Math.ceil(timeoutMs/1000)+' seconds before restart');announced=true;}
    if (now() >= deadline) throw new Error('Text engine is still catching up; restart skipped');
    await wait(Math.min(intervalMs, deadline-now()));
  }
}
