const { insist } = require('./errors.cjs');

function validateSchedule(s) {
  insist(s && typeof s === 'object' && !Array.isArray(s), 'INVALID_SCHEDULE', 'A schedule needs a command and when');
  const w = s.when;
  insist(w && typeof w === 'object' && !Array.isArray(w) && Object.keys(w).every(k => ['daily','weekdays','everyMinutes'].includes(k)), 'INVALID_SCHEDULE', 'Use daily or everyMinutes');
  insist(w.daily !== undefined
    ? /^([01]\d|2[0-3]):[0-5]\d$/.test(w.daily) && w.everyMinutes === undefined && (w.weekdays === undefined || Array.isArray(w.weekdays) && w.weekdays.length > 0 && w.weekdays.every(d => Number.isInteger(d) && d >= 1 && d <= 7))
    : Number.isSafeInteger(w.everyMinutes) && w.everyMinutes > 0 && w.everyMinutes <= 525600 && w.weekdays === undefined,
  'INVALID_SCHEDULE', 'daily is HH:MM with optional weekdays 1 (Monday) to 7; everyMinutes is 1 to 525600');
  insist(s.paused === undefined || typeof s.paused === 'boolean', 'INVALID_SCHEDULE', 'paused must be boolean');
  // A header-less script schedule may list the exact messages it posts; approving the rule approves those words.
  insist(s.words === undefined || s.type === 'script' && s.header === 'none' && Array.isArray(s.words) && s.words.length > 0 && s.words.length <= 50 && s.words.every(w => typeof w === 'string' && !!w.trim() && w.length <= 1000),
    'INVALID_SCHEDULE', 'words lists, for a script schedule with header none, the exact messages it may post');
  if (s.timeZone !== undefined) {
    let valid = false;
    try { valid = typeof s.timeZone === 'string' && !!s.timeZone && !!new Intl.DateTimeFormat('en', {timeZone:s.timeZone}); } catch {}
    insist(valid, 'INVALID_SCHEDULE', 'timeZone must name an IANA time zone');
  }
}

// One wall-clock occurrence per date: the first repeated time, or the first
// available minute after a spring clock gap. Intl supplies the zone's DST rules.
function nextDue(s, after, zone) {
  if (s.when.everyMinutes) return after + s.when.everyMinutes * 60000;
  const fmt = new Intl.DateTimeFormat('en-CA', {timeZone:zone, year:'numeric', month:'2-digit', day:'2-digit', hour:'2-digit', minute:'2-digit', hourCycle:'h23'});
  const parts = ms => Object.fromEntries(fmt.formatToParts(ms).filter(p=>p.type!=='literal').map(p=>[p.type,Number(p.value)]));
  const today = parts(after), base = Date.UTC(today.year,today.month-1,today.day);
  const [hour,minute] = s.when.daily.split(':').map(Number), wanted = hour*60+minute;
  for (let day=0;day<9;day++) {
    const date = new Date(base+day*86400000), weekday = date.getUTCDay() || 7;
    if (s.when.weekdays && !s.when.weekdays.includes(weekday)) continue;
    const noon = date.getTime()+12*3600000;
    // All current IANA offsets fit within this window around local noon.
    let first;
    for (let ms=noon-30*3600000;ms<=noon+30*3600000;ms+=60000) {
      const p=parts(ms);
      if(p.year!==date.getUTCFullYear() || p.month!==date.getUTCMonth()+1 || p.day!==date.getUTCDate())continue;
      if(p.hour*60+p.minute>=wanted){first=ms;break;}
    }
    if(first>after)return first;
  }
  throw new Error('No daily occurrence found in time zone '+zone);
}
module.exports = {validateSchedule,nextDue};
