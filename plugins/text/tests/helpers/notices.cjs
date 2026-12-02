// Match the topic and the affected chat; punctuation and connective prose may vary.
function timerNotice(text,kind,label){
  const action=kind==='renewed'?/\b(?:renewed|renewal (?:complete(?:d)?|succeeded|successful))\b/i:/\b(?:end(?:ed|s)?|expir\w*)\b/i;
  return /\btimer\b/i.test(text)&&action.test(text)&&text.includes(label);
}
module.exports={timerNotice};
